"""RetrievalService（Spec 001 §5.2）：混合检索 → 可选重排 → context → 生成 → 引用校验。"""

from __future__ import annotations

import time

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from oncall_agent.config import Settings
from oncall_agent.domain.rag import RagAnswer, RagQueryRequest, RetrievedChunkSummary
from oncall_agent.infrastructure.db.repository import DocumentRepository
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.infrastructure.vectorstore.milvus_repo import (
    MODE_HYBRID,
    MilvusRepository,
)
from oncall_agent.rag.context import ContextBuilder
from oncall_agent.rag.generation import AnswerGenerator
from oncall_agent.rag.rerankers import FakeReranker, Reranker


class RetrievalService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        repo: DocumentRepository,
        milvus: MilvusRepository,
        factory: ModelFactory,
        generator: AnswerGenerator | None = None,
        context_builder: ContextBuilder | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._repo = repo
        self._milvus = milvus
        self._factory = factory
        self._generator = generator or AnswerGenerator(settings, factory)
        self._context_builder = context_builder or ContextBuilder(settings)
        self._reranker = reranker or FakeReranker()

    async def query(
        self,
        req: RagQueryRequest,
        *,
        mode: str = MODE_HYBRID,
        rerank: bool | None = None,
    ) -> RagAnswer:
        """mode: dense | bm25 | hybrid（评测变体注入点）；rerank 覆盖配置（变体 D）。"""
        start = time.monotonic()
        query = " ".join(req.query.split())  # 规范化

        async with self._session_factory() as db:
            ready_versions = await self._repo.current_ready_versions(
                db, req.knowledge_base_id
            )
        if not ready_versions:
            return RagAnswer(
                answer="知识库尚无 ready 文档，证据不足，无法回答。",
                insufficient_evidence=True,
            )

        embedding_model = self._factory.build_embedding_model()
        emb = await embedding_model.aembed_query(query)
        hits = self._milvus.hybrid_search(
            query,
            emb,
            ready_versions,
            mode=mode,
            dense_top_k=self._settings.rag_dense_top_k,
            sparse_top_k=self._settings.rag_sparse_top_k,
            output_limit=max(
                self._settings.rag_dense_top_k, self._settings.rag_sparse_top_k
            ),
        )

        rerank_on = self._settings.reranker_enabled if rerank is None else rerank
        if rerank_on:
            hits = await self._reranker.rerank(
                query, hits, self._settings.rag_rerank_top_n
            )

        top = hits[: req.top_k]
        context_text, citations = self._context_builder.build(query, top)

        # 引用校验（ADR-016）：剔除不属 ready 版本的引用
        valid = [c for c in citations if c.version_id in ready_versions]
        answer = await self._generator.generate(query, context_text, valid)
        answer.citations = valid
        if not valid:
            answer.insufficient_evidence = True

        if req.debug:
            answer.retrieved_chunks = [
                RetrievedChunkSummary(
                    chunk_id=h.chunk_id,
                    source_name=h.source_name,
                    chunk_index=h.chunk_index,
                    stage=h.stage,
                    score=round(h.score, 4),
                )
                for h in hits[
                    : max(
                        self._settings.rag_dense_top_k, self._settings.rag_sparse_top_k
                    )
                ]
            ]

        answer.answer = answer.answer  # 保持原样
        _ = time.monotonic() - start  # latency 由 API 层记录（含序列化）
        return answer
