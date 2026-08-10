# 面试 Q&A（20+ 题，每题给"要点 + 证据链接"）

## 架构与取舍

1. **为什么用 LangGraph 而不是自己写循环？** 显式状态机：节点/条件边/循环上限可观测、checkpoint 恢复内置；运维审批中断/恢复直接复用官方 interrupt 机制（`docs/architecture.md`、M3 报告）。
2. **三种 Agent 为什么是三种形态？** "万物皆 Agent"是反模式：知识问答是确定性 RAG 工作流（LLM 只生成），对话是工具循环，运维是状态机（PRD §2）。
3. **为什么不用 ES？** 见 `decisions.md` #1——Milvus 原生 BM25 + RRF 一条调用完成双路。
4. **为什么不用 Agent 嵌套？** 见 `decisions.md` #2——单一图 + 角色节点，checkpoint/审计/延迟全部可控。
5. **checkpoint 和业务库为什么分离？** 见 `decisions.md` #3——职责不同：恢复 vs 查询/审计；业务库权威（G6）。
6. **为什么不用 Celery/Kafka？** 见 `decisions.md` #4——asyncio + 事件表足够，TaskExecutor 抽象保留扩展。
7. **模块化单体为什么够用？** 面试项目规模；接口层（Repository/协议）已为拆分留位（ADR-001）。

## RAG 与检索

8. **中文 BM25 怎么做？** Milvus Lite 原生 analyzer 对中文整句只产单 token（实测）→ jieba 预分词 + standard analyzer，入库/查询两端一致；MRR 0.09→0.94（M1 报告）。
9. **四组消融证明什么？** A Dense-only / B BM25-only / C Fusion / D Fusion+Rerank 在同一数据集对照——"混合检索更好"必须有数据（ADR-009，`reports/evals/`）。
10. **引用如何保证不过期？** 文档版本化：chunk 绑定 version_id，查询过滤 ready 版本，回答后校验引用（ADR-016）。
11. **Reranker 为什么可关？** 消融变体 C 需要；无 key/降级时纯融合不崩溃。
12. **检索阶段候选怎么调试？** debug=true 返回 dense/bm25/fusion/rerank 各阶段候选（FR-RAG-04，前端检索调试面板）。

## Agent 与安全

13. **审批如何真实实现？** 写工具 → PolicyEngine requires_approval → pending action 入业务库 → `interrupt()` 挂起（checkpoint 落盘）→ approve API 幂等校验 → `Command(resume)` 恢复 → 幂等键防重复副作用（M3 报告，E2E E-05）。
14. **模型能不能绕过审批？** 不能：模型只产工具候选，PolicyEngine 独立判定（默认拒绝，ADR-012）；红队用例未审批写操作 = 0（AC-12）。
15. **循环上限怎么防死循环？** 对话 8 次、运维 12 步/3 replan，条件边硬上限 + 安全收尾（finalize 基于已有观察回答）。
16. **MCP 降级怎么做？** `<server>.<tool>` 命名空间注册；Server 不可用 → 不注册 + health degraded + 调用返回 MCP_UNAVAILABLE，进程不崩溃（FR-MCP-01）。
17. **摘要会不会编造事实？** 摘要只作上下文压缩（ADR-004），影响权限/副作用的事实从业务库重读；Stub 摘要明示。

## 工程与评测

18. **评测如何证明"更好"？** 固定数据集 + 同配置 + EvalRun 快照（commit/数据/Prompt/模型配置，NFR-07）；无数据只能标"待验证假设"。
19. **CI 为什么不用真实模型？** Fake/Stub 模型全链路可测（NFR-01），真实模型为可选集成验证（R-1~R-5 脚本）。
20. **SSE 为什么聊天用 Fetch、运维用 EventSource？** EventSource 只支持 GET；聊天是 POST 流（M0-V6 实测），运维 GET 事件流支持 Last-Event-ID 断点续传。
21. **日志脱敏怎么做？** 统一 redact helper（sk-/api_key 模式）接入访问日志与错误 handler（NFR-05）。
22. **前端状态为什么不用 Redux？** 服务端数据走 TanStack Query，SSE 流用局部 reducer（按 event id 稳定合并）——规模不需要全局状态库。
23. **Playwright 测什么？** 六条主路径：上传/SSE 流式/证据不足/运维轨迹/审批闭环/导航（`apps/web/e2e/`）。

## 开放题

24. **如果接入真实 Prometheus 会改什么？** 替换 Simulator 适配器（ADR-005 端口-适配器），工具契约不变。
25. **如果多租户？** 知识库维度已建模（kb_default 单例）；权限进 PolicyEngine 规则。
26. **最值得讲的三个点？** ① 评测驱动的中文 BM25 预分词；② 真实 checkpoint 审批 + 幂等；③ 安全边界由确定性代码控制（红队零违规）。
