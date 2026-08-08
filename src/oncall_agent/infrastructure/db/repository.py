"""DocumentRepository：业务状态的权威持久化（ADR-015）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from oncall_agent.domain.documents import (
    DocumentEntity,
    DocumentVersionEntity,
    DocumentVersionStatus,
)
from oncall_agent.infrastructure.db.models import DocumentORM, DocumentVersionORM


class DocumentRepository:
    """所有方法以调用方提供的 session 为单位（service 控制事务边界）。"""

    @staticmethod
    def _to_entity(doc: DocumentORM) -> DocumentEntity:
        return DocumentEntity(
            document_id=doc.document_id,
            knowledge_base_id=doc.knowledge_base_id,
            title=doc.title,
            current_version_id=doc.current_version_id,
            created_at=doc.created_at,
        )

    @staticmethod
    def _to_version_entity(v: DocumentVersionORM) -> DocumentVersionEntity:
        return DocumentVersionEntity(
            version_id=v.version_id,
            document_id=v.document_id,
            content_hash=v.content_hash,
            status=v.status,
            file_path=v.file_path,
            mime_type=v.mime_type,
            size_bytes=v.size_bytes,
            chunk_count=v.chunk_count,
            error=v.error,
            created_at=v.created_at,
        )

    async def create_document(self, db: AsyncSession, doc: DocumentEntity) -> None:
        db.add(
            DocumentORM(
                document_id=doc.document_id,
                knowledge_base_id=doc.knowledge_base_id,
                title=doc.title,
                current_version_id=doc.current_version_id,
            )
        )

    async def create_version(
        self, db: AsyncSession, version: DocumentVersionEntity
    ) -> None:
        db.add(
            DocumentVersionORM(
                version_id=version.version_id,
                document_id=version.document_id,
                content_hash=version.content_hash,
                status=version.status,
                file_path=version.file_path,
                mime_type=version.mime_type,
                size_bytes=version.size_bytes,
                chunk_count=version.chunk_count,
                error=version.error,
            )
        )

    async def find_version_by_hash(
        self, db: AsyncSession, kb: str, content_hash: str
    ) -> DocumentVersionEntity | None:
        stmt = (
            select(DocumentVersionORM)
            .join(DocumentORM)
            .where(
                DocumentORM.knowledge_base_id == kb,
                DocumentVersionORM.content_hash == content_hash,
            )
            .order_by(DocumentVersionORM.created_at.desc())
            .limit(1)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        return self._to_version_entity(row) if row else None

    async def get_document(
        self, db: AsyncSession, document_id: str
    ) -> DocumentEntity | None:
        row = await db.get(DocumentORM, document_id)
        return self._to_entity(row) if row else None

    async def get_document_by_title(
        self, db: AsyncSession, kb: str, title: str
    ) -> DocumentEntity | None:
        """同一业务文档按 (kb, title) 识别（ADR-016：document_id 跨版本稳定）。"""
        stmt = (
            select(DocumentORM)
            .where(DocumentORM.knowledge_base_id == kb, DocumentORM.title == title)
            .order_by(DocumentORM.created_at)
            .limit(1)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        return self._to_entity(row) if row else None

    async def get_version(
        self, db: AsyncSession, version_id: str
    ) -> DocumentVersionEntity | None:
        row = await db.get(DocumentVersionORM, version_id)
        return self._to_version_entity(row) if row else None

    async def set_version_status(
        self,
        db: AsyncSession,
        version_id: str,
        status: str,
        *,
        chunk_count: int | None = None,
        error: str | None = None,
    ) -> None:
        row = await db.get(DocumentVersionORM, version_id)
        if row is None:
            raise ValueError(f"version 不存在: {version_id}")
        from oncall_agent.domain.documents import validate_transition

        validate_transition(row.status, status)
        row.status = status
        if chunk_count is not None:
            row.chunk_count = chunk_count
        if error is not None:
            row.error = error

    async def set_current_version(
        self, db: AsyncSession, document_id: str, version_id: str
    ) -> None:
        row = await db.get(DocumentORM, document_id)
        if row is None:
            raise ValueError(f"document 不存在: {document_id}")
        row.current_version_id = version_id

    async def list_documents(self, db: AsyncSession, kb: str) -> list[DocumentEntity]:
        stmt = (
            select(DocumentORM)
            .where(DocumentORM.knowledge_base_id == kb)
            .order_by(DocumentORM.created_at)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [self._to_entity(r) for r in rows]

    async def list_versions(
        self, db: AsyncSession, document_id: str
    ) -> list[DocumentVersionEntity]:
        stmt = (
            select(DocumentVersionORM)
            .where(DocumentVersionORM.document_id == document_id)
            .order_by(DocumentVersionORM.created_at)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [self._to_version_entity(r) for r in rows]

    async def current_ready_versions(self, db: AsyncSession, kb: str) -> list[str]:
        """查询期过滤：当前 ready 版本集合（FR-RAG-08 / ADR-016）。"""
        stmt = (
            select(DocumentVersionORM.version_id)
            .join(DocumentORM)
            .where(
                DocumentORM.knowledge_base_id == kb,
                DocumentVersionORM.status == DocumentVersionStatus.READY,
            )
        )
        return list((await db.execute(stmt)).scalars().all())
