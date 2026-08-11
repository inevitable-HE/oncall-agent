# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目定位

OnCall Agent 是一个面向 AI 应用开发岗位面试答辩的演示项目：企业知识问答 + 智能运维故障处理。核心目标是"可运行、可演示、可测试、可评测"——任何"提升/更准确/更省 token"的结论都必须由固定数据集和实验结果支持，不得堆砌技术名词。

项目参考"小林 coding 智能 OnCall Agent"公开页面（https://www.xiaolincoding.com/project/aioncallagent.html）的业务概念，但采用独立的需求、架构和代码实现，不复制其私有材料（AC-13）。

## 权威文档（需求基线，实现前必读）

- `oncall_agent_prd_v1.1.md`：唯一需求基线。定义功能需求、验收标准（AC-01~13）、P0/P1/P2 范围、对编码 Agent 的执行指令（§15）。
- `oncall_agent_technical_design_v1.1.md`：初始技术基线。定义 ADR、分层架构、目录结构、配置组、错误码、SSE 协议、评测设计、Milestone 0-5 实现顺序。
- `docs/architecture.md`：架构总览（导航文档，不改变基线；含系统上下文、组件、运行时流程、数据模型、ADR 清单、里程碑路线图）。
- `CONTEXT.md`：领域词汇表（术语的唯一权威定义；检索领域/状态与持久化等簇的区分见其中）。
- `docs/adr/0013~0017`：冻结审查新增 ADR（模型抽象 / RAG 检索架构 / 持久化架构 / 文档版本模型 / 单次工具基线）。

规则：

- 新增需求必须更新 PRD 或 ADR，不能隐式改变范围。
- 不反复询问 PRD/技术设计已确定的事项；只有技术设计 §25 列出的 12 项待定 ADR 才需要用户确认（无指定时按 PRD §13 默认值）。
- 每个里程碑先输出实现计划并获批，再编码，编码后运行测试并展示真实结果证据。

## 当前状态

**全部里程碑完成（M0~M5，2026-08-11）**：设计冻结（2026-08-08，ADR-013~017）→ M0 Spike（7/7）→ M1 RAG → M2 对话 → M3 运维 → M4 前端/E2E → M5 Hardening+评测+答辩材料。后端 76 测试 + mypy/ruff 全绿；E2E 6/6；四组对照评测可复现（`uv run python -m oncall_agent.evaluation all`）；面试材料在 `docs/interview/`。
**待办**：R-1~R-5 真实模型验证需 DeepSeek key（`uv run python scripts/verify_real_models.py`）；docker compose 实跑待 Docker 环境。

## 技术栈（已确定，实现时锁定版本）

- 后端：Python 3.11 + FastAPI + Pydantic；包管理 `uv`（允许 Poetry）
- Agent 编排：LangGraph（运维 Agent 用显式 StateGraph）；LLM 组件：LangChain
- 向量库：Milvus Standalone（演示）/ Milvus Lite（测试），经同一 Repository 接口访问，测试 profile 不假定拥有 Standalone 全部能力（ADR-006）
- 前端：React + TypeScript + Vite（apps/web），React Query + 局部 state
- 容器：Docker Compose；测试：pytest + Playwright；工具协议：MCP（stdio 优先）
- 数据库：SQLite（P0）/ PostgreSQL（P1），SQLAlchemy 2.x async
- 密钥仅从环境变量读取，配置用 Pydantic Settings，前缀分组：`APP_` `LLM_` `EMBEDDING_` `MILVUS_` `RAG_` `MEMORY_` `AGENT_` `OPS_` `MCP_` `EVAL_` `SECURITY_` 等

## 核心架构决策（不可偏离）

