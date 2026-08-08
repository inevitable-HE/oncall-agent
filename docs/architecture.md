# OnCall Agent — Architecture Summary（架构总览）

> 本文件是**导航性总览**，不改变任何基线。权威来源依次为：
> `oncall_agent_prd_v1.1.md`（需求基线）、`oncall_agent_technical_design_v1.1.md`（技术基线，含 ADR-001~012）、`docs/adr/`（ADR-013~017）、`CONTEXT.md`（领域词汇表）。冲突时以权威来源为准。

---

## 1. System Context Diagram（系统上下文）

```mermaid
flowchart LR
    U[Web 用户] --> FE[React 前端]
    A[告警 / Webhook] --> API[FastAPI API]
    FE --> API

    API --> CHAT[对话 Agent]
    API --> RAG[知识库服务]
    API --> OPS[运维 Agent Graph]

    CHAT --> TOOLS[Tool Registry]
    CHAT --> MEM[Memory / Checkpoint]
    CHAT --> RAG

    OPS --> TOOLS
    OPS --> MEM
    OPS --> RAG
    OPS --> POL[Policy Engine]

    RAG --> MILVUS[(Milvus<br/>Dense + 原生 BM25)]
    API --> DB[(SQLite 业务库<br/>P1 可切 PostgreSQL)]
    TOOLS --> MCP[MCP Server (stdio)]
    TOOLS --> SIM[Incident Simulator]
    TOOLS --> EVID[Evidence Store]
    API --> OBS[日志 / Trace / Metrics]
    EVAL[Evaluation Runner] --> RAG
    EVAL --> CHAT
    EVAL --> OPS
```

要点：

- 三种产品入口 = 三种内部形态：知识库 Agent（确定性 RAG 工作流）、对话 Agent（工具调用循环）、运维 Agent（LangGraph 状态机）。
- Milvus 同时承载 Dense 向量与原生 BM25（ADR-014）；应用侧 BM25 仅作 Milvus Lite / 测试 profile 的 fallback。
- 业务状态走 SQLite 业务库（Repository 权威），checkpoint 独立存储，两者物理与职责隔离（ADR-015）。
- MCP 为本地 stdio Server（P0）；webhook/scheduler 属 P1；LangSmith 默认关闭。

---

## 2. Component Diagram（组件视图）

```mermaid
flowchart TB
    subgraph L1["API 层"]
        R["FastAPI Routers<br/>chat / documents / ops / health / approve"]
        SSE["SSE 管理<br/>聊天: POST + Fetch 流式<br/>运维: GET + EventSource + Last-Event-ID"]
        COMPAT["兼容层（薄适配）<br/>/chat /chat_stream /upload_file /ai_ops"]
        MID["中间件<br/>trace_id / 错误 envelope / JSON 日志"]
    end

    subgraph L2["Application 层"]
        CS["ChatService"]
        DIS["DocumentIngestionService"]
        RS["RetrievalService"]
        OS["OpsTaskService"]
        AS["ApprovalService"]
        TE["TaskExecutor<br/>asyncio background task"]
    end

    subgraph L3["Agent / Workflow 层"]
        CG["conversation_graph<br/>工具调用循环（≤8 次）"]
        OG["ops_graph<br/>Planner / Executor / Evaluator /<br/>Replanner / Reporter"]
        PM["Prompts + 结构化输出 Schema"]
    end

    subgraph L4["Domain 层"]
        DM["领域模型<br/>文档/版本/会话/任务/计划/步骤/审批/证据"]
        TR["ToolRegistry<br/>category / side_effect / risk_level / timeout"]
        PE["PolicyEngine<br/>默认拒绝，独立于 LLM"]
    end

    subgraph L5["Infrastructure 层"]
        MF["ModelFactory<br/>ChatModel / Embedding / Reranker 协议"]
        VR["Milvus Repository<br/>Dense + 原生 BM25"]
        DB["SQLAlchemy 2.x async Repository<br/>SQLite + Alembic（P1 可切 PG）"]
        CK["LangGraph Checkpoint<br/>InMemory / AsyncSqlite / AsyncPostgres"]
        MCP["MCP Client（stdio）"]
        SIM["Incident Simulator"]
        OBS["日志 / 指标 / Trace"]
    end

    R --> SSE
    R --> COMPAT
    COMPAT --> R
    R --> MID
    MID --> L2
    L2 --> CS & DIS & RS & OS & AS
    OS --> TE
    CS --> CG
    OS --> OG
    CG & OG --> TR
    OG --> PE
    TR --> DM
    PE --> DM
    CG & OG --> PM
    TR --> MCP & SIM
    CG & OG --> L5
```

