# Milestone 2 — Conversation Vertical Slice 实现计划

> 状态：**待批准**（2026-08-08，M1 验收通过后）
> 依据：PRD Phase 2（AC-03/04/05）、技术设计 §9（对话 Agent）/§15（SSE）、ADR-002/004/008/009/011/013/015/017、G4（SSE payload 冻结）、M0-V2~V6 与 M1 结论
> 范围：ReAct 工具循环 + RetrievalService 工具集成 + window/summary 记忆 + SSE 流式 + `/api/v1/chat`
> **不含**：Ops Agent / Human approval / 长期记忆 / Frontend / MCP

## 1. 设计要点（用户重点审查项）

### 1.1 LangGraph StateGraph 设计（ADR-002，M0-V2 验证形态）

显式 StateGraph（对话图 `conversation_graph`），节点与条件边完全可观测，与运维图同构：

```
START → load_memory → agent_model ──┬─(有 tool_calls 且未达上限)→ execute_tools → agent_model(循环)
                                    ├─(达上限)→ finalize（安全收尾，不崩溃）
                                    └─(无 tool_calls)→ generate_final → save_memory → END
```

```python
class ConversationState(TypedDict):
    session_id: str
    messages: Annotated[list[BaseMessage], add_messages]   # 当前 graph execution message flow（仅图内）
    memory: ChatMemoryContext                                # load_memory 注入的上下文（只读）
    tool_call_count: Annotated[int, add]                     # 循环上限判定
    tool_events: list[ToolEvent]                             # SSE 事件缓冲（G4 schema）
    citations: list[Citation]                                # 知识工具引用汇集
    final_answer: str | None
    error: str | None
```

**状态职责（用户冻结）**：

| 状态/存储 | 职责 |
|---|---|
| `chat_messages`（业务库） | **业务事实源**：权威持久化，跨轮查询/记忆读取 |
| `memory` | load_memory 注入的**上下文**（摘要+最近消息），只读 |
| `messages` | **当前 graph execution message flow**（图内当轮消息流） |
| checkpoint（thread_id=session_id） | **graph recovery state**（图恢复状态） |

- **单次工具调用基线（ADR-017）**：无独立路由；同一图，`AGENT_MAX_TOOL_CALLS=1`（评测配置）vs 8。
- 条件边 `route`：`tool_call_count >= max → finalize`；有 tool_calls → execute；否则 → generate_final。

### 1.2 Agent loop 最大 tool call 限制（FR-CHAT-01 / 质量门禁）

- `AGENT_MAX_TOOL_CALLS=8`（配置）；图条件边硬性判定，达上限走 **finalize 安全收尾**：基于已收集的工具观察与引用生成最终回答，绝不无界循环。
- 单工具超时：`asyncio.wait_for`，时长取 ToolMetadata.timeout_seconds（默认 30s）；超时/异常 → 结构化观察反馈给模型（FR-CHAT-01），不崩溃。

### 1.3 ToolRegistry 边界（V4 验证形态，产品化）

`src/oncall_agent/tools/`：

- `registry.py`：`ToolRegistry.register(tool, ToolMetadata)` / `get(name)` / `validate_and_invoke(name, args)`——Pydantic schema 校验 → 调用 → 统一 **ToolResult**（用户冻结）；预留 `<server>.<tool>` 命名空间（M3 MCP 接入）。
- `schemas.py`：ToolMetadata（category/side_effect/risk_level/timeout，设计 §9.3）。
- **ToolResult 统一契约（用户冻结）**——所有工具输出必须转换为结构化结果：

```python
class ToolResult(BaseModel):
    tool_name: str
    status: Literal["success", "validation_error", "error", "timeout"]
    data: dict | None = None
    error: str | None = None
    duration_ms: int
    citations: list[Citation] = []   # 知识类工具携带引用
```
- M2 工具集（对话 Agent 只读）：
  - `query_knowledge_base`（**复用 M1 RetrievalService**，入参 {query, top_k}，输出 RagAnswer+citations）；
  - `calculate`（V4 安全计算器）；
  - `get_service_status`（**AC-03 支撑，用户冻结**：M2 为 deterministic fixture read-only tool——按 service 读取 fixture 返回不同状态，模拟≠伪装；**M3 由 Incident Simulator 替换实现但保持 Tool contract**，上层 Agent/Registry 无需改动）。