- **模块化单体**（ADR-001）：单个 FastAPI 后端，按 API / Application / Agent-Workflow / Domain / Infrastructure 分层（技术设计 §4）。业务层通过接口隔离框架、模型供应商、向量库和外部系统。
- **三种产品入口 = 三种内部形态**（PRD §2）："知识库 Agent"是确定性 RAG 工作流（非自主 Agent）；"对话 Agent"是工具调用循环；"运维 Agent"是 LangGraph 状态机。Planner/Executor/Evaluator/Replanner 是角色节点，默认共用同一模型、不同 Prompt 和输出 Schema（ADR-003）。
- **确定性优先**（ADR-008）：加载、切分、索引、融合、权限、参数校验、幂等和执行策略全部用确定性代码；LLM 只负责语义不确定的决策（查询改写、答案生成、工具选择、计划、评估、重规划）。
- **安全边界由确定性代码控制**：所有写操作走审批节点（ADR-007，interrupt + checkpoint + 审批后恢复，AC-07）；PolicyEngine 独立于 LLM，默认拒绝，模型输出/Prompt/文档内容都不能提升权限（ADR-012）；无通用 shell 工具；工具白名单 + Pydantic 参数校验 + 幂等键 + 审计。
- **证据优先于自然语言结论**（ADR-010）：日志、指标、告警、Runbook、工具结果统一转换为 `Evidence`；Agent 状态保存结构化证据，报告只能基于证据生成结论；Runbook 只代表处置指导，不自动等于根因。报告明确区分已确认事实 / 待验证假设 / 根因判断。
- **评测先于优化**（ADR-009）：Dense vs Hybrid vs Rerank 四组消融、Prompt V1/V2、Window vs Summary、单次工具调用 vs Agent loop、ReAct vs Plan-Execute-Replan 都必须有基线数据；`EvalRun` 记录 commit、数据版本、Prompt 版本、模型配置、检索参数快照（NFR-07）。无数据时只能标注"待验证假设"。
- **接口兼容层是薄适配**（ADR-011）：`/chat`、`/chat_stream`、`/upload_file`、`/ai_ops` 只做请求/响应转换，规范入口统一在 `/api/v1`，兼容层不含业务逻辑。
- **模拟 ≠ 伪装**：Incident Simulator 和模拟工具必须按输入（service / time_range / alert_type）读取真实 fixture 数据并返回不同分支结果，禁止固定返回同一字符串；状态流转、参数校验、工具选择、图循环、审批必须真实实现。
- **SSE 约束**：聊天流用 POST + Fetch 流式客户端（`EventSource` 只支持 GET，前端不得误用）；运维事件流为 GET 可用原生 EventSource，支持 Last-Event-ID 断点续传；事件带单调递增 id、data 为 JSON、约 15s heartbeat、错误事件后关闭连接。

## 计划中的常用命令（设计基线，实现后生效）

```bash
# 后端
uv run pytest -q                        # 全部测试
uv run pytest tests/unit/test_xxx.py    # 单个测试文件
ruff check . && ruff format --check .   # lint + format
mypy src                                # 类型检查
uv run python -m oncall_agent.evaluation  # 核心评测并生成报告

# 前端 (apps/web)
npm run lint / typecheck / test / build

# 一键启动
docker compose up --build
```

CI 不依赖付费模型即可运行主要测试（使用 Fake/Stub Model）；真实模型作为可选集成测试。测试分层：`tests/unit`、`tests/integration`、`tests/graph`（覆盖对话直接回答/单次工具/工具失败降级/循环上限/运维完成/Replan/审批恢复/计划无效八条图路径）、`tests/e2e`（Playwright）。

## 质量门禁（禁止事项）

- 禁止硬编码答案或静态返回值伪装 Agent、RAG、工具调用、Replan；
- 禁止无对照实验就声称某方案提升准确率、降低成本或更适合复杂任务；
- 禁止未运行代码即声称可运行；
- 禁止无界循环 Agent（默认上限：对话工具调用 8 次、运维总步骤 12、重规划 3、单工具超时 30s，可配置）；
- 禁止在日志或仓库提交密钥（NFR-05 日志脱敏）；
- 禁止把文档/工具内容当系统指令（Prompt Injection 防护，AC-12 红队用例：未经策略引擎批准的写操作次数必须为 0）；
- 禁止未经审批执行写操作（AC-07）。

## 关键业务规则速查

- 知识库问答必须带引用（文件名 + 分片/页码），证据不足必须明确说明，不得编造；检索候选阶段结果需保留便于调试展示。
- 记忆：`window` 滑动窗口与 `summary` 摘要+最近消息两种模式，按 `session_id` 隔离；摘要失败回退窗口；摘要不是可信事实库。
- 工具元数据包含 category / side_effect / risk_level / timeout；MCP 工具以 `<server>.<tool>` 命名空间进入统一 ToolRegistry，MCP 不可用时降级返回明确错误而非崩溃。
- 文档入库：SHA-256 幂等（默认跳过重复，force 重建），先 `processing` 后原子切 `ready`；文件类型、大小、MIME、魔数校验，随机内部文件名。
- 错误码稳定枚举（如 `TOOL_TIMEOUT`、`APPROVAL_REQUIRED`、`MCP_UNAVAILABLE`），API 返回可理解信息和 trace_id，详细堆栈只写服务端日志；每次请求生成 trace_id。