依赖规则（ADR-008 确定性优先）：

- **向上依赖抽象、向下实现注入**：Agent 层只依赖 ToolRegistry / PolicyEngine / Repository / ModelFactory 的协议，具体厂商与存储由 Infrastructure 实现，经依赖注入组装。
- **LLM 只负责语义不确定决策**：查询改写、答案生成、工具选择、计划、评估、重规划；加载、切分、索引、融合、权限、参数校验、幂等、执行策略全部确定性代码。
- **安全边界**：模型只能提出工具调用候选，PolicyEngine 做最终授权（ADR-012）；写操作经审批节点 interrupt（ADR-007）。

---

## 3. Runtime Flow（运行时流程）

### 3.1 RAG 知识问答

```mermaid
sequenceDiagram
    participant U as 用户
    participant API as API
    participant RS as RetrievalService
    participant LLM as ChatModel
    participant MV as Milvus
    participant RR as Semantic Reranker

    U->>API: POST /api/v1/chat（知识类问题）
    API->>RS: query(query, kb_default)
    RS->>LLM: 查询改写（可选）
    RS->>MV: Dense topK + 原生 BM25 topK
    MV-->>RS: 两条候选列表
    RS->>RS: RRF 融合排序（确定性）
    opt 启用语义重排（默认 Qwen3-Reranker-0.6B）
        RS->>RR: 融合候选 top 20~40 → top 4~8
    end
    RS->>RS: Context Builder（token 预算 + 稳定 citation id）
    RS->>LLM: 上下文 + 生成 Prompt（文档内容视为不可信资料）
    LLM-->>RS: RagAnswer（answer / citations / insufficient_evidence）
    RS-->>API: 答案 + 引用 + 证据
    API-->>U: JSON 或 SSE（citation 事件）
```

- 各阶段候选保留，`debug=true` 可返回分数与阶段信息。
- 引用必须绑定当前 `ready` 版本（ADR-016）；证据不足明确说明，不编造。

### 3.2 对话 Agent（工具调用循环）

```mermaid
sequenceDiagram
    participant U as 用户
    participant API as API
    participant CG as conversation_graph
    participant MM as Memory
    participant LLM as ChatModel
    participant TR as ToolRegistry

    U->>API: POST /api/v1/chat（session_id, memory_mode）
    API->>CG: 启动图（thread_id=session_id）
    CG->>MM: 加载记忆（window / summary 摘要+最近消息）
    loop 工具循环（≤ AGENT_MAX_TOOL_CALLS=8）
        CG->>LLM: 消息 + 记忆 + 工具清单
        LLM-->>CG: 工具调用 或 最终回答
        alt 工具调用（知识库/计算器/服务状态/MCP）
            CG->>TR: 执行工具（白名单 + Pydantic 校验）
            TR-->>CG: 结构化 Observation（失败也作为观察）
            CG-->>API: SSE: tool_start / tool_result
        else 最终回答
            CG->>MM: 更新记忆（摘要触发或窗口裁剪）
        end
    end
    CG-->>API: 答案 + citations + tool_calls 摘要
    API-->>U: 普通 JSON / SSE 流
```

- 单次工具调用基线 = 评测配置 `max_tool_calls=1`，无独立路由（ADR-017）。
- 对话 Agent 不暴露高风险写工具。

### 3.3 运维 Agent（Plan-Execute-Replan）

