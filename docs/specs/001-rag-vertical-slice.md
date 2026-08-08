# Spec 001: RAG Vertical Slice

> 状态：**待批准**（2026-08-08）
> 依据：`docs/milestones/m1-rag-plan.md`（已批准，含两项调整）、PRD Phase 1（AC-02、AC-11 RAG 部分）、ADR-013/014/015/016、M0 报告（V1~V7 结论）
> 范围：RAG 全链路 vertical slice；不含 Conversation Agent / Memory / Ops Agent / Frontend / Evaluation UI

---

## 1. 功能目标

1. **文档入库**：上传 PDF/DOCX/TXT/MD → 校验 → 解析 → 分片 → 向量化 → Milvus 索引 → 业务库版本记录（processing → ready），支持 SHA-256 幂等跳过与 `force=true` 重建新版本（ADR-016）。
2. **混合检索问答**：查询 → Dense + 原生 BM25 双路召回 → RRF 融合 →（可选）语义重排 → Context Builder → LLM 生成带引用答案（ADR-014）；回答只引用当前 `ready` 版本（FR-RAG-08）。
3. **可观测**：`debug=true` 返回各检索阶段候选（FR-RAG-04）；请求级 trace_id（NFR-03）；错误统一 envelope（G8）。
4. **Supporting capability（非核心业务）**：CLI 评测 runner 在 10~20 条黄金问题上跑四变体对照，验证 pipeline 可测可复现（AC-11 缩水版）；完整 30+ 集评测属 M5。

**非目标**：对话 Agent / 记忆 / 运维 / 前端 / 评测 UI / 兼容层别名（`/chat` 等）／文档删除。

## 2. 输入输出契约

### 2.1 领域对象（Pydantic）

```python
class DocumentPage(BaseModel):
    text: str
    page_number: int | None
    title_path: list[str]          # 标题层级（structure 分片必需）
    metadata: dict[str, Any]

class Chunk(BaseModel):            # 入库单元（DB + Milvus 两处一致）
    chunk_id: str                  # chk_<uuid8>
    knowledge_base_id: str         # P0 恒为 kb_default
    document_id: str
    version_id: str
    content: str
    content_hash: str              # SHA-256（全文）
    source_name: str
    page_number: int | None
    title_path: list[str]
    chunk_index: int
    embedding: list[float] | None  # 入库时填充；检索时不返回

class Citation(BaseModel):
    citation_id: str               # D{序号}-C{chunk_index}，如 D1-C3
    source_name: str
    page_number: int | None
    title_path: list[str]
    version_id: str                # ADR-016：引用绑定版本

class RagAnswer(BaseModel):
    answer: str
    citations: list[Citation]
    insufficient_evidence: bool
    retrieved_chunks: list[RetrievedChunkSummary]   # debug 用

class RetrievedChunkSummary(BaseModel):
    chunk_id: str
    source_name: str
    chunk_index: int
    stage: Literal["dense", "bm25", "fusion", "rerank"]
    score: float
```

### 2.2 配置契约（Pydantic Settings，前缀分组）

```env
DATABASE_URL=sqlite+aiosqlite:///./data/oncall.db
MILVUS_URI=./data/milvus_lite.db          # 正式 profile: http://milvus:19530
MILVUS_COLLECTION=oncall_chunks
EMBEDDING_PROVIDER=fake|openai_compatible
EMBEDDING_MODEL=                           # 默认 Qwen3-Embedding 系（runtime config）
EMBEDDING_DIM=1024
RAG_DENSE_TOP_K=20
RAG_SPARSE_TOP_K=20
RAG_RERANK_TOP_N=6
RAG_MAX_CONTEXT_TOKENS=6000
RERANKER_ENABLED=false                     # false = 消融变体 C
RERANKER_PROVIDER=fake|remote              # remote 需 base_url/key，无 key 时降级为纯融合
SPLIT_STRATEGY=recursive|structure
SPLIT_CHUNK_TOKENS=1000
SPLIT_OVERLAP_TOKENS=150
SPLIT_CHARS_PER_TOKEN=4                    # G8：tokenizer 不可得时的字符近似，在此声明
DOCUMENT_MAX_SIZE_MB=20
KB_DEFAULT=kb_default
```

模型名属于 runtime config（ADR-013）；无 key 时一切用 Fake，应用标记 degraded 而非崩溃（V1）。

## 3. 数据模型

### 3.1 业务库（SQLite + SQLAlchemy 2.x async + Alembic，ADR-015）

