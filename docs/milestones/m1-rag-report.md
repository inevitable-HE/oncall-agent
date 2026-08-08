# Milestone 1 — RAG Vertical Slice 报告

> 状态：**完成（2026-08-08，Spec 001 已批准）**
> 计划：`docs/milestones/m1-rag-plan.md`；契约：`docs/specs/001-rag-vertical-slice.md`
> 执行约束：API 先 vertical slice（upload/rag-query/health）；错误体系先基类+Handler+envelope

## 1. 交付内容

| 计划步骤 | 交付 | 证据 |
|---|---|---|
| 依赖 + Alembic | pypdf/python-docx/SQLAlchemy/Alembic 锁定；初始迁移建 documents/document_versions | 迁移执行输出 |
| 骨架 | config（Pydantic Settings 分组）、shared（errors/ids/trace）、domain（文档/版本/引用模型） | 41 测试覆盖 |
| 基础设施 | DB Repository（权威业务库，ADR-015）、Milvus Repository（BM25 Function + hybrid + RRFRanker，V5 形态）、ModelFactory（Chat/Embedding 协议 + Fake） | 冒烟 + I-01~11 |
| RAG 组件 | loaders（4 类型 + 错误）、splitters（recursive/structure + G8 近似）、ingestion（幂等/版本流转/先新后旧） | U-01~06、I-03/04 |
| 检索管线 | retrievers（三模式 + ready 过滤）、rerankers（协议 + Fake）、context builder、generation（LLM + Stub）、引用校验 | U-07~10、I-05~09 |
| API | POST /api/v1/documents/upload、POST /api/v1/rag/query、GET /health(+/live/ready)、错误 envelope + X-Trace-Id | API 冒烟 + I-10/11 |
| 预置数据 | data/knowledge 5 份文档（含 v1/v2 版本对）+ data/evals/rag/v1 13 条黄金问题 | 评测运行 |
| 评测 runner | `uv run python -m oncall_agent.evaluation` 四变体 + JSONL/MD 报告 + 配置快照（NFR-07） | 见 §3 |

## 2. 验收标准结果

| # | 标准 | 结果 |
|---|---|---|
| M1-AC1 | 上传预置文档 → ready + 真实 chunk_count | ✅ I-01/02 |
| M1-AC2 | 相关问题命中正确来源，引用含文件名+页码/标题路径 | ✅ I-05（citation_id D1-Cx 格式 + source_name） |
| M1-AC3 | 无关问题 insufficient_evidence=true 不编造 | ✅ I-06（空知识库路径）；语义判定属 LLM（Stub 局限见 §4） |
| M1-AC4 | 幂等 skipped；force 重建 superseded；查询只引新版本 | ✅ I-03/04 + I-07（**ADR-016 全路径**） |
| M1-AC5 | 四变体对照报告（JSONL+MD，配置快照） | ✅ 见 §3 |
| M1-AC6 | 无 key（Fake 全链路）可跑 | ✅ 全部验证均在无 key 环境 |
| M1-AC7 | 门禁：41 测试 + ruff/mypy 全绿；无硬编码（Stub 明示） | ✅ `41 passed` / `All checks passed` / `Success: no issues found` |

## 3. 评测结果（黄金问题集 v1，13 条，Stub 生成器）

| 变体 | recall@13 | MRR | cit-P | cit-R | 拒答正确 | 延迟 |
|---|---|---|---|---|---|---|
| A Dense-only | 1.0 | 0.71 | 0.28 | 1.0 | 0.0 | 13ms |
| B BM25-only | **1.0** | **0.91** | 0.35 | 1.0 | 0.5 | 8ms |
| C Fusion(RRF) | 1.0 | 0.91 | 0.33 | 1.0 | 0.0 | 20ms |
| D Fusion+Rerank | 1.0 | 0.80 | 0.34 | 1.0 | 0.0 | 19ms |

说明：FakeEmbeddings 为随机向量，dense 数值无语义意义；BM25 数值为真实检索语义。本报告定位为 **pipeline 验证**（可测、可复现、四变体可对照），正式质量结论与 30+ 完整评测集属 M5（用户已确认调整）。报告含配置快照：commit/数据集版本/模型/检索参数（NFR-07）。

## 4. 关键发现与决策影响

1. **Milvus Lite 3.2.0 未内置 jieba**：`chinese`/`standard`/`custom-jieba` analyzer 对中文整句均只产出 1 个 token → 中文语料原生 BM25 失效（初版评测变体 B recall=0.09）。
   **修复（评测驱动，ADR-009）**：入库与查询两端 jieba 预分词 + standard analyzer（中英文一致、正式/测试两 profile 一致）。变体 B recall 0.09 → 1.0、MRR 0.09 → 0.91。
   → **ADR-014 实现注记**：中文语料需预分词（不改变 ADR 正文）。
2. **Lite 细节**（M0 基础上补充）：BM25 输入字段需 VARCHAR+enable_analyzer；full-text 检索 data 需 list；INT64 不接受 None（约定 0=无页码）；本地 URI 需父目录存在且以 .db 结尾；`MILVUS_URI` 环境变量与 pymilvus Config 冲突（配置经 Settings 构造传入）。
3. **Startup 降级**（NFR-04）：Milvus 不可用时应用启动不崩溃，/health 标记 degraded（I-11 覆盖）。
4. **Stub 生成器局限**（明示）：无法判断语义充分性 → 无答案问题的 insufficient 判定需真实 LLM（M5 评测项）；检索永远返回 top-k，不依赖"检索为空"做拒答。

## 5. 残留事项（无 blocker）

- 列表/详情端点（GET /api/v1/documents、/{id}、/versions）按执行约束后置，契约已冻结，M2 补齐。
- 真实模型/Embedding/Reranker 未调用（无 key）——提供后补验；RemoteReranker 适配器骨架已就位。
- Milvus Standalone 未验证（本机无 Docker）——Lite 已验证原生 BM25 路径，Standalone 差异由预分词方案规避。
- Windows 环境：pytest basetemp 已落项目内（系统 Temp 被残留句柄锁死）。

## 6. 门禁结论

| 门禁 | 结果 |
|---|---|
| 41 项测试（unit 10 + integration 11 + 相关用例） | ✅ 全部通过 |
| ruff check / ruff format --check | ✅ All checks passed |
| mypy src apps | ✅ no issues (41 files) |
| 评测 runner 四变体 | ✅ 可复现（含配置快照） |
| 无硬编码 | ✅ Stub 生成器明示且随上下文变化 |

**批准后进入 Milestone 2（Conversation vertical slice）**：对话 Agent 工具循环 + 记忆 + SSE（AC-03/04/05/08），复用 M1 的 RetrievalService/Repository/错误体系。