- 对话 Agent 默认不暴露写工具（§9.3）。

### 1.4 Memory 与业务消息存储职责划分（ADR-015 / G6）

| 存储 | 职责 | 说明 |
|---|---|---|
| `chat_sessions` / `chat_messages`（SQLite + Repository） | **业务权威**：会话、消息、摘要 | API 查询、记忆读取、多轮持久化全部走这里（Alembic 迁移 #2） |
| LangGraph checkpoint（thread_id=session_id，P0 AsyncSqliteSaver） | 仅图执行状态 | 不作为业务查询来源；为未来 interrupt（审批/人工）预留恢复能力（G3） |

- `ChatMessageRepository`：append_message / list_recent（按消息数或 token 裁剪）/ get_session / update_summary。
- `WindowMemory`（FR-CHAT-02）：最近 `MEMORY_WINDOW_MESSAGES=12` 条或 token 上限裁剪；按 session_id 隔离（会话数据不串线，AC-04）。
- `SummaryMemory`（FR-CHAT-03）：历史 token > `MEMORY_SUMMARY_TRIGGER_TOKENS=6000` 时摘要较早消息（结构化：已确认事实/用户目标/关键约束/未解决问题，§9.4）→ 写入 `chat_sessions.summary`，保留最近消息；**摘要失败回退 window**；摘要不是可信事实库（ADR-004）。
- **上下文优先级（用户冻结）**：当前用户消息 > 最近 window 消息 > summary。Summary 仅用于上下文压缩，不作为事实库；对影响权限/副作用的事实必须从业务库重新读取（原则记录，M2 无副作用工具）。
- 摘要生成：真实 LLM 路径 + **确定性摘要 Stub**（随消息变化，明示，无 key 环境/CI 用）。

### 1.5 SSE event schema 复用（G4 冻结，V6 验证形态）

- `POST /api/v1/chat/stream`：sse-starlette `EventSourceResponse`（FastAPI 原生缺 ping/断连回调，M0-V6 结论）；data 统一 `json.dumps(ensure_ascii=False)`（M0-V6 结论）；事件 id 单调递增；heartbeat 15s；`client_close_handler_callable`（async，M0-V6）检测断连 → 取消生成（`request.is_disconnected` + asyncio cancel）；error 事件后关闭连接。
- 事件序列（G4 冻结字段）：`metadata{session_id, trace_id, model, started_at}` → `token{text}`*（真实模型 astream；Stub 按字符确定性切块）→ 工具调用时 `tool_start{tool_name, call_id, arguments_summary}` / `tool_result{tool_name, call_id, status, summary, duration_ms}` → `citation{citation_id, source_name, page_number, title_path}` → `done{resource_url, usage?, duration_ms}`；错误 → `error{code, message, trace_id}`。
- 前端约束（设计 §15）：本里程碑无前端；SSE 契约按 Fetch streaming 客户端消费设计（测试用 httpx/TestClient 流式验证，等价 M0-V6）。

### 1.6 /api/v1/chat API（FR-API-01/02，ADR-011 规范入口）

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| POST | /api/v1/chat | {session_id, message, memory_mode: window\|summary, knowledge_base_id?} | {answer, citations[], tool_calls[]摘要, trace_id, usage?, latency_ms} |
| POST | /api/v1/chat/stream | 同上 | SSE 事件流（§1.5） |

- memory_mode 持久化到 chat_sessions（首次会话按请求值建 session，后续以 session 记录为准，冲突时以 session 记录为准并返回说明——AC-04 隔离验证）。
- ChatService（application 层）：事务边界、调图、落消息、组装响应；兼容层 `/chat` 别名仍不在 M2（保持 ADR-011）。

### 1.7 附带补齐（M1 后置，契约冻结）