```
documents
  document_id        TEXT PK          # doc_<uuid8>，业务实体，跨版本稳定（ADR-016）
  knowledge_base_id  TEXT NOT NULL
  title              TEXT NOT NULL    # 原始文件名
  current_version_id TEXT NULL        # FK -> document_versions.version_id
  created_at         DATETIME

document_versions
  version_id     TEXT PK              # ver_<uuid8>
  document_id    TEXT FK -> documents
  content_hash   TEXT UNIQUE NOT NULL # SHA-256，同知识库幂等判重
  status         TEXT NOT NULL        # processing | ready | superseded
  file_path      TEXT NOT NULL        # 随机内部文件名（NFR-05）
  mime_type      TEXT
  size_bytes     INTEGER
  chunk_count    INTEGER DEFAULT 0
  error          TEXT NULL            # 失败阶段与原因
  created_at     DATETIME
```

约束与规则：

- `document_id` 稳定；同内容（同 hash + 同 KB）重复上传默认**跳过**（返回既有文档，幂等），`force=true` 重建。
- 状态流转：`processing → ready`（原子）；`ready → superseded`（仅当新版本 ready 之后，先新后旧，引用不断档）。
- 失败路径：`processing → failed`（记录 error 阶段）；无 ready 状态残留。

### 3.2 向量库（Milvus collection `oncall_chunks`，ADR-014，V5 验证形态）

| 字段 | 类型 | 说明 |
|---|---|---|
| chunk_id | VARCHAR PK | |
| knowledge_base_id | VARCHAR | 过滤维度 |
| document_id | VARCHAR | |
| version_id | VARCHAR | **分片绑定版本（ADR-016）** |
| content | VARCHAR(16384) `enable_analyzer=True` | Lite 不支持 TEXT → VARCHAR（V5） |
| content_hash | VARCHAR | |
| source_name | VARCHAR | |
| page_number | INT（nullable） | |
| title_path | VARCHAR | JSON 序列化 |
| chunk_index | INT | |
| dense | FLOAT_VECTOR(EMBEDDING_DIM) | |
| sparse | SPARSE_FLOAT_VECTOR | BM25 Function 服务端生成 |
| created_at | INT64 | |

- BM25 Function：`Function(type=FunctionType.BM25, input=["content"], output=["sparse"])`（V5）。
- 索引：dense 用 HNSW（配置可改 FLAT）；sparse 用自动索引。
- **检索过滤**：查询时从业务库取当前 `ready` 版本集合，构造 `version_id IN (...)` 过滤，作用于双路检索（实现时验证 filter 在 hybrid_search 中的位置，V5 未测；若不支持则退化为结果后过滤并在报告记录）。

### 3.3 引用（Citation）

领域对象（§2.1），不建表。生成时绑定 `version_id`；回答后校验该 version 仍为 ready，否则剔除该引用并置 `insufficient_evidence=true`。生成的 citations 写入 EvalRun 输出（JSONL）供引用指标计算；聊天会话持久化属 M2。

## 4. API Contract

统一规范入口 `/api/v1`（ADR-011）；错误 envelope：`{"error": {"code", "message", "trace_id"}}`（G8）；每次请求生成 trace_id（中间件）。

### 4.1 `POST /api/v1/documents`（multipart/form-data）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| file | file | ✅ | PDF/DOCX/TXT/MD，≤20MB |
| knowledge_base_id | str | 否 | 默认 `kb_default`，只能等于默认值（G1） |
| force | bool | 否 | 默认 false；true 时同 hash 重建新版本 |

**200**（新建 / force 重建）：
```json
{"document_id": "doc_a1b2", "version_id": "ver_c3d4", "status": "ready",
 "chunk_count": 17, "skipped": false, "error": null}
```
**200**（幂等跳过）：
```json
{"document_id": "doc_a1b2", "version_id": "ver_c3d4", "status": "ready",
 "chunk_count": 17, "skipped": true, "error": null}
```

### 4.2 `GET /api/v1/documents`

```json
{"items": [{"document_id": "doc_a1b2", "title": "支付服务告警处理手册.md",
            "current_version_id": "ver_c3d4", "version_count": 2, "created_at": "..."}]}
```

### 4.3 `GET /api/v1/documents/{document_id}`

文档详情 + 全部版本（含 superseded，ADR-016 演示）：
```json
{"document_id": "doc_a1b2", "title": "...", "knowledge_base_id": "kb_default",
 "versions": [{"version_id": "ver_c3d4", "status": "ready", "chunk_count": 17, "created_at": "..."},
              {"version_id": "ver_x9y8", "status": "superseded", "chunk_count": 12, "created_at": "..."}]}
```

### 4.4 `POST /api/v1/rag/query`

请求：
```json
{"query": "payment-service 错误率升高时第一步查什么？",
 "knowledge_base_id": "kb_default", "top_k": 6, "debug": false}
```

