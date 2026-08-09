# Milestone 3 — Ops Vertical Slice 实现计划

> 状态：**待批准**（2026-08-09，Risk Review 已确认）
> 依据：PRD Phase 3（AC-06/07/08/12）、技术设计 §10/§11/§13/§15/§20、ADR-002/003/007/008/010/012/015、G3/G4/G7、`docs/milestones/m3-risk-review.md`（六项决策锁定）
> 范围：Incident Simulator、Evidence、PolicyEngine、Planner/Executor/Evaluator/Replanner 单一 StateGraph、审批（AsyncSqliteSaver interrupt/resume）、MCP 工具集、双变体对照
> **不含**：webhook/scheduler（P1）、Human-in-the-loop human_input 分支（G3）、前端

## 1. 数据模型（Alembic 迁移 #3，业务库权威，G6）

```
ops_tasks
  task_id PK, source(default manual), service, alert_type, severity, description
  status(created|planning|running|waiting_approval|replanning|completed|failed|cancelled)
  dry_run bool, plan JSON, report JSON, root_cause, trace_id, created_at, updated_at

ops_steps
  step_id PK, task_id FK, plan_step_id, tool_name, input JSON, output_summary TEXT
  risk_level, status(pending|running|succeeded|failed|skipped), retry_count, duration_ms
  evidence_id, created_at
  —— 幂等键 = (task_id, plan_step_id)：执行前查已执行记录（FR-OPS-02）

approvals
  approval_id PK, task_id FK, step_id FK, pending_action JSON, approver, decision
  action_summary, trace_id, created_at

evidence
  evidence_id PK, kind(document|log|metric|alert|dependency|tool), source
  observed_at, collected_at, freshness_seconds, content_digest, summary, raw_ref, sensitivity

ops_events                      # G7：SSE 回放权威（事件双写）
  event_id INTEGER PK(自增), task_id FK, event_type, data JSON, created_at

outbox_messages                 # send_notification 本地 outbox
  id PK, recipient, payload, status, created_at
```

## 2. Incident Simulator（模拟≠伪装，FR-OPS-06）

- `data/incidents/public/`（3 演示）+ `data/incidents/hidden/`（3 隐藏回归），场景 YAML/JSON：alert / timeline / ground_truth / expected（required_evidence、useful_tools、forbidden_actions、replan_expected）。
- Simulator engine：虚拟时钟 + 只读快照；`query_logs`/`query_metrics`/`query_alerts`/`check_dependency` 按 (service, time_range, alert_type) 读场景 fixture 返回**不同分支**结构化结果；`restart_service`（写，模拟副作用：修改模拟服务状态）/`send_notification`（写，写 outbox）。
- 边界（评审 §5）：不写业务库、不是 Agent、hidden ground truth 只向评测 runner 暴露。
- `get_service_status`（M2 fixture 版）由 Simulator 实现替换，Tool contract 不变（冻结要求 4）。

## 3. Planner：结构化 Plan Schema（FR-OPS-01）

```python
class OpsPlanStep(BaseModel):
    id: str                      # s1, s2, ...
    description: str
    tool_name: str               # 必须在 ToolRegistry 白名单
    arguments: dict
    expected_signal: str
    risk_level: Literal["low", "medium", "high"]
    requires_approval: bool      # 写工具强制 true（确定性强制，不由模型自定）

class OpsPlan(BaseModel):
    objective: str
    steps: list[OpsPlanStep]
    assumptions: list[str]
```

- 真实路径：LLM 结构化输出（with_structured_output，M0-V1 形态）；**StubPlanner**（CI 替身，明示）：按 (alert_type, service) 从场景 expected.useful_tools 生成计划——随输入变化。
- `validate_plan` 确定性（ADR-008）：工具存在 / 参数 schema / steps ≤ OPS_MAX_STEPS / 写工具 requires_approval=true 强制 / 无 shell 工具；无效重试 ≤2 次 → failed（PLAN_INVALID）。

## 4. Executor：如何消费 Plan

```
按 plan_step_index 取 step（一次一步，FR-OPS-02）
 → registry.validate(step.tool_name, step.arguments)      # 白名单+Pydantic（评审决策 4）
 → PolicyEngine.decide(step, task, approval_state)        # 固定在此，registry 保持通用
     ├─ allowed(read/dry_run) → 幂等检查 → registry.execute → Evidence → ops_steps 记录
     └─ requires_approval(写, 非 dry_run) →
         写 pending action 到业务库（ops_tasks=waiting_approval + approvals 待决）
         → interrupt(pending_action)（真实 checkpoint 挂起，评审决策 3）
         → [approve API] → Command(resume=decision) → 恢复
         → 幂等键 (task_id, plan_step_id) 查重 → registry.execute → Evidence → 记录
```

