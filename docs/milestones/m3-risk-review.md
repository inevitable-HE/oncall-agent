# Milestone 3 — Architecture Risk Review（Ops Vertical Slice）

> 状态：**待确认**（2026-08-09，M2 验收通过后）
> 定位：编码前的架构风险评审——五重点逐项对照已实现资产（M0~M2），输出风险点与决策建议；**评审确认后再输出 M3 Implementation Plan**。

---

## 1. Ops Agent 是否复用 M2 资产

### 现状盘点

| M2 资产 | 复用方式 | 差异点 |
|---|---|---|
| StateGraph 模式 | 同一 langgraph 显式 StateGraph 约定（节点/条件边/循环上限） | 状态类型换 OpsState；节点换角色节点 |
| ToolRegistry | **直接复用同一类**：register/get/validate/execute + ToolResult 四态 + 超时守卫 | 新增 6~8 个运维工具；get_service_status 由 Simulator 实现替换（契约不变，冻结要求 4） |
| Checkpoint | 同一 checkpointer 机制（M0-V3 验证 interrupt/resume） | **M2 ChatService 默认 MemorySaver；M3 必须 AsyncSqliteSaver（持久、跨请求/重启恢复，NFR-04）** |
| SSE 体系 | 同一 sse-starlette 形态（json.dumps/heartbeat/断连回调，V6 验证） | 事件表从 G4 运维九类；**事件双写（广播 + ops_events 表）**，GET 重放支持 Last-Event-ID |

### 风险与决策

- **R1.1 容器未接持久 checkpointer**：M2 容器里 ChatService 用 MemorySaver，且无 checkpoint 配置项。
  → 决策：新增 `CHECKPOINT_PATH` 配置 + 容器统一提供 AsyncSqliteSaver（thread_id = task_id）；M2 保持 MemorySaver 不影响。
- **R1.2 运维事件无法从图流回放**（后台任务执行、SSE 晚连）：M2 聊天流直接从图 stream 产出；运维事件必须持久化。
  → 决策：节点内事件双写——图状态 `events` 供当次广播，`ops_events` 表为权威回放源（G7）；GET events 从表读 + Last-Event-ID 续传（V6 已验证模式）。
- **R1.3 ToolRegistry 执行边界插入策略检查**：PolicyEngine 必须位于 validate 之后、execute 之前。
  → 决策：ops 执行器节点内 `validate → policy → (审批挂起) → execute`，**registry 保持通用不感知策略**；对话图不受影响。
- **R1.4 模型/Stub 复用**：角色节点共用 ModelFactory（ADR-003）；CI 用确定性角色 Stub（随 alert 输入变化，非硬编码）。

## 2. Planner/Executor/Evaluator/Replanner = 单一 StateGraph（ADR-003）

### 现状与设计对照（技术设计 §10.2）

```
START → load_runbook → planner → validate_plan ──(无效,重试≤N)→ planner
                                            └─(通过)→ executor(单步)
executor ──(写操作)→ approval_gate(interrupt) → resume → execute_write → evaluator
executor ──(只读)→ evaluator
evaluator ──(continue)→ executor
          ──(replan, ≤3)→ replanner → executor
          ──(complete/fail)→ reporter → END
```

### 风险与决策

- **R2.1 嵌套 Agent 风险**：若各角色实现为独立编译图互相调用 → 违反 ADR-003、checkpoint 线程混乱、可观测性差。
  → 决策：**一个编译图、五个角色节点、共享 OpsState**；角色差异只在 Prompt/输出 Schema/节点函数（同一 ModelFactory）。
- **R2.2 循环上限模式复用**：steps ≤12、replans ≤3 用条件边计数（与对话图 tool_call_count 同构）。
  → 决策：OpsState 持 `step_count`/`replan_count`（reducer add），条件边判定；超限 → reporter 输出部分完成/失败报告。
- **R2.3 Evaluator 动作枚举**：G3 冻结——P0 不产生 human_input 分支；枚举值保留。
- **R2.4 计划校验确定性**（ADR-008）：validate_plan 纯代码（工具存在/参数 schema/步骤上限/写操作标记审批/禁止 shell），不合格返回重试计划（≤2 次）→ failed。

## 3. Approval interrupt/resume 必须真实基于 LangGraph checkpoint

### 现状（M0-V3 已验证）

`interrupt(value)` → `__interrupt__[Interrupt(value,id)]`；`Command(resume=payload)` 按 thread_id 恢复；AsyncSqliteSaver 落盘可见（28KB 实测）。

### 风险与决策

- **R3.1 用 MemorySaver 实现审批 = 假审批**：重启/新请求即丢失挂起状态。
  → 决策：**审批路径强制 AsyncSqliteSaver**（集成测试显式验证"另一会话/进程按 thread_id 恢复"——M0-V3 已验模式）；容器统一注入。
- **R3.2 业务状态与 checkpoint 双源一致性（G6）**：ops_tasks/ops_steps 为权威（approve 前任务在 DB 为 waiting_approval，可查询）；checkpoint 仅图恢复。
  → 决策：approve 端点校验任务状态 + pending action 匹配（幂等，AC-12 重复审批用例）；审批记录入 approvals 表（审批人/时间/操作摘要/trace_id）；resume 后 executor 以业务库 pending action 为准执行。
- **R3.3 写操作幂等**：`idempotency_key = task_id:step_id` 先登记再执行（outbox/幂等表检查），防 resume 重复执行副作用（FR-OPS-02）。
- **R3.4 dry-run 语义**（FR-OPS-04/AC-07）：`dry_run=true` → PolicyEngine effective_mode=dry_run → 写工具返回"拟执行内容"不产生状态变更；非 dry-run + 写 → waiting_approval。

