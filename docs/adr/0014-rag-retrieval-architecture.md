# ADR-014: RAG 检索架构——Milvus 原生 BM25 + 两阶段排序

Status: accepted (2026-08-08)

正式（演示）profile 的 Dense 与 BM25 均承载于 Milvus：dense 用向量字段，sparse 用 Milvus 原生 BM25 / full-text search。应用侧 BM25 仅作为 Milvus Lite / 测试 profile 的 fallback（与 ADR-006 统一检索契约测试配套），P0 不引入 Elasticsearch。

检索管线固定为两阶段排序，两阶段职责必须区分：

1. **融合排序（fusion ranker）**：RRF 确定性合并 Dense topK 与 BM25 topK 的候选排名，无语义打分；
2. **语义重排（semantic reranker）**：cross-encoder 对融合候选打分并压缩到最终上下文；默认 Qwen3-Reranker-0.6B，模型可配置，必须支持关闭。

关闭 reranker 即消融变体 C（Dense+BM25+RRF）；RAG 四组对照（A/B/C/D）与管线一一对应（ADR-009）。Reranker 不可用时降级为纯融合结果，不崩溃。

被否方案：
- P0 引入 Elasticsearch：额外运维组件，与 Milvus 职责重叠；
- 应用侧 BM25 作为正式 profile：与 Milvus 原生能力重复，且无法利用 Milvus 统一存储与混合查询。