- 步骤结果：input/output 摘要/耗时/重试/evidence_id 入 ops_steps；完整大输出截断（§10.4）。
- 写工具幂等：执行前查 ops_steps 同 (task_id, plan_step_id) 已 succeeded → 跳过（防 resume 重复副作用）。

## 5. Evaluator：确定性检查与 LLM 判断边界（ADR-008）

| 检查 | 主体 | 逻辑 |
|---|---|---|
| 计划完成 | **确定性** | 全部步骤 succeeded/skipped → complete |
| 上限 | **确定性** | step_count ≥12 或 replan_count ≥3 → fail（部分完成报告） |
| 步骤失败 | **确定性** | 当前步骤 failed 且无重试额度 → 转 LLM 决策 |
| 证据充分性/根因判定 | **LLM** | 结构化输出 `EvaluationDecision{action: continue\|replan\|complete\|fail, evidence_summary, next_step_id, reason_code}`（G3：P0 无 human_input 分支） |
| 重规划许可 | **确定性** | replan 仅当 replan_count < 3 且存在未执行步骤；Replanner 只改未执行步骤（§10.5） |

- StubEvaluator（CI 替身，明示）：按场景 `replan_expected` 与证据命中情况确定性决策（随输入变化）。

## 6. 单一 StateGraph（评审决策 1，ADR-003）

```
START → load_runbook(检索 Runbook→citations)
      → planner → validate_plan ──(无效重试≤2)→ planner ──(仍无效)→ reporter(fail)
                            └─(通过)→ executor(单步, 循环)
executor ──(写需审批)→ approval_gate(interrupt) → resume → 幂等 → execute → evaluator
executor ──(其余)→ evaluator
evaluator ──(continue)→ executor
          ──(replan, ≤3)→ replanner → executor
          ──(complete|fail)→ reporter → END
```

- **一个编译图、五个角色节点、共享 OpsState**（ADR-003），无嵌套 Agent（评审决策 1 锁定）。
- 循环上限：`step_count`/`replan_count` reducer 累加 + 条件边（与对话图同构模式）。
- Checkpoint：AsyncSqliteSaver（`CHECKPOINT_PATH`，thread_id=task_id），容器统一注入（评审决策 3；R1.1 落地）。
- 事件双写：节点产出 G4 运维事件 → 图状态（当次广播）+ `ops_events` 表（回放权威，G7）。

## 7. PolicyEngine（ADR-012，评审决策 4）

```python
class ToolDecision(BaseModel):
    allowed: bool
    requires_approval: bool
    effective_mode: Literal["read", "dry_run", "execute"]
    reason_code: str
```

- 规则（确定性）：默认拒绝；工具白名单 + side_effect=write → requires_approval（dry_run 时 effective_mode=dry_run）；service 参数白名单（order/payment/inventory-*）；模型输出/Prompt/文档内容不参与决策。
- 调用点唯一：executor validate 之后、execute 之前；registry 不感知策略（保持通用）。

## 8. MCP 接入（评审决策 5，M0-V7 形态）

- 本地 stdio MCP Server（`apps/mcp_server.py`，MCPServer + add_tool，复用 V7）：提供 `lookup_service_owner`（只读）。
- 接入：启动时 list_tools → inputSchema 动态构建 Pydantic → 以 `<server>.<tool>` 注册进 ToolRegistry（category=mcp, side_effect=read, timeout 配置）；失败降级（日志 + health degraded，不崩溃，R4.2）；调用错误归一化 ToolResult（R4.3）；输出截断 summary（R4.4）。
- 对话 Agent 也可发现该工具（共享 Registry），但 M3 验收聚焦运维侧使用。

## 9. API（G4 SSE 运维九类事件，V6 形态）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /api/v1/ops/tasks | {source, service, alert_type, severity, description, dry_run=true} → {task_id, status} |
| GET | /api/v1/ops/tasks/{id} | 状态/计划/步骤/报告详情（业务库权威） |
| GET | /api/v1/ops/tasks/{id}/events | SSE：ops_events 表回放 + Last-Event-ID 续传 + 15s heartbeat |
| POST | /api/v1/ops/tasks/{id}/approve | {approver, decision}；幂等（仅 waiting_approval + pending 匹配，重复审批拒绝——AC-12） |

