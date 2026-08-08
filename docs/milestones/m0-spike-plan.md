# Milestone 0 — Spike 计划（基础能力验证）

> 状态：**待批准**（2026-08-08，Design Frozen 之后）
> 依据：技术设计 §23 Milestone 0；用户冻结指令限定范围（仅 7 项基础能力）

## 目标

验证 7 项基础能力在当前官方 API 下可用，锁定依赖版本，输出验证记录与风险结论，为 M1 业务开发扫清版本兼容风险。**不开展任何业务开发。**

## 范围（仅此 7 项）

1. Model Provider（ChatModel / Embedding / 结构化输出 / Fake 模型）
2. LangGraph StateGraph（状态合并、条件边、循环上限）
3. Checkpoint（InMemorySaver / AsyncSqliteSaver，interrupt + resume）
4. Tool Calling（ToolRegistry 最小实现 + Pydantic 参数校验）
5. Milvus 连接（Lite；含原生 BM25 可用性验证——ADR-014 风险清零）
6. SSE（POST 流式端点 / GET 事件流 + Last-Event-ID）
7. MCP stdio（本地 Server 发现 + 调用 + 降级）

## 明确不在 M0 范围（禁止）

- RAG 入库/检索/重排管线、对话 Agent 图、运维 Agent 图、审批、PolicyEngine、Evidence、
  前端、评测数据集与报告生成器、兼容层（/chat 等别名）、业务数据库表与 Alembic、
  Incident Simulator。以上均属 M1+。

## 验证项与验收标准

| # | 验证项 | 验收标准 |
|---|---|---|
| V1 | Model Provider | (a) ModelFactory 返回 Fake 与真实配置两种路径；(b) Fake 模型跑通一次 Pydantic 结构化输出；(c) 无真实 key 时应用可启动、health 标记 degraded 而非崩溃；(d) 记录 openai_compatible 端点结论 |
| V2 | StateGraph | 最小图（≥2 节点 + 条件边 + 循环）运行成功；状态正确合并；循环上限触发后正常终止；输出运行日志 |
| V3 | Checkpoint | (a) InMemorySaver 下 interrupt 后 resume 继续执行到 End；(b) AsyncSqliteSaver 同场景通过且 checkpoint 文件落盘可见；(c) 记录当前官方恢复 API 用法 |
| V4 | Tool Calling | (a) ToolRegistry 注册 1 个工具（Pydantic schema），图中调用成功；(b) 非法参数返回结构化校验错误不崩溃；(c) 记录当前 tool-calling 推荐 API 形态（为 M2 图结构提供证据） |
| V5 | Milvus | (a) Milvus Lite 连接、create collection、insert、dense 检索 top-k 正确；(b) 原生 BM25/full-text 在 Lite 的可用性结论（支持/不支持 → 据此确认正式与测试 profile 的 BM25 路径）；(c) 记录 pymilvus 版本与 API 形态 |
| V6 | SSE | (a) POST 流式端点按序发出 metadata/token/done，data 为 JSON；(b) GET 端点事件 id 单调递增、按 Last-Event-ID 重放；(c) heartbeat（~15s）可观察；(d) 客户端断开后服务端任务取消 |
| V7 | MCP stdio | (a) 本地 stdio Server（1 个只读工具）被 client 发现；(b) 调用成功返回结构化结果；(c) 关闭 Server 后返回明确错误（MCP_UNAVAILABLE）且进程不崩溃 |

## 环境与工具

- Python 3.11 + uv（Git Bash on Windows）
- Milvus Lite（本地文件）；Milvus Standalone（docker compose）仅当 Lite 无法验证原生 BM25 时启用
- 真实模型 key 可选：无 key 时全部验证用 Fake 完成；有 key 则补一次真实调用
- 建议 `git init`（EvalRun 的 NFR-07 需要 commit 记录）

## 执行步骤

1. `git init` + `uv init` 同阶段完成：最小项目骨架（pyproject.toml、`src/oncall_agent` 包、`.env.example` 配置骨架、.gitignore），首次提交
2. `uv lock` 锁定依赖版本，记录版本表
3. V1~V7 逐项实现最小样例并运行验证（每项输出运行证据）
4. 汇总：验证记录、版本锁定表、风险结论（官方 API 与设计假设的差异 → 需 ADR 微调时提出）
5. 输出 `docs/milestones/m0-spike-report.md`，等待批准进入 M1

### 报告要求：Decision Impact 小节

`m0-spike-report.md` 必须包含 Decision Impact 小节，记录每项 Spike 结果对 ADR/设计假设的影响，特别关注：

- Milvus BM25 / full-text 能力对 **ADR-014** 的影响（Lite 是否支持原生 BM25 → 测试 profile 的 fallback 路径确认；Standalone API 形态）；
- LangGraph 当前 API 对 **ADR-002** 的影响（显式 StateGraph 的节点/边/条件边/checkpoint/streaming 用法是否与设计一致；结构化输出与 interrupt 的官方形态）；
- MCP SDK 对 **ToolRegistry** 的影响（<server>.<tool> 命名空间映射方式、二次 Schema 校验点、降级错误路径）。

## 里程碑门禁

全部 7 项验收通过 + 依赖版本锁定 + 风险清单零未决（或已给出解决方案）+ 报告获批 → 进入 M1。
