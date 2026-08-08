# Spec 002: Conversation Vertical Slice

> 状态：**待批准**（2026-08-08）
> 依据：`docs/milestones/m2-conversation-plan.md`（已批准，含 4 项冻结要求）、PRD Phase 2（AC-03/04/05）、技术设计 §9/§15、ADR-002/004/008/011/013/015/017、G4 SSE payload 冻结、M0-V2~V6 与 M1 结论
> 范围：ReAct 工具循环 + RetrievalService 工具集成 + window/summary 记忆 + SSE 流式 + `/api/v1/chat`
> **不含**：Ops Agent / Human approval / 长期向量记忆 / Frontend / MCP（AC-08 顺延 M3）

---

## 1. Agent Decision Boundary（决策边界，ADR-008）

| 决策主体 | 决策内容 |
|---|---|
| **LLM（语义不确定）** | 是否调用工具、调用哪个工具、工具参数候选、最终回答内容、摘要内容（summary 模式） |
| **确定性代码** | 循环上限、工具白名单与参数校验、ToolResult 归一化、记忆加载/保存、引用处理、SSE 事件发射、错误归一化、超时控制 |

- 模型只能提出**工具调用候选**；执行由 ToolRegistry 确定性把关（§2）。
- **Stub 模型（测试/CI 替身，明示）**：无 key 环境下驱动图路径测试（含工具循环路径）的确定性替身——按输入决定调用/回答（随输入变化，非硬编码）；**它不是产品路由**，产品路径唯一：真实 LLM 决策（ADR-017 不冲突：单次基线 = 评测配置 `max_tool_calls=1`，无独立路由）。

## 2. Tool Lifecycle（工具生命周期）

```
模型提出 tool_call 候选
 → Registry.get(name)                     （白名单，未知工具 → validation_error）
 → args_schema.model_validate(args)       （Pydantic 校验，失败 → validation_error）
 → asyncio.wait_for(invoke, timeout)      （ToolMetadata.timeout_seconds，超时 → timeout）
 → 工具执行
 → 统一 ToolResult                        （成功/失败均结构化，绝不抛异常出图）
 → 转 ToolMessage 观察反馈模型 + tool_events（SSE）
```

**ToolResult 统一契约（冻结要求 2）**——所有工具输出必须转换为：

```python
class ToolResult(BaseModel):
    tool_name: str
    status: Literal["success", "validation_error", "error", "timeout"]
    data: dict | None = None
    error: str | None = None
    duration_ms: int
    citations: list[Citation] = []   # 知识类工具携带引用
```

**M2 工具集**（全部只读，对话 Agent 不暴露写工具）：

| 工具 | 输入 | 输出要点 | 说明 |
|---|---|---|---|
| query_knowledge_base | {query, top_k?} | data={answer, citations} | 复用 M1 RetrievalService（同一服务实例注入） |
| calculate | {expression, scale?} | data={result} | V4 安全计算器（白名单字符） |
| get_service_status | {service} | data={service, status, updated_at} | **确定性 fixture 只读工具（冻结要求 4）**：按 service 读 fixture 返回不同状态；M3 由 Simulator 替换实现，**Tool contract 不变** |

## 3. Graph Node / Event Mapping（图节点与 SSE 事件映射）

```mermaid
flowchart TD
    START --> LOAD[load_memory]
    LOAD --> AGENT[agent_model]
    AGENT -->|tool_calls & 未达上限| EXEC[execute_tools]
    EXEC --> AGENT
    AGENT -->|tool_calls & 达上限| FIN[finalize]
    AGENT -->|final answer| GEN[generate_final]
    FIN --> SAVE[save_memory]
    GEN --> SAVE
    SAVE --> END
```

| 节点 | 职责 | SSE 事件 |
|---|---|---|
| load_memory | 读 chat_messages 业务事实源 → 注入 memory（优先级：当前用户消息 > 最近 window > summary） | （无） |
| agent_model | LLM 决策：tool_calls 或 final answer | 工具决策产生时发 `tool_start{tool_name, call_id, arguments_summary}`（每候选一个） |
| execute_tools | ToolRegistry 执行 → ToolResult → ToolMessage 观察 | `tool_result{tool_name, call_id, status, summary, duration_ms}`（每个工具） |
| generate_final / finalize | 生成最终回答（finalize 为安全收尾：基于已收集观察，不崩溃） | `token{text}`*（astream 或 Stub 确定性切块）→ `citation{citation_id, source_name, page_number, title_path}`* → `done{resource_url, usage?, duration_ms}` |
| save_memory | 当轮消息写 chat_messages；summary 触发检查与写入 | （无） |
| 错误路径 | 任何 OnCallError → 归一化 | `error{code, message, trace_id}` 后关闭连接 |

