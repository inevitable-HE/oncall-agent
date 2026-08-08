# Milestone 1 — RAG Vertical Slice 实现计划

> 状态：**待批准**（2026-08-08，M0 验证通过后）
> 依据：PRD Phase 1（AC-02、AC-11 RAG 部分）、技术设计 §8/§13/§20、ADR-013/014/015/016、M0 报告
> 范围：RAG 全链路 vertical slice；**不含** Conversation Agent / Memory / Ops Agent / Frontend / Evaluation UI

## 1. 数据模型设计

### 1.1 业务库（SQLite，SQLAlchemy 2.x async + Alembic，ADR-015）

```
documents
  document_id   PK（doc_xxx，业务实体，跨版本稳定 — ADR-016）
  knowledge_base_id  （P0 恒为 kb_default，G1）
  title         原始文件名
  current_version_id  FK -> document_versions
  created_at

document_versions
  version_id     PK（ver_xxx）
  document_id    FK -> documents
  content_hash   SHA-256，同知识库内唯一（幂等判重，ADR-008）
  status         processing | ready | superseded
  file_path      随机内部文件名（NFR-05）
  mime_type / size_bytes
  chunk_count
  error          失败阶段信息（nullable）
  created_at
```

关键规则：首次入库创建 document + version(processing→ready)；同 hash 默认跳过（幂等）；`force=true` 重建 → 新 version，旧 version 置 `superseded`（保留不删，删除属 P1）；失败记录具体阶段。

### 1.2 向量库（Milvus collection `oncall_chunks`，ADR-014 形态，V5 已验证）

| 字段 | 类型 | 说明 |
|---|---|---|
| chunk_id | VARCHAR PK | `chk_xxx` |
| knowledge_base_id | VARCHAR | 过滤维度 |
| document_id / version_id | VARCHAR | **分片绑定版本（ADR-016）** |
| content | VARCHAR(16384) `enable_analyzer=True` | 文本（Lite 不支持 TEXT → VARCHAR，V5 结论） |
| content_hash / source_name / page_number / title_path / chunk_index | VARCHAR/INT | 来源与定位 |
| dense | FLOAT_VECTOR(dim=配置) | Embedding 输出 |
| sparse | SPARSE_FLOAT_VECTOR | 原生 BM25 Function 服务端生成 |
| created_at | INT64 | |

检索时以 `version_id IN (当前 ready 版本集合)` 过滤（查询时从业务库取，确定性保证 FR-RAG-08）。

### 1.3 引用（citations）

`Citation` 为领域对象（Pydantic），非业务表：`citation_id`（`D{idx}-C{chunk_index}` 稳定格式）、`source_name`、`page_number`、`title_path`、`version_id`、`evidence_id`。M1 的回答引用在生成时绑定当前 ready 版本（ADR-016）；生成的 citations 落入 EvalRun 输出（JSONL）供引用精确率/召回率计算，不建表（聊天会话持久化属 M2）。

## 2. Ingestion Pipeline

```
POST /api/v1/documents
 → 校验（扩展名 + MIME + 魔数 + ≤20MB，NFR-05）
 → SHA-256 幂等判定（同 KB 同 hash：默认跳过；force=true 走重建）
 → Loader（统一 DocumentPage{text, page_number, title_path, metadata}）
     - PDF: pypdf 逐页   DOCX: python-docx   TXT/MD: 直读
     - 空文本/加密/损坏 → 明确领域错误（FR-RAG-01）
 → Normalize（统一换行、去重复页眉页脚；不改事实）
 → Splitter（FR-RAG-02 两种策略，可配置）
     - recursive: 800~1200 tokens, overlap 100~200（G8: 优先 embedding tokenizer，不可得按 4 字符≈1 token 近似并在配置声明）
     - structure: 标题边界优先，过长章节再递归，title_path 写入元数据
 → Embedding（ModelFactory Embedding 协议，ADR-013；默认 OpenAI-compatible Qwen3-Embedding 系；FakeEmbeddings 供 CI）
 → 写 DB：document/version(processing) → insert Milvus（dense + BM25 服务端生成 sparse）→ version(ready) 原子切换（chunk_count 回填）
 → 失败：version 状态置失败并记录阶段，不残留 ready
```