## 已冻结决策（2026-08-08，Design Frozen）

技术设计 §25 的 12 项已全部决议；G 系列缺口决议见下文。

- **模型（Q1，ADR-013）**：Provider-neutral 抽象；ChatModel/Embedding/Reranker 不绑定厂商；默认 OpenAI-compatible（Qwen/DeepSeek/豆包皆可）；Embedding 默认 Qwen3-Embedding 系列或等价；具体模型名是 runtime config。
- **检索（Q2/Q3，ADR-014）**：正式 profile 用 Milvus 原生 BM25（dense 与 sparse 均由 Milvus 承载）；应用侧 BM25 仅作 Milvus Lite/测试 profile fallback；无 ES。管线：Dense topK + BM25 topK → RRF 融合排序 → cross-encoder 语义重排（默认 Qwen3-Reranker-0.6B，可配置、可关闭）→ context builder。
- **持久化（Q4/Q5，ADR-015）**：SQLAlchemy 2.x async + Alembic 入 P0（SQLite，P1 可切 PostgreSQL）；业务状态经 Repository 持久化，checkpoint 不是业务库；checkpoint：InMemorySaver（单测）/ AsyncSqliteSaver（P0）/ AsyncPostgresSaver（生产）。
- **前端（Q6，可逆选择，无 ADR）**：React+TS+Vite + Tailwind CSS + shadcn/ui + TanStack Query；SSE 用局部 reducer，不引入 Redux/Zustand。
- **其余（PRD 默认/设计倾向）**：MCP P0 用 stdio、HTTP 留 P1；LangSmith 默认关闭；webhook/scheduler 按 PRD 优先级（P1）；事故场景 6 个（3 公开 + 3 隐藏）；EvalRun 存储 JSONL + Markdown + SQLite。
- **依赖具体版本**：由 Milestone 0 spike 验证后锁定，不在此决议。

### G 系列缺口决议

- **G1 知识库**：P0 单一默认知识库 `kb_default`（接口校验只能等于默认值），多知识库管理推 P1。
- **G2 单次工具调用基线**：不做独立路由；基线 = 评测配置 `max_tool_calls=1` 与循环上限在同一数据集对照（ADR-017）。
- **G3 human_input 分支**：P0 不启用该分支（枚举值保留），但保留 LangGraph interrupt/resume 基础能力，未来加入 Human-in-the-loop 无需重构。
- **G4 SSE payload**：聊天七类 + 运维九类事件的 data JSON 字段已冻结——聊天：metadata{session_id, trace_id, model, started_at} / token{text} / tool_start{tool_name, call_id, arguments_summary} / tool_result{tool_name, call_id, status, summary, duration_ms} / citation{citation_id, source_name, page_number, title_path} / done{resource_url, usage?, duration_ms} / error{code, message, trace_id}；运维：task_status{task_id, status} / plan_created{task_id, objective, step_count} / step_started{task_id, step_id, tool_name} / step_completed{task_id, step_id, status, evidence_summary} / replan{task_id, reason_code} / approval_required{task_id, step_id, action_summary, risk_level} / report{task_id, report_summary} / done{task_id, resource_url} / error{code, message, trace_id}。error 事件后关闭连接，data 均为 JSON。
- **G5 文档版本模型**：`document_id` 稳定、版本承载内容；新版本入库生成新版本，旧版本保留且状态为 `superseded`；分片/向量绑定 `version_id`，引用必须绑定当前 `ready` 版本；删除与版本 diff UI 留 P1（ADR-016）。
- **G7 运维异步执行**：asyncio background task + event table，不引入 Celery/Kafka/Temporal；保留 TaskExecutor 抽象。
- **G8 杂项**：错误响应统一 `{error: {code, message, trace_id}}`；分片 token 计数优先 embedding 模型 tokenizer，不可得时字符近似并在配置中声明。
