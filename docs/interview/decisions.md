# 主要架构取舍（面试讲法：为什么这样选）

## 1. 为什么不用 Elasticsearch？

**背景**：RAG 检索需要 BM25 关键词召回 + 向量召回双路。
**决策**：P0 不引入 ES（ADR-014）。正式 profile 的 Dense 与 BM25 均由 **Milvus 承载**（原生 BM25 function 在服务端生成 sparse 向量）；应用侧 BM25 仅作为 Milvus Lite/测试 profile 的 fallback。
**理由**：
- ES 与 Milvus 职责重叠（两者都能存向量），双存储增加运维与一致性成本；
- Milvus 原生混合检索（hybrid_search + RRFRanker）一条调用完成双路融合，无需跨系统拼接；
- 面试项目规模下，一个向量库满足全部检索需求。
**实测证据**：Milvus Lite 原生 BM25 对中文语料分词失效（整句单 token）→ 评测驱动采用**入库/查询两端 jieba 预分词**方案，BM25 变体 MRR 0.09 → 0.94（M1 报告 §4）。

## 2. 为什么不用 Agent 嵌套？

**背景**："Multi-Agent"是答辩常见亮点词，容易做成"Planner 调 Agent，Agent 再调 Agent"的嵌套结构。
**决策**：Planner/Executor/Evaluator/Replanner/Reporter 是**同一个 StateGraph 上的五个角色节点**，共享一份 OpsState（ADR-003）。
**理由**：
- 嵌套 Agent = 每层独立编译图互相调用：checkpoint 线程混乱（恢复哪一层？）、状态难以审计、延迟叠加、调试困难；
- 角色节点共享状态：工具调用、证据、计划、步骤在同一可观测状态机内流转，一次 checkpoint 覆盖全流程；
- 角色差异只在 Prompt 与输出 Schema（默认同一模型），换模型成本 = 改配置。
**实测证据**：审批 interrupt/resume 全链路在单一图上验证（M3）；运维事件时间线完整呈现角色流转（M4 E2E）。

## 3. 为什么 checkpoint 与业务库分离？

**背景**：LangGraph checkpoint 天然存状态，容易"顺手"当业务库用。
**决策**：业务状态（任务/步骤/审批/证据/事件）经 Repository 持久化到业务数据库（SQLite，P1 切 PostgreSQL）为**权威来源**；checkpoint（AsyncSqliteSaver，独立文件/DSN）只承载图执行的中断/恢复（ADR-015）。
**理由**：
- checkpoint 是图执行内部实现（msgpack 序列化），查询、审计、跨服务读取都不该依赖它；
- 业务库可回答"任务现在什么状态？审批记录？证据有哪些？"——checkpoint 回答不了；
- 审批恢复依赖 checkpoint（thread_id=task_id），但**审批状态、幂等键、审计**都在业务库——双源职责清晰。
**实测证据**：审批流中任务状态以业务库为准（图状态 status 字段承载路由标签，G6）；重启后可查 waiting_approval 任务并恢复（M3）。

## 4. 为什么不用复杂任务队列（Celery/Kafka/Temporal）？

**背景**：运维任务异步执行，容易引入消息队列/任务编排系统。
**决策**：asyncio background task + 事件表（ops_events）即可，保留 TaskExecutor 抽象（G7）。
**理由**：
- 演示规模单机单进程，asyncio 任务足够；事件表承载 SSE 回放与断点续传（Last-Event-ID），可观测性不输队列；
- 不引入基础设施 = 一键启动（AC-01）、无外部依赖、测试简单；
- TaskExecutor 抽象保留，未来切换 Celery/Temporal 时调用方不变。
**实测证据**：任务创建即返回 task_id，后台执行 + 事件双写（表 + SSE），审批恢复跨请求/重启可用（M3/M4）。

## 5. 附：其他关键取舍速览

| 取舍 | 决策 | 一句话理由 |
|---|---|---|
| 模块化单体 vs 微服务 | 单体（ADR-001） | 面试项目规模，部署调试成本最低，接口留拆分空间 |
| 确定性优先 | LLM 只做语义决策（ADR-008） | 安全边界、幂等、权限不能被模型"灵感"决定 |
| 评测先于优化 | 一切结论有数据（ADR-009） | 中文 BM25 预分词就是评测驱动的例子 |
| 证据优先 | 报告基于 Evidence（ADR-010） | Runbook 是指导，不是根因；事实/假设/判断分栏 |
| 策略引擎独立于 LLM | 默认拒绝（ADR-012） | 文档/工具输出里的"忽略指令"无法提升权限（AC-12 红队） |
| SSE 传输选择 | 聊天 POST+Fetch，运维 GET+EventSource | EventSource 只支持 GET，聊天流必须 Fetch 流式（M0-V6 实测） |