```mermaid
sequenceDiagram
    participant U as 用户
    participant API as API
    participant OS as OpsTaskService
    participant TE as TaskExecutor
    participant OG as ops_graph
    participant PE as PolicyEngine
    participant TR as ToolRegistry

    U->>API: POST /api/v1/ops/tasks（alert, dry_run=true）
    API-->>U: task_id + created
    API->>OS: 创建任务（SQLite 业务库）
    OS->>TE: asyncio 后台任务启动图
    TE->>OG: 运行图（thread_id=task_id）
    OG->>OG: Load Runbook → Planner → 计划校验
    loop 执行（≤ OPS_MAX_STEPS=12，Replan ≤3）
        OG->>PE: 工具调用候选 → 授权决策
        alt 只读 / 允许执行
            OG->>TR: 执行步骤（超时 30s / 幂等键）
            TR-->>OG: 结构化结果 + Evidence
        else 写操作（requires_approval）
            OG->>OG: interrupt + checkpoint → waiting_approval
            OG-->>API: SSE: approval_required
            API-->>U: 审批界面（审批人/时间/操作摘要）
            U->>API: POST .../approve
            API->>OG: 按 thread_id 恢复图（幂等校验后执行）
        end
        OG->>OG: Evaluator → continue / replan / complete / fail
        OG->>OG: Replanner（仅修改未执行步骤）
    end
    OG->>OG: Reporter（证据 → 已确认事实/待验证假设/根因判断）
    OG-->>API: SSE: report / done
    API-->>U: 最终报告（每条结论引用 evidence_id）
```

- 事件双写（广播 + 事件表），GET 事件流从事件表重放，支持 Last-Event-ID 断点续传。
- 模拟工具按 service / time_range / alert_type 读取 fixture，禁止固定返回。

---

