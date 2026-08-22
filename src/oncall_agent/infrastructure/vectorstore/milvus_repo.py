"""Milvus Repository（ADR-014：Dense + 原生 BM25 均由 Milvus 承载，V5 验证形态）。

- Lite 不支持 DataType.TEXT → content 用 VARCHAR(16384, enable_analyzer=True)
- BM25 Function 服务端生成 sparse
- hybrid_search + 原生 RRFRanker(k=60)
- ready 版本过滤经 AnnSearchRequest.filter（Spec 001 §3.2）
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

from pymilvus import (
    AnnSearchRequest,
    CollectionSchema,
    DataType,
    FieldSchema,
    Function,
    FunctionType,
    MilvusClient,
    RRFRanker,
)

from oncall_agent.config import Settings
from oncall_agent.domain.rag import Chunk
from oncall_agent.rag.tokenize import segment_for_bm25
from oncall_agent.shared.errors import VectorStoreUnavailableError


@dataclass
class SearchHit:
    chunk_id: str
    document_id: str
    version_id: str
    source_name: str
    chunk_index: int
    page_number: int | None
    title_path: list[str]
    content: str
    score: float
    stage: str


MODE_DENSE = "dense"
MODE_BM25 = "bm25"
MODE_HYBRID = "hybrid"


class MilvusRepository:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._collection = settings.milvus_collection
        self._client: MilvusClient | None = None

    def _get_client(self) -> MilvusClient:
        if self._client is None:
            try:
                uri = self._settings.milvus_uri
                if not uri.startswith(("http://", "https://")):
                    parent = os.path.dirname(uri)
                    if parent and not os.path.exists(parent):
                        os.makedirs(parent, exist_ok=True)  # Lite 本地文件需父目录存在
                self._client = MilvusClient(uri=uri)
            except Exception as e:
                raise VectorStoreUnavailableError(f"Milvus 连接失败: {e}") from e
        return self._client

    def ensure_collection(self, dim: int) -> None:
        client = self._get_client()
        try:
            if client.has_collection(self._collection):
                return
            schema = CollectionSchema(
                fields=[
                    FieldSchema(
                        name="chunk_id",
                        dtype=DataType.VARCHAR,
                        max_length=64,
                        is_primary=True,
                    ),
                    FieldSchema(
                        name="knowledge_base_id", dtype=DataType.VARCHAR, max_length=64
                    ),
                    FieldSchema(
                        name="document_id", dtype=DataType.VARCHAR, max_length=64
                    ),
                    FieldSchema(
                        name="version_id", dtype=DataType.VARCHAR, max_length=64
                    ),
                    FieldSchema(
                        name="content", dtype=DataType.VARCHAR, max_length=16384
                    ),
                    # 预分词字段：jieba 分词空格拼接后由 standard analyzer 切分（ADR-014 注记）
                    FieldSchema(
                        name="content_seg",
                        dtype=DataType.VARCHAR,
                        max_length=16384,
                        enable_analyzer=True,
                    ),
                    FieldSchema(
                        name="content_hash", dtype=DataType.VARCHAR, max_length=64
                    ),
                    FieldSchema(
                        name="source_name", dtype=DataType.VARCHAR, max_length=512
                    ),
                    FieldSchema(name="page_number", dtype=DataType.INT64),
                    FieldSchema(
                        name="title_path", dtype=DataType.VARCHAR, max_length=1024
                    ),
                    FieldSchema(name="chunk_index", dtype=DataType.INT64),
                    FieldSchema(name="dense", dtype=DataType.FLOAT_VECTOR, dim=dim),
                    FieldSchema(name="sparse", dtype=DataType.SPARSE_FLOAT_VECTOR),
                    FieldSchema(name="created_at", dtype=DataType.INT64),
                ],
                functions=[
                    Function(
                        name="bm25_fn",
                        function_type=FunctionType.BM25,
                        input_field_names=["content_seg"],
                        output_field_names=["sparse"],
                        params={"analyzer_params": {"type": "standard"}},
                    )
                ],
            )
            client.create_collection(collection_name=self._collection, schema=schema)
            # 索引：dense 用 HNSW；sparse 用自动索引
            try:
                index_params = client.prepare_index_params()
                index_params.add_index(
                    field_name="dense",
                    index_type="HNSW",
                    metric_type="L2",
                    params={"M": 16, "efConstruction": 64},
                )
                index_params.add_index(
                    field_name="sparse",
                    index_type="SPARSE_INVERTED_INDEX",
                    metric_type="BM25",
                )
                client.create_index(
                    collection_name=self._collection, index_params=index_params
                )
            except Exception as e:  # noqa: BLE001 — 索引失败不阻塞数据写入，检索前重试
                print(f"[milvus] 索引创建失败（将重试/降级）: {e}")
        except VectorStoreUnavailableError:
            raise
        except Exception as e:
            raise VectorStoreUnavailableError(f"创建 collection 失败: {e}") from e

    def _ensure_loaded(self, client: MilvusClient) -> None:
        """幂等加载集合（Milvus Lite 集合可能因进程重启/闲置处于 released——
        U-1 实测：检索报 code=101 released；load 已加载集合为幂等操作）。"""
        try:
            client.load_collection(collection_name=self._collection)
        except Exception:  # noqa: BLE001, S110 — load 失败交由后续检索归一化
            pass

    def insert_chunks(self, chunks: list[Chunk]) -> None:
        client = self._get_client()
        now = int(time.time())
        rows = [
            {
                "chunk_id": c.chunk_id,
                "knowledge_base_id": c.knowledge_base_id,
                "document_id": c.document_id,
                "version_id": c.version_id,
                "content": c.content,
                "content_seg": segment_for_bm25(c.content),
                "content_hash": c.content_hash,
                "source_name": c.source_name,
                "page_number": c.page_number
                or 0,  # 约定：0 = 无页码（Lite 不接受 INT64 None）
                "title_path": json.dumps(c.title_path, ensure_ascii=False),
                "chunk_index": c.chunk_index,
                "dense": c.embedding,
                "created_at": now,
            }
            for c in chunks
        ]
        try:
            client.insert(collection_name=self._collection, data=rows)
        except Exception as e:
            raise VectorStoreUnavailableError(f"写入 Milvus 失败: {e}") from e

    def _version_expr(self, ready_versions: list[str]) -> str:
        """ADR-016 过滤：只检索当前 ready 版本的分片。"""
        quoted = ", ".join(f'"{v}"' for v in ready_versions)
        return f"version_id in [{quoted}]"

    def _to_hit(self, hit: dict, stage: str) -> SearchHit:
        entity = hit.get("entity", {})
        return SearchHit(
            chunk_id=hit.get("id") or entity.get("chunk_id", ""),
            document_id=entity.get("document_id", ""),
            version_id=entity.get("version_id", ""),
            source_name=entity.get("source_name", ""),
            chunk_index=int(entity.get("chunk_index", 0) or 0),
            page_number=entity.get("page_number") or None,
            title_path=json.loads(entity.get("title_path", "[]")),
            content=entity.get("content", ""),
            score=float(hit.get("distance", hit.get("score", 0.0))),
            stage=stage,
        )

    def hybrid_search(
        self,
        query_text: str,
        dense_embedding: list[float],
        ready_versions: list[str],
        *,
        mode: str = MODE_HYBRID,
        dense_top_k: int = 20,
        sparse_top_k: int = 20,
        output_limit: int = 6,
    ) -> list[SearchHit]:
        """双路检索 + RRF 融合（或单路，供评测变体 A/B）。"""
        client = self._get_client()
        self._ensure_loaded(client)  # U-1：集合 released 时幂等加载
        if not ready_versions:
            return []
        expr = self._version_expr(ready_versions)
        output_fields = [
            "document_id",
            "version_id",
            "source_name",
            "chunk_index",
            "page_number",
            "title_path",
            "content",
        ]
        try:
            if mode == MODE_DENSE:
                res = client.search(
                    collection_name=self._collection,
                    data=[dense_embedding],
                    anns_field="dense",
                    filter=expr,
                    limit=dense_top_k,
                    output_fields=output_fields,
                    search_params={"metric_type": "L2", "params": {}},
                )
                return [self._to_hit(h, MODE_DENSE) for h in res[0]]
            if mode == MODE_BM25:
                res = client.search(
                    collection_name=self._collection,
                    data=[
                        segment_for_bm25(query_text)
                    ],  # 查询端同样预分词（与索引一致）
                    anns_field="sparse",
                    filter=expr,
                    limit=sparse_top_k,
                    output_fields=output_fields,
                    search_params={"metric_type": "BM25", "params": {}},
                )
                return [self._to_hit(h, MODE_BM25) for h in res[0]]

            req_dense = AnnSearchRequest(
                data=[dense_embedding],
                anns_field="dense",
                param={"metric_type": "L2", "params": {}},
                limit=dense_top_k,
                filter=expr,
            )
            req_bm25 = AnnSearchRequest(
                data=[segment_for_bm25(query_text)],  # 查询端同样预分词（与索引一致）
                anns_field="sparse",
                param={"metric_type": "BM25", "params": {}},
                limit=sparse_top_k,
                filter=expr,
            )
            res = client.hybrid_search(
                collection_name=self._collection,
                reqs=[req_dense, req_bm25],
                ranker=RRFRanker(k=60),
                limit=output_limit,
                output_fields=output_fields,
            )
            return [self._to_hit(h, "fusion") for h in res[0]]
        except VectorStoreUnavailableError:
            raise
        except Exception as e:
            raise VectorStoreUnavailableError(f"检索失败: {e}") from e

    def delete_by_document(self, document_id: str) -> None:
        """删除某文档的全部分片（U-3：文档删除的 Milvus 侧级联）。"""
        client = self._get_client()
        self._ensure_loaded(client)
        try:
            client.delete(
                collection_name=self._collection,
                filter=f'document_id == "{document_id}"',
            )
        except Exception as e:  # noqa: BLE001 — 删除失败不阻塞业务删除（引用由 ready 过滤兜底）
            print(f"[milvus] 分片删除失败（引用过滤兜底）: {e}")

    def ping(self) -> bool:
        try:
            client = self._get_client()
            return client.has_collection(self._collection)
        except Exception:  # noqa: BLE001
            return False