幂等与并发：单上传任务内串行；`force=true` 时新 version 先入库、成功后旧 version 置 superseded（先新后旧，保证引用不断档）。

## 3. Query Pipeline（ADR-014 两阶段排序）

```
POST /api/v1/rag/query
 → 查询规范化（小写/空白）
 →（可选）查询改写：默认关闭（真实模型可选开启，Fake 时禁用——不硬编码）
 → 取当前 ready version_id 集合（业务库）→ 构造过滤表达式
 → Milvus hybrid_search：
     - dense topK（RAG_DENSE_TOP_K=20）
     - full-text BM25 topK（RAG_SPARSE_TOP_K=20，V5 验证的 list 形式）
     - RRF 融合（原生 RRFRanker(k=60)，V5 验证）
 → 语义重排（可选，RERANKER_ENABLED=false 默认关闭 = 消融变体 C）：
     - Reranker 协议 + FakeReranker（确定性：按融合序降权）
     - 真实模型可配置（Qwen3-Reranker 系，经 OpenAI-compatible rerank API），不可用降级为纯融合不崩溃
     - 输出 top RAG_RERANK_TOP_N=6
 → Context Builder：去重、token 预算（RAG_MAX_CONTEXT_TOKENS=6000）、稳定 citation_id（[D1-C3]）、不可信资料分隔符声明
 → 答案生成：LLM 结构化输出 RagAnswer{answer, citations, insufficient_evidence, retrieved_chunks}（ADR-008：仅生成环节用 LLM；Fake 模型跑通 CI）
 → 引用校验：citation 对应 chunk 的 version_id 必须 ∈ ready 集合，否则剔除并置 insufficient_evidence
 → 响应 + trace_id + 延迟；debug=true 返回各阶段候选（FR-RAG-04 保留阶段结果）
```

## 4. API 设计

规范入口统一 `/api/v1`（ADR-011）；兼容层 `/chat` 等不在 M1（M2 起）。

| 方法 | 路径 | 请求 | 响应要点 |
|---|---|---|---|
| POST | /api/v1/documents | multipart: file, knowledge_base_id=kb_default, force=false | document_id, version_id, status, chunk_count, error |
| GET | /api/v1/documents | — | 列表（含状态/版本数） |
| GET | /api/v1/documents/{id} | — | 详情 + versions（含 superseded，ADR-016 演示） |
| GET | /api/v1/documents/{id}/versions | — | 版本列表 |
| POST | /api/v1/rag/query | {query, knowledge_base_id?, top_k?, debug?} | {answer, citations[], insufficient_evidence, retrieved_chunks(debug), trace_id, latency_ms} |
| GET | /health/live, /health/ready | — | ready 检查 DB+Milvus+模型配置 → ready/degraded |

错误统一 `{error: {code, message, trace_id}}`（G8）；错误码复用设计 §17 枚举（DOCUMENT_UNSUPPORTED / DOCUMENT_PARSE_FAILED / VECTORSTORE_UNAVAILABLE / RETRIEVAL_FAILED / MODEL_UNAVAILABLE / EMBEDDING_FAILED）；请求级 trace_id 中间件 + JSON 结构化日志（NFR-03）。

## 5. 测试策略