- **状态职责（冻结要求 1）**：`chat_messages`=业务事实源（Repository 权威）；`memory`=load_memory 注入的上下文（只读）；`messages`=当前 graph execution message flow（图内当轮）；`checkpoint`=graph recovery state（thread_id=session_id，P0 AsyncSqliteSaver，G3 预留 interrupt 恢复能力）。
- `metadata{session_id, trace_id, model, started_at}` 由 API 层在流启动时发射（一次）。
- 循环上限：`AGENT_MAX_TOOL_CALLS=8`；`tool_call_count` 达上限 → finalize（第四条图路径测试覆盖）。

## 4. Memory Behavior（记忆行为，FR-CHAT-02/03 + 冻结要求 3）

- **上下文组装优先级（冻结）**：当前用户消息 > 最近 window 消息 > summary。window 为业务库读取的最近消息（`MEMORY_WINDOW_MESSAGES=12` 或 token 裁剪）；summary 仅当触发（历史 > `MEMORY_SUMMARY_TRIGGER_TOKENS=6000`）时生成并置于最末。
- **摘要**：较早消息 → 结构化摘要（已确认事实/用户目标/关键约束/未解决问题，§9.4）→ 写 `chat_sessions.summary`；保留最近消息；**摘要失败回退 window**。
- **摘要不是事实库（ADR-004）**：上下文只做压缩展示；对影响权限/副作用的事实必须从业务库重新读取（原则记录——M2 无副作用工具，M3 审批读取走业务库）。
- **Stub 摘要**（测试/CI）：确定性提取最近 window 前置文本并标注，随输入变化；真实 LLM 摘要需 key（M5 对照）。
- 会话隔离：按 session_id；两会话数据不串线（AC-04）。
- memory_mode（window|summary）持久化于 chat_sessions；冲突时以 session 记录为准。

## 5. SSE Contract（G4 冻结字段，M0-V6 验证形态）

`POST /api/v1/chat/stream`（请求同 /chat）：

- 载体：sse-starlette `EventSourceResponse`（FastAPI 原生缺 ping/断连回调——M0-V6）；data 统一 `json.dumps(ensure_ascii=False)`；事件 id 单调递增（1..n）；heartbeat 约 15s；`client_close_handler_callable`（async）检测断连 → 取消生成（request.is_disconnected + asyncio cancel）；error 事件后关闭连接。
- 事件字段（**严格等于 G4**）：

```
metadata      {session_id, trace_id, model, started_at}
token         {text}
tool_start    {tool_name, call_id, arguments_summary}
tool_result   {tool_name, call_id, status, summary, duration_ms}
citation      {citation_id, source_name, page_number, title_path}
done          {resource_url, usage?, duration_ms}
error         {code, message, trace_id}
```

- 事件序列：`metadata → [token*] → [tool_start/tool_result]* → [citation]* → done`；error 替代 done 并关闭。
- 前端约束：POST + Fetch 流式客户端消费（本里程碑无前端，测试用流式客户端等价验证——M0-V6 方法）。

## 6. API Contract

### 6.1 `POST /api/v1/chat`

请求：
```json
{"session_id": "sess_1", "message": "订单服务当前状态以及相关处理手册",
 "memory_mode": "summary", "knowledge_base_id": "kb_default"}
```

响应：
```json
{"answer": "订单服务当前状态正常。相关处理手册：……",
 "citations": [{"citation_id": "D1-C2", "source_name": "订单服务接入手册.md", "page_number": null, "title_path": ["常见问题"]}],
 "tool_calls": [{"name": "get_service_status", "status": "success"},
                {"name": "query_knowledge_base", "status": "success"}],
 "trace_id": "tr_...", "usage": null, "latency_ms": 612}
```

校验：session_id/message 必填（422 VALIDATION_ERROR）；knowledge_base_id 仅 kb_default（422）；错误 envelope 复用（G8）。

### 6.2 `GET /api/v1/documents` 系列（M1 后置补齐，Spec 001 契约）

- `GET /api/v1/documents`、`GET /api/v1/documents/{id}`（含 versions）、`GET /api/v1/documents/{id}/versions`——按 Spec 001 §4.2/4.3 字段返回。

## 7. Acceptance Criteria