- `GET /api/v1/documents`、`GET /api/v1/documents/{id}`（含 versions）、`GET /api/v1/documents/{id}/versions`——Spec 001 契约已冻结，M2 顺手补齐（小改动，复用 Repository）。

## 2. 配置新增

```env
MEMORY_MODE=summary                     # 默认 summary（设计 §6 示例值）
MEMORY_WINDOW_MESSAGES=12
MEMORY_SUMMARY_TRIGGER_TOKENS=6000
AGENT_MAX_TOOL_CALLS=8
```

## 3. 测试策略

| 层 | 内容 |
|---|---|
| tests/unit | WindowMemory 裁剪（消息数/token）、SummaryMemory 触发条件与回退、ChatMessageRepository CRUD、ToolRegistry 校验/错误、ConversationState reducer、SSE payload 序列化（G4 字段完备性） |
| tests/graph（设计 §20.3 对话四条路径） | ① 直接回答（无工具）；② 单次工具调用后回答（max_tool_calls=1，ADR-017 基线）；③ 工具失败降级（错误作为观察继续）；④ 超过循环上限 → finalize 安全收尾 |
| tests/integration | `/api/v1/chat` 普通响应（answer/citations/tool_calls/trace_id）；`/chat/stream` SSE 事件序列与 G4 schema 断言；跨轮 window 记忆（引用最近对话，AC-04）；summary 触发与"摘要不是事实库"（改事实后 window 正确、摘要旧）；两会话不串线；AC-03 用例（订单服务状态 + 处理手册 → 两工具调用合并回答）；错误 envelope 复用（非法 session/message → 422） |

新增依赖：无（MCP 不在 M2）。

## 4. 验收标准（对应 PRD）

1. **AC-03**：问"订单服务当前状态以及相关处理手册"→ 至少调用 `get_service_status` 与 `query_knowledge_base` 两工具，最终回答合并两者结果（集成测试 + 演示）。
2. **AC-04**：window 模式引用最近对话；summary 超阈值生成摘要并保留最近消息；两个 session 数据不串线。
3. **AC-05**：`/chat/stream` 逐步输出 token/工具状态/引用；客户端断开后服务端取消，不无界运行。
4. **图路径门禁**：对话四条图路径测试全绿；循环上限硬性生效（`tool_call_count` 断言）；单次基线（max_tool_calls=1）与循环在**同一数据集**上对照的评测入口保留（ADR-017，对话评测完整对照属 M5，M2 提供 graph 路径级证据）。
5. **门禁**：unit + graph + integration 全绿；ruff/mypy 通过；SSE 事件字段严格等于 G4 冻结 schema；无硬编码（Fake/Stub 明示且随输入变化）。

## 5. 执行步骤（获批后按序，每步展示证据）

1. Alembic 迁移 #2（chat_sessions / chat_messages）+ ChatMessageRepository（单元测试）
2. ToolRegistry 产品化 + 三工具（query_knowledge_base 复用 RetrievalService / calculate / get_service_status fixture 读）
3. 记忆模块：WindowMemory / SummaryMemory（摘要 LLM + Stub 双路径）
4. conversation_graph（StateGraph + 条件边 + 上限 + finalize）+ ChatService
5. API：`/api/v1/chat`、`/api/v1/chat/stream`（G4 SSE）+ M1 后置文档端点
6. 测试（unit/graph/integration）+ lint/mypy + 汇总报告 `docs/milestones/m2-conversation-report.md`

## 6. 范围声明与风险

- **不含**（用户指定）：Ops Agent、Human approval、长期向量记忆、Frontend。
- **MCP 不在 M2**（用户范围未含）：AC-08 验收顺延至 M3（运维里程碑含 MCP 工具集），对话 Agent 的 MCP 工具接入随之落地——请留意此范围调整。
- **get_service_status 为简化实现**（fixture 读取，无 Simulator 引擎）：M3 由 Incident Simulator 取代/演进，本工具保持兼容接口。
- **摘要 Stub 局限**（明示）：确定性提取，不等同真实摘要质量；真实 LLM 摘要需 key（M5 对照）。