| 层 | 内容 |
|---|---|
| tests/unit | loaders（四类 + 空/加密/损坏错误）、splitters（recursive 边界/overlap、structure 标题边界、title_path）、hash 幂等判定、version 状态机（processing→ready/superseded）、context builder（预算/citation id/去重/不可信分隔）、Citation 校验逻辑 |
| tests/integration | Milvus Lite 入库→检索 roundtrip（dense / bm25 / hybrid / RRF 顺序）、filter 按 ready 版本集合生效、SQLite 记录（temp aiosqlite）、API（上传→ready→查询→引用；force 重建→旧版本 superseded→查询只引新版；重复上传跳过）、Fake 模型全链路 |
| tests/eval | **Supporting capability**（非核心业务范围）：CLI runner（无 UI）用 **10~20 条黄金问题集**（data/evals/rag/v1）验证 RAG pipeline——四变体 A/B/C/D 对照，指标 Recall@K、MRR、citation precision/recall/coverage、拒答正确率、TTFT/延迟；Fake 模型 CI 可跑；输出 reports/evals/*.md + JSONL。**30+ 完整评测集与正式评测报告推迟到 M5 Evaluation** |

新增依赖：`pypdf`、`python-docx`、`sqlalchemy`、`alembic`（M1 锁版本）。

## 6. 验收标准（对应 PRD）

1. **AC-02**：上传预置 Runbook → 文档 `ready`、显示真实分片数；相关问题检索到正确来源；回答含文件名+页码/标题引用；无关问题明确"证据不足"不编造。
2. **AC-11（RAG 部分，M1 缩水版）**：CLI 一条命令在 10~20 条黄金问题上产出四组对照（A Dense-only / B BM25-only / C Fusion / D Fusion+Rerank）报告，含配置快照（NFR-07），证明 pipeline 可测可复现；**完整 30+ 集正式评测报告属 M5**。
3. **ADR-016 演示路径**：v1 入库提问 → v2 force 重入库 → 旧 version `superseded` → 再提问引用只指向 v2；同内容重复上传默认跳过。
4. **门禁**：unit + integration 全绿；lint/format/type-check 通过；无硬编码答案（Fake 模型仅测试，正式演示支持真实模型）。

## 7. 与 ADR-014/016 对应关系

| ADR/决策 | M1 落地 |
|---|---|
| **ADR-014** Milvus 原生 BM25 + 两阶段排序 | VARCHAR+enable_analyzer + FunctionType.BM25 产出 sparse（V5 已验证形态）；hybrid_search + 原生 RRFRanker；融合排序与语义重排两个阶段职责分离（Reranker 独立协议）；`RERANKER_ENABLED=false` 即消融变体 C |
| **ADR-016** 文档版本模型 | documents/versions 两表；chunks 绑定 version_id；superseded 保留；查询过滤 ready 版本集合 + 回答后引用校验 |
| ADR-015（配套） | Repository 权威业务库（SQLAlchemy+Alembic）；checkpoint 不涉及（M2+） |
| ADR-013（配套） | Embedding/Reranker 走 ModelFactory 协议；Fake 供 CI；模型名 runtime config |
| G8 / NFR-03（配套） | 错误 envelope + trace_id；tokenizer 近似在配置声明 |

## 8. 执行步骤（获批后按序进行，每步展示证据）

1. 新增依赖锁定（pypdf/python-docx/sqlalchemy/alembic）+ Alembic 初始迁移（documents/document_versions）
2. 骨架：config（Pydantic Settings 分组）、shared（errors/ids/trace）、domain 模型
3. Infrastructure：DB Repository + Milvus Repository（V5 形态）
4. RAG：loaders → splitters → embeddings → ingestion service → index
5. RAG：retrievers（dense/bm25/hybrid/RRF）→ rerankers（协议+Fake）→ context builder → generation
6. Application + API：documents 路由、rag/query 路由、health、错误处理、trace 中间件
7. 预置数据：data/knowledge（Runbook 等演示文档）+ data/evals/rag/v1 黄金问题集（10~20 条，覆盖精确/改写/跨分片/干扰/无答案/版本更新）
8. 评测 runner（CLI，Supporting capability）+ 四变体 pipeline 验证报告
9. 全量测试 + lint/format/mypy + 汇总报告 → 门禁 → 获批后进入 M2

## 范围声明

- **含**：CLI 评测 runner + 10~20 条黄金问题集（Supporting capability，用于 pipeline 验证；无任何 UI）
- **不含**：Conversation Agent、Memory、Ops Agent、Frontend、Evaluation UI、兼容层别名、webhook、文档删除