## 4. MCP 工具接入必须经 ToolRegistry

### 现状（M0-V7 + M2）

mcp 2.0 形态（MCPServer + add_tool + run_stdio_async；client stdio_client/ClientSession）；ToolRegistry 已预留 `<server>.<tool>` 命名空间。

### 风险与决策

- **R4.1 发现与注册时序**：启动时 list_tools → 按 `<server>.<tool>` 注册为 ToolFn（MCP inputSchema → Pydantic，create_model 动态构建）。
- **R4.2 Server 不可用不得崩溃**（设计 §12/FR-MCP-01）：注册失败 → 记日志 + health 标注 degraded，非 MCP 功能不受影响；调用未注册工具 → 已有 TOOL_NOT_FOUND 结构化错误。
- **R4.3 错误归一化**（M0 报告要求）：MCP 异常（anyio ExceptionGroup，V7 实测）在包装层归一为 ToolResult.error/MCP_UNAVAILABLE。
- **R4.4 超时与输出裁剪**：call_tool 走 registry 超时守卫；大文本输出截断为 summary（设计 §10.4 大日志不进模型上下文）。
- **R4.5 MCP 工具默认只读**：meta side_effect=read；写权限由 PolicyEngine 决定（默认拒绝），与命名空间无关。

## 5. Incident Simulator / Evidence / PolicyEngine / Repository 边界

### 边界定义（对应 CONTEXT.md 词汇表）

| 组件 | 职责 | 边界约束 |
|---|---|---|
| Incident Simulator | 场景 fixture + 虚拟时钟；工具数据源（按 service/time_range/alert_type 返回不同分支） | **不写业务库、不是 Agent、不暴露 hidden ground truth**（FR-OPS-06）；仅提供确定性可重放数据 |
| Evidence | 结构化事实（kind/source/observed_at/collected_at/freshness/digest/summary/raw_ref/sensitivity） | 工具输出统一转 Evidence；报告只能基于 Evidence（ADR-010）；状态只存摘要，全文入 evidence 表 |
| PolicyEngine | 确定性授权（allowed/requires_approval/effective_mode，默认拒绝） | 无状态、独立于 LLM（ADR-012）；**模型输出/Prompt/文档内容不能提升权限**；调用点固定 executor validate 后 |
| 业务 Repository | ops_tasks/ops_steps/approvals/evidence/ops_events 权威持久化（G6） | 查询/重启恢复走 DB；图状态与 checkpoint 不承担业务查询 |
| TaskExecutor | asyncio 后台任务载体（G7） | 保留抽象，不引入 Celery/Kafka |

### 风险与决策

- **R5.1 Simulator 与工具分层**：工具是 adapter，Simulator 是 domain service；`get_service_status`（M2 fixture 版）由 Simulator 实现替换（契约不变）。
- **R5.2 场景时钟确定性**：observed_at 取自虚拟时钟；同场景同配置重放结果一致（FR-OPS-06）。
- **R5.3 隐藏场景隔离**：ground truth 仅 runner 读取（eval），任何 Agent 输入/状态不得含 ground truth。
- **R5.4 审批-策略-幂等链路**：Policy(requires_approval) → PendingAction(业务库) → interrupt → approve(幂等) → resume → idempotency 检查 → execute → audit（approvals + ops_steps 双记录）。
- **R5.5 报告证据覆盖**（FR-OPS-05）：reporter 每条结论必须引用 evidence_id；未覆盖结论标"待验证假设"。

## 6. 跨切面风险

- **R6.1 评测基线**（ADR-009/FR-OPS-07）：ReAct vs Plan-Execute-Replan 两个图变体共享 executor/工具/场景；runner 在隐藏场景上跑成功率/根因 Top-N/必要工具覆盖/非法写操作=0/步数/Replan/延迟；M1 评测 runner 模式复用。
- **R6.2 SSE 九类事件 payload**：严格按 G4 冻结字段（task_status/plan_created/step_started/step_completed/replan/approval_required/report/done/error），error 后关闭。
- **R6.3 状态机一致性**：ops_tasks 状态枚举（created/planning/running/waiting_approval/replanning/completed/failed/cancelled）与图条件边一一对应；cancelled 本期无取消端点（状态保留）。
- **R6.4 配置新增**：OPS_MAX_STEPS=12/OPS_MAX_REPLANS=3/OPS_DRY_RUN=true、CHECKPOINT_PATH、MCP_*（server 命令/args）。
- **R6.5 时间与日志**：trace_id 贯穿任务全生命周期（创建时生成、步骤日志复用），NFR-03。

## 7. 评审结论

**复用充分、无架构分叉**：五重点均可基于已实现资产落地（StateGraph/ToolRegistry/SSE 直接复用；checkpoint 机制已验证）。需在 M3 计划中落实的**关键决策**：

1. 持久 checkpointer（AsyncSqliteSaver）统一注入容器（R1.1/R3.1）；
2. 运维事件双写 + ops_events 表为回放权威（R1.2/G7）；
3. 单一编译图、角色节点共享 OpsState，禁止嵌套 Agent（R2.1）；
4. PolicyEngine 调用点固定在 executor validate 之后、execute 之前，registry 保持通用（R1.3/R5.4）；
5. MCP 工具经 ToolRegistry 注册、失败降级不崩溃、错误归一化（R4）；
6. Simulator/Evidence/PolicyEngine/Repository 职责边界按 §5 表执行（R5）。

**评审确认后输出 M3 Implementation Plan。**