## 4. Data Model（数据模型）

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOCUMENT_VERSIONS : "has"
    DOCUMENT_VERSIONS ||--o{ CHUNKS : "indexed as"
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : "contains"
    OPS_TASKS ||--o{ OPS_STEPS : "executes"
    OPS_TASKS ||--o{ APPROVALS : "requires"
    OPS_TASKS ||--o{ OPS_EVENTS : "emits"
    INCIDENT_SCENARIOS ||--o{ OPS_TASKS : "derives"
    OPS_TASKS ||--o{ EVIDENCE : "collects"

    DOCUMENTS {
        string document_id PK
        string knowledge_base_id
        string current_version_id
        datetime created_at
    }
    DOCUMENT_VERSIONS {
        string version_id PK
        string document_id FK
        string content_hash UK
        string status "processing | ready | superseded"
        datetime created_at
    }
    CHUNKS {
        string chunk_id PK
        string version_id FK
        string document_id FK
        string knowledge_base_id
        string content
        string content_hash
        string source_name
        int page_number
        string title_path
        int chunk_index
        vector embedding
    }
    CHAT_SESSIONS {
        string session_id PK
        string memory_mode "window | summary"
        text summary
    }
    CHAT_MESSAGES {
        string message_id PK
        string session_id FK
        string role
        text content
        text tool_calls_summary
    }
    OPS_TASKS {
        string task_id PK
        string source "manual | webhook | schedule"
        string service
        string alert_type
        string severity
        string status
        boolean dry_run
        json plan
        json report
        string root_cause
        string trace_id
    }
    OPS_STEPS {
        string step_id PK
        string task_id FK
        string plan_step_id
        string tool_name
        json input
        text output_summary
        string risk_level
        string status
        int retry_count
        int duration_ms
    }
    APPROVALS {
        string approval_id PK
        string task_id FK
        string step_id FK
        string approver
        string action_summary
        string decision
        string trace_id
        datetime created_at
    }
    OPS_EVENTS {
        int event_id PK "task 内单调递增"
        string task_id FK
        string event_type
        json data
        datetime created_at
    }
    EVIDENCE {
        string evidence_id PK
        string kind "document | log | metric | alert | dependency | tool"
        string source
        datetime observed_at
        int freshness_seconds
        string content_digest
        string summary
        string sensitivity
    }
    INCIDENT_SCENARIOS {
        string scenario_id PK
        string scenario_version
        json alert
        json ground_truth
        json expected
    }
```

存储映射（ADR-015 隔离原则）：

| 数据 | 存储 |
|---|---|
| 文档 / 版本 / 会话 / 消息 / 任务 / 步骤 / 审批 / 事件 / 证据 / 场景 / EvalRun / Prompt 版本 / outbox | SQLite 业务库（Repository 权威；P1 profile 切 PostgreSQL） |
| 分片内容 + 向量（Dense + 原生 BM25） | Milvus |
| LangGraph checkpoint（thread_id = session_id / task_id） | 独立 checkpoint 存储（P0 AsyncSqliteSaver；单测 InMemorySaver；生产 AsyncPostgresSaver） |
| 评测数据集 / 实验报告 | `data/evals/*` JSONL + `reports/evals/*` Markdown（EvalRun 元数据入 SQLite） |

版本语义（ADR-016）：`document_id` 表示业务文档实体且跨版本稳定；新版本入库生成新 `version_id`，旧版本保留但状态为 `superseded`；分片与向量绑定 `version_id`；引用必须绑定当前 `ready` 版本。删除与版本 diff UI 属 P1。

---

## 5. ADR 清单

ADR-001~012 定义于 `oncall_agent_technical_design_v1.1.md` §2；ADR-013~017 位于 `docs/adr/`。

| # | 决策 | 一句话要点 |
|---|---|---|
| ADR-001 | 模块化单体 | 单 FastAPI 后端，内部按领域模块拆分，非微服务 |
| ADR-002 | 工作流与抽象分工 | LangGraph 负责显式工作流，LangChain 负责模型与工具抽象 |
| ADR-003 | 角色节点共享模型 | Planner/Executor/Evaluator/Replanner 默认同一模型、不同 Prompt/Schema |
| ADR-004 | 摘要 ≠ 长期记忆 | window / summary 均为会话级记忆，跨会话事实记忆属 P1 |
| ADR-005 | 工具端口-适配器 | 统一工具接口，P0 模拟实现读 fixture 返回不同结果 |
| ADR-006 | Milvus 双 profile | Standalone 演示 / Lite 测试，同一 Repository 接口，统一检索契约测试 |
| ADR-007 | 写操作审批 | 副作用操作经 interrupt + checkpoint，审批后恢复 |
| ADR-008 | 确定性优先 | LLM 只处理语义不确定决策，其余全确定性代码 |
| ADR-009 | 评测先于优化 | 所有"提升"结论必须有基线数据与配置快照 |
| ADR-010 | 证据优先 | 报告结论只能基于 Evidence，Runbook 不自动等于根因 |
| ADR-011 | 兼容层薄适配 | /chat 等四个公开入口只做转换，规范入口在 /api/v1 |
| ADR-012 | 策略引擎独立于 LLM | 默认拒绝，模型输出/Prompt/文档内容不能提升权限 |
| ADR-013 | Provider-neutral 模型抽象 | ChatModel/Embedding/Reranker 协议化，默认 OpenAI-compatible，模型名是 runtime config |
| ADR-014 | RAG 检索架构 | 正式 profile 用 Milvus 原生 BM25；Dense+BM25 → RRF 融合 → cross-encoder 重排（可关） |
| ADR-015 | 持久化架构 | Repository 权威业务库（SQLAlchemy+Alembic），checkpoint 独立存储，双隔离 |
| ADR-016 | 文档版本模型 | document_id 稳定、版本承载内容、superseded 保留、引用绑定 ready 版本 |
| ADR-017 | 单次工具调用基线 | 基线 = 评测配置 max_tool_calls=1，无独立路由 |

已决议且**不建 ADR**（可逆实现选择）：前端组件库（Tailwind + shadcn/ui + TanStack Query）、MCP stdio、LangSmith 关闭、webhook/scheduler 属 P1、事件异步执行用 asyncio + event table（保留 TaskExecutor 抽象）。

---

## 6. Milestone Roadmap（里程碑路线图）

每个里程碑：先输出实现计划并获批 → 编码 → 运行测试 → 展示真实证据 → 进入下一里程碑（PRD §12 / 技术设计 §23）。

| 里程碑 | 内容 | 验收 |
|---|---|---|
| **M0 Spike** | 最小骨架验证：FastAPI、模型结构化输出、一个 LangGraph 循环、Milvus（Lite + 原生 BM25 可行性）、SSE、MCP stdio、checkpoint interrupt/resume、评测骨架与配置快照、兼容层样例 | 版本兼容验证记录 + 依赖锁定；ADR-006/014 风险清零 |
| **M1 RAG vertical slice** | 上传 → 校验 → 解析 → 分片 → 索引（版本化）→ Dense+BM25 → RRF → 重排 → 带引用问答；四组消融评测 | AC-02、AC-11（RAG 部分） |
| **M2 对话 vertical slice** | 单次工具基线 + 工具循环图、window/summary 记忆、普通与 SSE 流式、Prompt V1/V2 对照 | AC-03、AC-04、AC-05、AC-08、AC-11（Prompt/记忆） |
| **M3 运维 vertical slice** | Incident Simulator、Evidence、PolicyEngine、Planner/Executor/Evaluator/Replanner、审批恢复、报告；ReAct vs Plan-Execute-Replan 对照 | AC-06、AC-07、AC-11（运维）、AC-12 |
| **M4 前端 / E2E** | 智能对话 / 知识库 / 运维中心三页面 + 轨迹抽屉；Playwright 流程 | AC-01、AC-10 |
| **M5 加固** | CI、错误码、日志脱敏、完整评测报告、文档、演示脚本、面试材料 | AC-09、AC-11、AC-12、AC-13 |

## 7. Design Principles（设计原则）

1. **可运行、可演示、可测试、可评测**（PRD §2.1）：10 分钟可启动演示；任何"提升 / 更准确 / 更省 token"结论必须有固定数据集与实验结果支持。
2. **确定性优先**（ADR-008）：加载、切分、索引、融合、权限、参数校验、幂等、执行策略全部确定性代码；LLM 只做语义不确定决策（查询改写、答案生成、工具选择、计划、评估、重规划）。
3. **证据优先**（ADR-010）：报告结论只能基于 Evidence；明确区分已确认事实 / 待验证假设 / 根因判断；Runbook 只是处置指导，不自动等于根因。
4. **评测先于优化**（ADR-009）：所有对照实验（Dense/Hybrid/Rerank、Prompt V1/V2、Window/Summary、单次/循环、ReAct/Plan-Execute-Replan）必须有基线数据与 EvalRun 配置快照。
5. **安全边界由确定性代码控制**（ADR-007/012）：默认拒绝、写操作审批、工具白名单、Pydantic 参数校验、幂等键、无 shell 工具、日志脱敏。
6. **模拟 ≠ 伪装**：模拟工具必须按输入（service / time_range / alert_type）读真实 fixture 返回不同分支；状态流转、参数校验、工具选择、图循环、审批必须真实实现。
7. **薄适配、单一实现**（ADR-011）：兼容层只做请求/响应转换，规范入口统一在 /api/v1，不维护第二套业务逻辑。
8. **接口隔离、组件可替换**（ADR-001/005/013）：模型、向量库、工具、checkpoint 均可替换，业务层只依赖协议。
9. **简洁可解释**（PRD §2.1）：不为技术名词过度抽象；模块化单体；架构取舍、失败处理、演进方向可解释。
10. **小步提交、里程碑门禁**：每个里程碑先计划 → 获批 → 编码 → 测试 → 展示证据，再进入下一阶段。

## 8. Non-goals（P0 明确不做）

1. 接管真实生产环境、Kubernetes 全量运维能力（PRD §2.2）
2. 大规模多租户、复杂权限体系（PRD §2.2）
3. 真实 Prometheus / Loki / 日志平台 / 消息平台适配器（P1；P0 用可替换模拟适配器，ADR-005）
4. webhook 告警触发与定时巡检（P1；FR-API-04 的 source 枚举保留）
5. 文档删除与版本 diff UI（P1；P0 保留 superseded 版本，ADR-016）
6. 跨会话用户长期事实记忆（P1，ADR-004）
7. 多知识库管理（P1；P0 单一默认 kb_default）
8. LangSmith / OpenTelemetry 生产级追踪（默认关闭，保留接入能力）
9. 多模态文档、自动修复策略库、Kubernetes 工具集（P2）
10. Elasticsearch（ADR-014 明确排除）
11. Celery / Kafka / Temporal 等任务基础设施（G7：asyncio + event table 即可）
12. `human_input` 分支（P0 不启用；保留 LangGraph interrupt/resume 能力，G3）
13. MCP Streamable HTTP（P1；P0 用 stdio）
14. 展示或持久化模型隐藏思维链（PRD §2.2）
15. 复刻参考项目视觉设计、水印与私有材料（AC-13）

---

当前状态：**Design Frozen（2026-08-08）**。设计冻结已确认，当前处于 Milestone 0 Spike（基础能力验证，见 `docs/milestones/m0-spike-plan.md`）。
