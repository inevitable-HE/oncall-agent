"""IngestionService（Spec 001 §5.1）：校验 → 幂等 → 解析 → 分片 → 向量化 → 入库 → 版本流转。

确定性规则（ADR-008）：幂等、状态流转、失败回滚全部确定性代码；LLM 不参与入库。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from oncall_agent.config import Settings
from oncall_agent.domain.documents import (
    DocumentEntity,
    DocumentVersionEntity,
    DocumentVersionStatus,
)
from oncall_agent.domain.rag import Chunk, UploadResult
from oncall_agent.infrastructure.db.repository import DocumentRepository
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.infrastructure.vectorstore.milvus_repo import MilvusRepository
from oncall_agent.rag.loaders import load_document, validate_file
from oncall_agent.rag.splitters import TokenCounter, split_pages
from oncall_agent.shared.errors import DocumentParseError, EmbeddingFailedError
from oncall_agent.shared.ids import new_id


class IngestionService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        repo: DocumentRepository,
        milvus: MilvusRepository,
        factory: ModelFactory,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._repo = repo
        self._milvus = milvus
        self._factory = factory

    async def ingest(
        self, filename: str, content: bytes, kb_id: str, force: bool = False
    ) -> UploadResult:
        # 1. 校验（扩展名 + 魔数 + 大小）
        ext = validate_file(filename, content, self._settings.document_max_size_mb)
        if kb_id != self._settings.kb_default:
            raise DocumentParseError(
                f"知识库不存在: {kb_id}（P0 仅支持 {self._settings.kb_default}）"
            )
        content_hash = hashlib.sha256(content).hexdigest()

        # 2. 幂等判定（ADR-008：同 KB 同哈希默认跳过，force 重建）
        async with self._session_factory() as db:
            existing = await self._repo.find_version_by_hash(db, kb_id, content_hash)
            if (
                existing is not None
                and existing.status == DocumentVersionStatus.READY
                and not force
            ):
                doc = await self._repo.get_document(db, existing.document_id)
                return UploadResult(
                    document_id=doc.document_id if doc else existing.document_id,
                    version_id=existing.version_id,
                    status=existing.status,
                    chunk_count=existing.chunk_count,
                    skipped=True,
                )

            # 文档实体：按 (kb, title) 复用（ADR-016：同一业务文档跨版本稳定），否则新建
            doc = await self._repo.get_document_by_title(db, kb_id, filename)
            if doc is None:
                doc = DocumentEntity(
                    document_id=new_id("doc"),
                    knowledge_base_id=kb_id,
                    title=filename,
                )
                await self._repo.create_document(db, doc)

            version = DocumentVersionEntity(
                version_id=new_id("ver"),
                document_id=doc.document_id,
                content_hash=content_hash,
                status=DocumentVersionStatus.PROCESSING,
                file_path="",
                mime_type=f"application/{ext.lstrip('.')}",
                size_bytes=len(content),
            )
            await self._repo.create_version(db, version)
            await db.commit()

            stage = ""
            try:
                # 3. 落盘（随机内部文件名，NFR-05）
                upload_dir = Path(self._settings.upload_dir)
                upload_dir.mkdir(parents=True, exist_ok=True)
                internal_path = upload_dir / new_id("f")
                internal_path.write_bytes(content)
                version.file_path = str(internal_path)

                # 4-5. 加载 + 分片
                stage = "load"
                pages = load_document(str(internal_path), ext)
                stage = "split"
                counter = TokenCounter(self._settings.split_chars_per_token)
                units = split_pages(
                    pages,
                    strategy=self._settings.split_strategy,
                    counter=counter,
                    chunk_tokens=self._settings.split_chunk_tokens,
                    overlap_tokens=self._settings.split_overlap_tokens,
                )

                # 6. 向量化
                stage = "embed"
                texts = [u.text for u in units]
                try:
                    embedding_model = self._factory.build_embedding_model()
                    vectors = await embedding_model.aembed_documents(texts)
                except Exception as e:
                    raise EmbeddingFailedError(f"Embedding 失败: {e}") from e

                # 7. Milvus 入库（dense + 服务端 BM25 sparse）
                stage = "index"
                self._milvus.ensure_collection(self._factory.embedding_dim())
                chunks = [
                    Chunk(
                        chunk_id=new_id("chk"),
                        knowledge_base_id=kb_id,
                        document_id=doc.document_id,
                        version_id=version.version_id,
                        content=u.text,
                        content_hash=hashlib.sha256(u.text.encode()).hexdigest(),
                        source_name=filename,
                        page_number=u.page_number,
                        title_path=u.title_path or [],
                        chunk_index=i,
                        embedding=vectors[i],
                    )
                    for i, u in enumerate(units)
                ]
                self._milvus.insert_chunks(chunks)

                # 8. 原子切 ready + 更新当前版本（先新后旧，引用不断档）
                stage = "commit"
                await self._repo.set_version_status(
                    db,
                    version.version_id,
                    DocumentVersionStatus.READY,
                    chunk_count=len(chunks),
                )
                old_current = doc.current_version_id
                await self._repo.set_current_version(
                    db, doc.document_id, version.version_id
                )
                if old_current and old_current != version.version_id:
                    await self._repo.set_version_status(
                        db, old_current, DocumentVersionStatus.SUPERSEDED
                    )
                await db.commit()

                return UploadResult(
                    document_id=doc.document_id,
                    version_id=version.version_id,
                    status=DocumentVersionStatus.READY,
                    chunk_count=len(chunks),
                )
            except Exception as e:
                try:
                    await self._repo.set_version_status(
                        db,
                        version.version_id,
                        DocumentVersionStatus.FAILED,
                        error=f"{stage}: {e}",
                    )
                    await db.commit()
                except Exception:  # noqa: BLE001, S110 — 状态回写失败不影响原始错误
                    pass
                if isinstance(e, Exception):
                    raise
                raise
