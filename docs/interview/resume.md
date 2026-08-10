# 简历项目描述（三版本）

## 版本 A：AI 应用工程师（详细版）

**OnCall Agent — 企业知识问答与智能运维 Agent 系统**（独立完成，全栈）

- **架构**：模块化单体（FastAPI + LangGraph/LangChain 1.x）；三种产品入口对应三种内部形态——确定性 RAG 工作流 / 工具调用循环 / Plan-Execute-Replan 状态机（Planner/Executor/Evaluator/Replanner/Reporter 五角色节点共享状态，无 Agent 嵌套）。
- **RAG**：Milvus 原生 BM25 + Dense 双路检索 → RRF 融合 → 可选 cross-encoder 重排；针对中文语料采用 jieba 预分词方案（评测驱动：BM25 变体 MRR 0.09→0.94）；文档版本化（document_id 稳定、版本承载内容、引用绑定 ready 版本）。
- **Agent 与安全**：显式 StateGraph + 循环上限 + 安全收尾；写操作经**真实 LangGraph checkpoint 审批**（interrupt/resume，幂等键防重复副作用）；PolicyEngine 独立于 LLM 默认拒绝，红队用例未审批写操作 = 0；MCP（SDK 2.0）工具经 ToolRegistry 统一治理、失败降级不崩溃。
- **评测体系**：33 条 RAG 黄金集四变体消融（Dense/BM25/Fusion/Rerank）、工具选择与 Prompt V1/V2 对照、Window vs Summary 记忆对照、ReAct vs Plan-Execute-Replan 运维双变体对照（6 场景含隐藏集）；EvalRun 记录 commit/数据集/模型配置快照（NFR-07）。
- **工程**：SQLAlchemy 2.x + Alembic 迁移；SSE 事件协议（聊天 POST+Fetch 流式 / 运维 GET+Last-Event-ID 续传）；React+TS+Vite+TanStack Query 三页面；Playwright E2E 6 条主路径；CI（ruff/mypy/pytest 全 Fake 模型可跑）。

## 版本 B：后端为主（精炼版）

独立实现企业知识问答 + 智能运维 Agent 后端（FastAPI + LangGraph），覆盖 RAG 混合检索（Milvus 原生 BM25 + RRF + 重排，中文预分词）、对话工具循环（ToolRegistry 治理 + 两种记忆）、运维 Plan-Execute-Replan 状态机（五角色节点、证据驱动报告、checkpoint 审批恢复）、PolicyEngine 安全边界（默认拒绝、红队零违规）、完整评测体系（四组对照 + 配置快照），前端 React 三页面 + Playwright E2E + CI。

## 版本 C：一句话版

企业运维问答 Agent 全栈项目：RAG（Milvus 混合检索+中文预分词）+ 对话工具循环 + 运维 Plan-Execute-Replan（checkpoint 审批）+ 评测驱动开发（四组对照均有数据）。

## 量化数据（面试可引用，来源 reports/evals/）

- RAG 33 条：Fusion 变体 Recall@K 1.0、BM25 MRR 0.94、引用召回 1.0
- 对话工具选择准确率 91.7%、格式率 100%
- 记忆：事实保持 100%、Summary 压缩 44.8%
- 运维：6 场景双变体全完成、未审批写操作 0、证据驱动 Replan
- 测试：后端 76 项 + 前端 reducer 5 项 + E2E 6 条，ruff/mypy 全绿
