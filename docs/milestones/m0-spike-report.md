# Milestone 0 — Spike 验证报告

> 状态：**完成（2026-08-08，Design Frozen 之后）**
> 计划：`docs/milestones/m0-spike-plan.md`；范围仅限 7 项基础能力，未开展业务开发。
> 环境：Windows 11 / Python 3.11.15 (uv) / Git Bash；Docker 本机不可用。

## 1. 版本锁定表（uv.lock，2026-08-08）

| 包 | 版本 | 备注 |
|---|---|---|
| fastapi | 0.141.1 | 原生 EventSourceResponse 能力不足（见 V6/Decision Impact） |
| uvicorn | 0.52.1 | |
| langchain / langchain-core | 1.3.14 / 1.5.3 | **LangChain 1.x**：字段名与 API 与 0.x 差异大 |
| langchain-openai | 1.4.2 | openai_compatible 走此适配器 |
| langgraph / langgraph-checkpoint / -sqlite | 1.2.10 / 4.2.0 / 3.1.1 | checkpoint 已并入 langgraph 命名空间 |
| langgraph-prebuilt | 1.1.0 | 无 create_agent；有 create_react_agent |
| pymilvus / milvus-lite | 3.0.1 / 3.2.0 | **pymilvus 3.x**：client 与 schema API 形态变化 |
| mcp | 2.0.0 | **MCP SDK 2.0**：FastMCP 移除，MCPServer 为规范高层形态 |
| pydantic / pydantic-settings | 2.13.4 / 2.15.0 | |
| sse-starlette | 3.4.8 | SSE 实际载体（见 V6） |
| pytest / pytest-asyncio | 9.1.1 / 1.4.0 | |

## 2. 验证记录（7/7 通过，逐项证据见 spike/*.py 输出与提交记录）

| # | 验证项 | 结果 | 关键发现 |
|---|---|---|---|
| V1 | Model Provider | ✅ | Fake/真实双路径；Fake 经 JsonOutputParser+Pydantic 校验跑通结构化输出；无 key 时 /health/ready 返回 degraded（构造即抛 OpenAIError，必须由 readiness 前置拦截）；1.x 字段名 model_name/openai_api_key/openai_api_base |
| V2 | StateGraph | ✅ | 条件边/循环/reducer 合并（plan×4+execute×3→counter=7）/stream 正常；get_graph() 无 to_dict，用 nodes/edges |
| V3 | Checkpoint | ✅ | interrupt 返回 `__interrupt__[Interrupt(value,id)]`；Command(resume=...) 按 thread_id 恢复；AsyncSqliteSaver 落盘 28KB；导入路径 langgraph.checkpoint.memory / .sqlite.aio |
| V4 | Tool Calling | ✅ | ToolRegistry 注册/校验/调用闭环；两层错误拦截（schema validation_error + 工具业务 error）均结构化不崩溃；invoke 需 dict；bind_tools 可用 |
| V5 | Milvus | ✅ | **Lite 3.2.0 支持原生 BM25/full-text + hybrid(RRF)**；dense top-2 正确；Lite 不支持 DataType.TEXT（用 VARCHAR+enable_analyzer）；full-text search 的 data 需 list 形式 |
| V6 | SSE | ✅ | POST 聊天流 7 事件序列 + 单调 id + data JSON；GET Last-Event-ID=2 重放 [3,4]；heartbeat 可观察；断连后服务端收到关闭回调 |
| V7 | MCP stdio | ✅ | 发现 2 工具（lookup_service_owner/calculate）；call_tool 返回结构化 JSON；Server 不可用时错误可捕获、进程存活 |

## 3. 风险结论与残留事项

1. **无阻塞风险**。7 项验收全部通过。
2. **Milvus Standalone 未在本机验证**（Docker 不可用）。ADR-014 风险点（原生 BM25）已在 **Lite 上清零**；Standalone 的验证移至 M1 作为可选步骤（有 docker 环境时补验），测试 profile 以 Lite 为准。
3. **MCP 降级错误形态**：Server 不可用时 SDK 抛出 anyio ExceptionGroup（可捕获但不够干净）——M1+ 需在 ToolRegistry 边界统一归一为 `MCP_UNAVAILABLE` 错误码（设计 §17 已有该码）。
4. **真实模型未调用**（无 key）。M1 起如需真实调用，由用户提供 key 后补验一次 openai_compatible 全链路。
5. **SSE 中文输出**：sse-starlette 对 dict 输出 repr 而非 JSON——端点必须显式 `json.dumps(..., ensure_ascii=False)`（G4 冻结的"data 均为 JSON"约束直接适用）。
6. **spike 产物**：`spike/` 目录为验证代码（最小样例），不入产品包；M1 起按技术设计 §5 结构重建 src 分层。

## 4. Decision Impact（Spike 结果对 ADR/设计假设的影响）

### 4.1 Milvus BM25 / full-text → ADR-014 ✅ 确认，无修改