响应：
```json
{"answer": "先查告警与日志确认错误模式……",
 "citations": [{"citation_id": "D1-C3", "source_name": "支付服务告警处理手册.md",
                "page_number": 2, "title_path": ["错误率升高", "排查步骤"], "version_id": "ver_c3d4"}],
 "insufficient_evidence": false,
 "retrieved_chunks": null,
 "trace_id": "tr_...", "latency_ms": 412}
```

`debug=true` 时 `retrieved_chunks` 返回各阶段候选（dense/bm25/fusion/rerank，含 score）。

### 4.5 健康检查

- `GET /health/live` → `{"status": "alive"}`
- `GET /health/ready` → 检查 DB（SELECT 1）+ Milvus（连接/统计）+ 模型配置（V1 readiness 模式）；全部就绪 `{"status": "ready"}`，否则 `{"status": "degraded", "detail": "<原因>"}`（HTTP 200，不崩溃）。

## 5. Pipeline Behavior

### 5.1 Ingestion

```
上传 → 校验（扩展名+MIME+魔数+大小）→ SHA-256
  ├─ 已存在且 !force → 200 skipped（幂等）
  └─ 新文档 或 force →
       DB: document(+version processing) → Loader → Normalize → Splitter
       → Embedding → Milvus insert（dense + BM25 sparse 服务端生成）
       → version(ready, chunk_count 回填) → 若 force: 旧 ready 版本置 superseded
       任一步失败 → version(failed, error=阶段+原因)，不残留 ready
```

- Loader 错误：空文本 / 加密 PDF / 损坏文件 → `DOCUMENT_PARSE_FAILED`（FR-RAG-01，不静默成功）。
- 分片：`recursive`（SPLIT_CHUNK_TOKENS ±，overlap）与 `structure`（标题边界优先，过长章节递归，title_path 写入）两种策略，SPLIT_STRATEGY 配置选择。
- token 计数：优先 embedding 模型 tokenizer；不可得用 `SPLIT_CHARS_PER_TOKEN=4` 近似（G8，配置声明）。
- 同步执行（M1）：上传请求内完成全流程；≥2s 的阻塞在 async 路径中 await。

### 5.2 Query

```
规范化 → 取 ready 版本集合（业务库）→ hybrid_search：
    req1 dense topK=20（filter: version_id IN ready）
    req2 full-text BM25 topK=20（同 filter）
    ranker=RRFRanker(k=60)（原生，V5）
→ [可选] 语义重排：RERANKER_ENABLED=true 时，fusion 前 R 条 → rerank → top RAG_RERANK_TOP_N
    RERANKER_PROVIDER=fake（CI）/ remote（需 key；不可用降级为纯融合，不崩溃）
→ Context Builder：去重 → token 预算 6000 → 引用分配 [D1-C3] → 不可信资料分隔符声明
→ LLM 生成（结构化输出：真实模型 with_structured_output；Fake 用 JsonOutputParser+Pydantic，V1）
→ 引用校验（version ∈ ready）→ 响应（trace_id + latency_ms）
```

- 查询改写：M1 默认关闭（无硬编码；真实模型可选开启，Fake 时禁用）。
- 重排关闭（`RERANKER_ENABLED=false`）即消融变体 C；四变体 = A Dense-only / B BM25-only / C Fusion / D Fusion+Rerank（变体通过 runner 配置注入，不影响产品代码路径——产品代码只有一条"全功能"路径，变体由 runner 对检索器开关组合）。

## 6. Error Handling

| HTTP | code | 场景 |
|---|---|---|
| 415 | DOCUMENT_UNSUPPORTED | 文件类型/魔数不符 |
| 413 | DOCUMENT_TOO_LARGE | > DOCUMENT_MAX_SIZE_MB |
| 422 | DOCUMENT_PARSE_FAILED | 空文本/加密/损坏 |
| 404 | DOCUMENT_NOT_FOUND | 文档/版本不存在 |
| 422 | VALIDATION_ERROR | 请求参数非法（Pydantic） |
| 502 | EMBEDDING_FAILED | embedding 调用失败 |
| 502 | RETRIEVAL_FAILED | 检索阶段异常 |
| 503 | VECTORSTORE_UNAVAILABLE | Milvus 不可用 |
| 503 | MODEL_UNAVAILABLE | 模型配置缺失/调用失败 |
| 500 | INTERNAL_ERROR | 兜底 |

- 所有响应体统一 envelope；`message` 面向用户可理解，详细堆栈仅服务端日志（设计 §17）。
- 日志：JSON 结构化，含 timestamp/level/trace_id/endpoint/status/latency_ms/error_code。

## 7. Acceptance Criteria