| # | 标准 | 验证方式 |
|---|---|---|
| M2-AC1 | AC-03：问"订单服务当前状态以及相关处理手册"→ 调用 get_service_status + query_knowledge_base 两工具，最终回答合并两者结果 | 集成测试 + 演示 |
| M2-AC2 | AC-04：window 模式引用最近对话；summary 超阈值生成摘要并保留最近消息；两会话不串线 | 集成测试（跨轮断言） |
| M2-AC3 | AC-05：流式逐步输出 token/工具状态/引用；客户端断开后服务端取消 | SSE 测试（断连回调断言，M0-V6 方法） |
| M2-AC4 | 对话四条图路径全绿：直接回答 / 单次工具后回答（max_tool_calls=1）/ 工具失败降级 / 循环上限 finalize | tests/graph |
| M2-AC5 | ToolResult 统一契约：全部工具输出 success/data/error/timeout 结构化；无异常出图 | unit + graph |
| M2-AC6 | 记忆优先级（冻结）：当前消息 > window > summary；摘要失败回退 window | unit + integration |
| M2-AC7 | SSE 事件字段严格等于 G4 冻结 schema | 字段级断言 |
| M2-AC8 | 门禁：unit+graph+integration 全绿；ruff/mypy 通过；无硬编码（Stub 明示） | 命令执行 |

**对照 PRD**：M2-AC1~3 对应 AC-03/04/05；AC-08（MCP）顺延 M3。

## 8. Test Cases

### 8.1 Unit

| ID | 用例 | 预期 |
|---|---|---|
| U-11 | WindowMemory 裁剪：超 12 条丢弃最旧 | 保留最近 12 |
| U-12 | SummaryMemory 触发：>6000 token 生成摘要 | summary 写入、最近消息保留 |
| U-13 | Summary 失败回退 window | 不破坏原状态，走 window |
| U-14 | 上下文优先级：当前消息 > window > summary | 组装顺序断言 |
| U-15 | ToolRegistry：未知工具 / 参数校验失败 / 运行时错误 → ToolResult 三态 | 结构化、不抛异常 |
| U-16 | ToolResult duration_ms 记录 | ≥0 |
| U-17 | SSE payload 字段完备性（G4） | 每事件字段严格匹配 |

### 8.2 Graph（tests/graph）

| ID | 路径 | 预期 |
|---|---|---|
| G-01 | 直接回答（无工具） | final answer 产出，无 tool 事件 |
| G-02 | 单次工具后回答（max_tool_calls=1） | 恰 1 次工具调用后回答 |
| G-03 | 工具失败降级 | ToolResult.error 作为观察，Agent 继续 |
| G-04 | 循环上限 | tool_call_count 达上限 → finalize，不无界 |

### 8.3 Integration

| ID | 用例 | 预期 |
|---|---|---|
| I-12 | /api/v1/chat 普通响应（answer/citations/tool_calls/trace_id） | 字段齐全 |
| I-13 | /chat/stream 事件序列 + G4 字段 | 序列与 schema 断言 |
| I-14 | 跨轮 window 记忆（会话内引用最近对话） | 第二轮回答引用第一轮事实 |
| I-15 | summary 触发后新事实优先于旧摘要 | 优先级断言 |
| I-16 | 两会话隔离 | 互不串线 |
| I-17 | AC-03 两工具合并回答 | tool_calls 含两工具 |
| I-18 | 非法请求 422 envelope | VALIDATION_ERROR |
| I-19 | 文档列表/详情/版本端点（M1 后置） | Spec 001 契约字段 |

## 9. 配置新增

```env
MEMORY_MODE=summary
MEMORY_WINDOW_MESSAGES=12
MEMORY_SUMMARY_TRIGGER_TOKENS=6000
AGENT_MAX_TOOL_CALLS=8
```

## 10. 与 ADR 对应

- **ADR-002**：显式 StateGraph（节点/条件边/循环上限可观测，与 M3 运维图同构）。
- **ADR-004**：summary 是会话压缩记忆，不是可信事实库；跨会话长期记忆不在 M2。
- **ADR-008**：决策边界表（§1）——LLM 只做语义决策，其余确定性。
- **ADR-011**：规范入口 /api/v1；兼容层别名不在 M2。
- **ADR-013/015**：模型走 ModelFactory 协议；业务库 Repository 权威，checkpoint 仅图恢复（状态职责表）。
- **ADR-017**：单次基线 = max_tool_calls=1 评测配置，无独立路由。
- **G4**：SSE 字段严格冻结。