- **Lite 3.2.0 原生支持 BM25 full-text 与 hybrid(RRF)**：正式 profile 与测试 profile 均可走 Milvus 原生路径，应用侧 BM25 fallback 不需要（ADR-006 的统一检索契约测试仍保留，仅作为防御性契约）。
- 实现要点（M1 生效）：Lite 不支持 `DataType.TEXT` → 文本字段用 `VARCHAR(max_length, enable_analyzer=True)`；BM25 经 `Function(type=FunctionType.BM25)` 产出 `SPARSE_FLOAT_VECTOR`；full-text/hybrid 检索的 `data` 必须为 list 形式；原生 `RRFRanker(k=60)` 可用（与设计 §8.3.1 一致）。
- 影响：ADR-014 正文无需修订；M1 Milvus Repository 的 schema 定义按上述形态落地。

### 4.2 LangGraph API → ADR-002 ✅ 确认，补充实现形态

- 显式 `StateGraph`（add_node/add_edge/add_conditional_edges/编译/stream）与设计完全一致，运维 Agent 与对话 Agent 均可按 ADR-002 用显式 StateGraph 实现。
- **checkpoint 包并入 `langgraph` 命名空间**（langgraph.checkpoint.memory / .sqlite.aio），与 ADR-015 的三种 profile 后端对应关系不变：InMemorySaver（单测）/ AsyncSqliteSaver（P0）/ AsyncPostgresSaver（生产，包名待 M1 锁定 langgraph-checkpoint-postgres）。
- interrupt/resume 形态：`interrupt(value)` 在 1.x 以 `__interrupt__: [Interrupt(value, id)]` 返回；恢复用 `Command(resume=...)` 按 thread_id 续跑——审批节点（ADR-007）与 G3（P0 保留 interrupt/resume 能力）直接可用。
- **Agent 快速构建 API 变化**：langgraph.prebuilt 无 `create_agent`，当前为 `langchain.agents.create_agent` 与 `langgraph.prebuilt.create_react_agent`。M2 按 ADR-009 精神，在同一数据集上对"显式 StateGraph 工具循环 / create_react_agent"做基线对照后确定对话图形态（ADR-002 允许，不构成基线修订）。
- 影响：ADR-002 无需修订；实现记录以上 API 形态即可。

### 4.3 MCP SDK → ToolRegistry ✅ 确认，补充边界实现要求

- **MCP SDK 2.0 重构**：`FastMCP` 移除；规范形态为 `MCPServer + add_tool(fn, name, description) + run_stdio_async()`（stdio 子进程直接跑）；`Apps`/`ToolBinding` 为 2.0 的 UI 资源绑定新概念，本项目不用。
- 客户端形态保留：`stdio_client(StdioServerParameters(command, args))` + `ClientSession`，`list_tools`/`call_tool` 可用；2.0 的 `Client` 高层类亦可选。
- **对 ToolRegistry 的实现要求（M1+）**：MCP 工具经 `<server>.<tool>` 命名空间注册（设计 §12 不变）；工具输入 Schema 由函数类型注解推导，接入 ToolRegistry 时按 V4 模式做二次 Pydantic 校验；**SDK 错误（anyio ExceptionGroup 等）必须在 Registry 边界归一为 `MCP_UNAVAILABLE`/`TOOL_TIMEOUT` 错误码**，保证上层 Agent 只看到结构化错误。
- 影响：ADR-012/§12 无需修订；M1+ 的 ToolRegistry 设计补一条"外部 SDK 异常归一化"实现约束。

### 4.4 其他设计假设确认（无需 ADR 修订）

- **SSE 载体**（技术设计 §15 预期内）：FastAPI 0.141 原生 EventSourceResponse 不支持 ping/heartbeat 与断连回调 → 直接用 sse-starlette 3.4.8（设计已预留"Spike 发现兼容问题则选择替代库"）；`client_close_handler_callable` 必须为 async 回调。
- **结构化输出**（§7）：`with_structured_output` 仅真实模型原生实现；Fake 模型用 JsonOutputParser + 显式 Pydantic 校验组成等价链（测试路径已定，M1 评测可用）。
- **模型构造即校验 key**：无 key 时 ChatOpenAI 构造抛 OpenAIError → readiness 必须前置拦截（V1 已验证 degraded 路径），与应用层"模型未配置标记 degraded"（技术设计 §22）一致。

## 5. 门禁结论

| 门禁 | 结果 |
|---|---|
| 7 项验收 | ✅ 全部通过（证据：spike/ 脚本输出 + 提交 5ae343e~ee44207） |
| 依赖版本锁定 | ✅ uv.lock 已提交 |
| 风险清单 | ✅ 零未决（残留事项均给出处置路径，无 blocker） |
| 报告获批 | ⏳ 等待用户批准 |

**批准后进入 Milestone 1（RAG vertical slice）**，按技术设计 §23 与 PRD Phase 1 实施，目标 AC-02、AC-11（RAG 部分）。