| # | 标准 | 验证方式 |
|---|---|---|
| M1-AC1 | 上传预置 Runbook（MD/PDF）→ 返回 ready 与真实 chunk_count | API 集成测试 + 手工演示 |
| M1-AC2 | 相关问题检索命中正确来源；回答含文件名+页码/标题路径引用 | rag/query + 黄金问题断言 |
| M1-AC3 | 无关问题返回"证据不足"（insufficient_evidence=true）且不编造 | 黄金问题（无答案类）断言 |
| M1-AC4 | 同内容重复上传 skipped=true；force=true 生成新版本、旧版本 superseded、再次查询引用只指向新版本 | 集成测试 + 演示路径 |
| M1-AC5 | 四变体 A/B/C/D 在黄金问题上出对照报告（JSONL+MD，含配置快照 NFR-07） | `uv run python -m oncall_agent.evaluation` |
| M1-AC6 | 无 key 环境（Fake 模型 + FakeEmbeddings + FakeReranker）全链路可跑；真实模型为可选 | CI 测试 + degraded 检查 |
| M1-AC7 | 门禁：unit+integration 全绿；ruff/mypy 通过；无硬编码答案（Fake 仅测试路径） | 命令执行 |

**对照 PRD**：M1-AC1~3 对应 AC-02；M1-AC5 为 AC-11 RAG 部分的 M1 缩水版（完整 30+ 集正式报告在 M5）。

## 8. Test Cases

### 8.1 Unit（tests/unit）

| ID | 用例 | 预期 |
|---|---|---|
| U-01 | loader: MD/TXT 直读、PDF 分页、DOCX 段落 | DocumentPage 字段正确 |
| U-02 | loader: 空文本 / 加密 PDF / 损坏文件 | DOCUMENT_PARSE_FAILED |
| U-03 | splitter recursive: 超长文本切分 | 每片 ≤ 上限+overlap，相邻 overlap 正确 |
| U-04 | splitter structure: 标题边界优先 | title_path 正确写入，过长章节被递归切分 |
| U-05 | 幂等判定: 同 KB 同 hash | 判定 skip；不同 KB 不同判 |
| U-06 | 版本状态机: processing→ready / →failed；ready→superseded | 非法流转被拒 |
| U-07 | context builder: token 预算裁剪 | 总 token ≤ 6000，去重生效 |
| U-08 | context builder: citation id 分配 | [D1-C1..] 稳定格式 |
| U-09 | 引用校验: 引用版本 superseded | 剔除引用 + insufficient_evidence=true |
| U-10 | token 近似: 中英文混合 | 4 字符≈1 token 声明值生效 |

### 8.2 Integration（tests/integration，Milvus Lite + temp SQLite + Fake 模型）

| ID | 用例 | 预期 |
|---|---|---|
| I-01 | 上传 MD → ready，chunk_count 与实际一致 | 200 + 状态 |
| I-02 | 上传 PDF/DOCX/TXT 各一 | 全部 ready |
| I-03 | 重复上传同内容 | skipped=true，不新增版本 |
| I-04 | force=true 重建 → 旧版本 superseded | 详情含两版本 |
| I-05 | 查询命中正确 chunk，引用含文件名/页码 | citations 断言 |
| I-06 | 无答案问题 | insufficient_evidence=true |
| I-07 | v2 入库后查询只引 v2 | 引用 version_id = 新版本 |
| I-08 | dense-only / bm25-only / hybrid 三路检索结果 | 各变体可独立产出 |
| I-09 | debug=true 返回各阶段候选 | retrieved_chunks 非空且含 stage |
| I-10 | 非法文件类型 / 超 20MB | 415 / 413 envelope |
| I-11 | Milvus 不可用（错误 URI） | /health/ready degraded，rag/query 503 |

### 8.3 Eval（Supporting，tests/eval）

| ID | 用例 | 预期 |
|---|---|---|
| E-01 | runner 在 10~20 条黄金问题上跑 A/B/C/D | 四组指标 + 配置快照出 JSONL/MD |
| E-02 | 指标计算 Recall@K / MRR / citation P/R/coverage / 拒答正确率 | 数值可复现（同一配置两次运行一致或注明模型非确定性） |

## 9. 与 ADR 对应

- **ADR-014**：Milvus 原生 BM25（VARCHAR+analyzer+BM25 Function）、hybrid_search+RRFRanker、融合/重排两阶段分离、重排可关（变体 C）。
- **ADR-016**：documents/document_versions、chunk 绑定 version_id、superseded 保留、查询过滤 + 回答后引用校验。
- **ADR-015**：Repository 权威业务库 + Alembic；checkpoint 不涉及。
- **ADR-013**：Embedding/Reranker/ChatModel 走 ModelFactory 协议，Fake 供 CI，模型名 runtime config。
- **G8/NFR-03**：错误 envelope + trace_id；tokenizer 近似配置声明。
