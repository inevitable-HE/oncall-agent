# OnCall Agent

面向企业知识问答与运维故障处理的演示系统：一个后端提供知识库问答、对话、运维故障处理三种入口。核心原则：证据优先于自然语言结论、评测先于优化、安全边界由确定性代码控制。

## 三种入口

**知识库 Agent**:
产品称谓，指"向库内知识提问并带引用回答"的能力；内部实现是确定性 RAG 工作流，不是自主循环 Agent。
_Avoid_: 知识问答 Agent（暗示自主性）

**对话 Agent**:
多轮对话能力，可在受限工具集中决定调用工具或直接回答。
_Avoid_: Chatbot

**运维 Agent**:
处理告警的 Plan-Execute-Replan 工作流；Planner / Executor / Evaluator / Replanner 是共享同一图状态的四个角色节点，默认共用同一模型、不同 Prompt 与输出 Schema。
_Avoid_: AIOps 平台（非生产级运维系统）

## 知识领域

**知识库 (Knowledge Base)**:
文档与分片的容器，以 `knowledge_base_id` 过滤检索；P0 只有单一默认实例 `kb_default`，多知识库管理属 P1。
_Avoid_: 知识库 Agent（产品称谓）

**文档 (Document)**:
用户上传的知识文件（PDF / DOCX / TXT / MD）所代表的业务实体，以 `document_id` 标识；多次入库不改变 `document_id`，内容由文档版本承载。

**文档版本 (Document Version)**:
文档的某一版内容，以 `version_id` 标识。新版本入库生成新版本，旧版本保留但状态变为 `superseded`；分片与向量绑定版本，引用必须绑定当前 `ready` 版本。删除与版本 diff UI 属 P1。
_Avoid_: 新文档（每次上传即新 document_id 的旧模型）

**分片 (Chunk)**:
文档切分后的最小检索单元，绑定 `version_id`，携带来源、页码/标题路径、内容哈希与入库时间。

**引用 (Citation)**:
答案中指向证据的来源标注，含 `citation_id`、文件名、页码或标题路径；必须绑定当前 `ready` 版本的文档。
_Avoid_: 参考链接、出处

## 检索领域

**检索管线 (retrieval pipeline)**:
Dense topK + BM25 topK → 融合排序 → 语义重排 → 上下文组装（token 预算内、附稳定 citation id）；各阶段候选保留供调试展示。

**融合排序 (fusion ranker)**:
将 Dense 与 BM25 两条候选列表确定性合并排序的阶段（RRF），只组合排名，不做语义打分。
_Avoid_: 重排（与语义重排混淆）

**语义重排 (semantic reranker)**:
cross-encoder 对融合后候选做语义打分、压缩到最终上下文的阶段；可配置、可关闭（关闭后仅融合排序，用于消融对照）。
_Avoid_: 排序（与融合排序混淆）

## 对话领域

**会话 (ChatSession)**:
按 `session_id` 隔离的对话上下文，含记忆模式与摘要状态；不同会话数据不串线。

**记忆模式 (memory_mode)**:
会话记忆的两种实现：`window`（滑动窗口保留最近消息）与 `summary`（摘要 + 最近消息）。摘要失败回退窗口。均不等于跨会话长期记忆（P1）。
_Avoid_: 长期记忆、用户画像

## 运维领域

**告警 (Alert)**:
触发运维任务的输入，含 service、alert_type、severity、description。
_Avoid_: 工单、事件

**运维任务 (OpsTask)**:
一次告警处置流程。状态机：created → planning → running ⇄ replanning → completed / failed / cancelled；写操作执行前进入 waiting_approval。
_Avoid_: 工单、case

**计划 (OpsPlan)**:
Planner 的结构化输出：目标 + 有序步骤（工具名、参数、预期观察、风险级别、是否需审批）。无效计划自动重试有限次数，仍失败则任务 failed。

**重规划 (Replan)**:
Evaluator 判定后由 Replanner 修改尚未执行的步骤；已执行历史不可被改写。

**Runbook**:
告警处置指导手册，检索后作为 Planner / Executor 的资料；只代表处置指导，不自动等于根因。
_Avoid_: 操作手册（与一般知识文档混淆）

**根因 (root cause)**:
由日志、指标、依赖状态等观测证据支持的结论。报告明确区分"已确认事实 / 待验证假设 / 根因判断"三部分，每部分引用 `evidence_id`。

**审批 (Approval)**:
写操作执行前的人工授权记录，含审批人、时间、操作摘要与 trace_id；未审批不得执行。
_Avoid_: 确认（语义过泛）

**dry-run**:
写操作在"仅展示拟执行动作"下的运行模式；真实执行必须显式关闭 dry-run 并通过审批。

## 状态与持久化

**业务状态 (business state)**:
会话、运维任务、文档、审批、证据等实体的权威数据，必须经 Repository 持久化到业务数据库；API 查询与恢复以业务数据库为准。
_Avoid_: checkpoint

**检查点 (checkpoint)**:
图执行的中断/恢复记录，仅用于审批暂停后恢复执行；不是业务数据库，不承担业务查询。
_Avoid_: 状态（与业务状态混淆）

## 工具与安全

**工具 (Tool)**:
注册在 ToolRegistry 中的可调用能力，元数据含 category / side_effect / risk_level / timeout；MCP 工具以 `<server>.<tool>` 命名空间接入。对话 Agent 默认不暴露高风险写工具。
_Avoid_: 函数、action

**策略引擎 (PolicyEngine)**:
独立于 LLM 的确定性授权组件，默认拒绝；模型输出、Prompt、文档内容均不能提升权限。
_Avoid_: 权限检查（暗示只是普通校验）

## 证据与评测

**证据 (Evidence)**:
日志、指标、告警、Runbook、工具结果统一转换的结构化事实载体（kind: document / log / metric / alert / dependency / tool）。Agent 状态保存结构化证据，报告结论只能基于证据生成。
_Avoid_: 数据（过宽）、观测结果

**故障场景 (IncidentScenario)**:
版本化可复现的告警输入 + 时间线 + ground-truth 根因，供演示与回归评测；隐藏场景的 ground truth 只向评测 Runner 暴露。
_Avoid_: 事故、案例

**评测运行 (EvalRun)**:
一次评测执行记录：commit、数据集版本、Prompt 版本、模型与检索配置快照、结果。所有"提升/更省 token"结论必须由 EvalRun 支持。
_Avoid_: 实验报告（那是产物，EvalRun 是记录本身）
