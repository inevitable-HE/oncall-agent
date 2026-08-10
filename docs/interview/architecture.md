# 架构讲解版（面试讲述用）

## 一句话

FastAPI 单体后端承载三种内部形态：确定性 RAG 工作流（知识库）、工具调用循环（对话）、Plan-Execute-Replan 状态机（运维），全部经统一 ToolRegistry / PolicyEngine / Evidence / Repository 治理。

## 数据流（讲述顺序）

1. **知识入库**：上传 → 校验（魔数/MIME/大小）→ SHA-256 幂等 → Loader → Splitter（structure 标题优先）→ jieba 预分词 → Milvus（Dense + 原生 BM25 sparse）→ 业务库版本记录（ready）
2. **知识问答**：查询 → 取 ready 版本过滤 → Milvus hybrid_search（Dense+BM25 → RRF）→ 可选重排 → Context Builder（token 预算 + citation id）→ LLM 结构化输出 → 引用校验
3. **对话**：图 load_memory → 模型决策（bind_tools）→ ToolRegistry 校验/执行（ToolResult 四态）→ 观察反馈 → 循环上限 finalize → 记忆落库/摘要触发
4. **运维**：告警 → 图 load_runbook → Planner（结构化计划）→ 确定性校验 → Executor（validate → PolicyEngine → [审批 interrupt/resume] → 幂等 → 执行 → Evidence）→ Evaluator（确定性短路 + 语义判断）→ Replanner（≤3）→ Reporter（七字段结构化报告）

## 安全链路（必讲）

模型只能提出工具候选 → ToolRegistry 白名单 + Pydantic 校验 → **PolicyEngine（独立于 LLM，默认拒绝）** → 写操作 interrupt + 审批（approvals 审计）→ 幂等键 → 执行。红队用例未审批写操作 = 0。

## 可观测与评测

- trace_id 全链路；运维事件双写（表 + SSE，Last-Event-ID 续传）
- EvalRun 快照（commit/数据/Prompt/模型配置）；四组对照实验

详见 `docs/architecture.md`（mermaid 图）与各里程碑报告。