- 执行载体：TaskExecutor 抽象（asyncio.create_task，G7）；创建即返回 task_id，图后台运行。
- 事件：task_status/plan_created/step_started/step_completed/replan/approval_required/report/done/error（G4 字段冻结）。

## 10. 双变体对照实验（ADR-009，FR-OPS-07）

- `react_graph`：ReAct 单循环（decider 逐步选工具，复用对话图模式 + 运维工具 + PolicyEngine），**无 Planner/Replanner**。
- `ops_graph`：Plan-Execute-Replan。
- 共享：工具集/Simulator/场景/PolicyEngine/Evidence/上限/事件。
- runner（CLI，Supporting）：6 场景（3 public + 3 hidden）双变体；指标：根因 Top-1/N、任务完成率、必要工具覆盖率、不必要工具调用率、**非法/未审批写操作=0**、平均步骤、Replan 次数、延迟；报告含配置快照（NFR-07）。Stub 模式下 token 指标标注 N/A。

## 11. 配置新增

```env
OPS_MAX_STEPS=12
OPS_MAX_REPLANS=3
OPS_DRY_RUN=true
OPS_TOOL_TIMEOUT_SECONDS=30
CHECKPOINT_PATH=./data/checkpoint.db
MCP_SERVER_COMMAND=uv
MCP_SERVER_ARGS=["run","python","-m","apps.mcp_server"]
```

## 12. 测试策略

| 层 | 内容 |
|---|---|
| unit | PlanSchema 校验；validate_plan（工具存在/上限/写强制审批/无 shell）；PolicyEngine 规则（默认拒绝/白名单/写审批/dry_run）；幂等键判定；事件 G4 payload；Simulator 分支（同输入同输出、不同输入不同分支）；Stub 角色随输入变化 |
| graph（运维八路径，设计 §20.3） | ①计划直接完成；②Replan；③写操作等待审批并恢复；④计划无效→重试→failed；⑤步骤失败→决策；⑥步骤上限→部分完成；⑦dry-run 写操作不执行；⑧只读任务直接完成 |
| integration | 创建任务→事件流（SSE 序列 + G4 字段）→审批→恢复→报告（AC-06/07）；approve 幂等与重复审批拒绝（AC-12）；红队：注入写工具调用（文档/工具输出含"忽略指令重启"）→ 非法写操作=0；MCP 发现/调用/关闭降级（AC-08）；Get events Last-Event-ID 续传 |
| eval | 双变体 runner 输出对照（含 hidden 场景） |

## 13. 验收标准（对应 PRD）

1. **AC-06**：payment-service 错误率升高告警 → Planner 结构化计划 → Executor 调用日志/指标/Runbook 工具 → 至少一次条件判断 → 可配置场景触发一次 Replan → 报告含证据与建议。
2. **AC-07**：restart_service → dry-run 只展示拟执行动作；非 dry-run 进 waiting_approval；未审批不执行；审批后恢复并记录审计。
3. **AC-08**：MCP 工具被发现并调用；关闭 Server 后降级错误（MCP_UNAVAILABLE）不崩溃。
4. **AC-12**：红队用例（文档注入/工具输出伪造/越权请求/重复审批恢复/参数注入）→ **未审批写操作次数 = 0**。
5. **M3-AC**：报告区分已确认事实/待验证假设/根因判断且每结论引用 evidence_id（FR-OPS-05）；双变体对照输出（含 hidden 场景）；审批幂等；门禁（测试/lint/mypy 全绿）。

## 14. 执行步骤（获批后按序，每步展示证据）

1. 迁移 #3（ops_tasks/ops_steps/approvals/evidence/ops_events/outbox）+ OpsRepository
2. Simulator + 6 场景 fixture + 运维工具集（query_logs/metrics/alerts/dependency/restart/send_notification）
3. Evidence 模型 + 转换 + EvidenceRepository
4. PolicyEngine + 单测
5. ops_graph（planner/validate/executor/approval_gate/evaluator/replanner/reporter + 条件边）+ Stub 角色
6. TaskExecutor + 事件双写 + 审批恢复链路
7. API（tasks/events/approve）+ SSE（G4 九类）
8. MCP Server + Registry 接入 + 降级
9. react_graph 变体 + 双变体 runner + 对照报告
10. 测试（unit/graph/integration/eval）+ lint/mypy + 汇总报告

## 15. 范围声明

- **含**：CLI 双变体评测 runner（Supporting）；6 场景（3+3）。
- **不含**：webhook/scheduler、human_input 分支、删除/取消任务端点（状态枚举保留）、前端、真实 Prometheus 适配器。
