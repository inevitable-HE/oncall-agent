"""DocumentRepository / ChatRepository：业务状态的权威持久化（ADR-015）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from oncall_agent.domain.chat import ChatMessageEntity, ChatSessionEntity
from oncall_agent.domain.documents import (
    DocumentEntity,
    DocumentVersionEntity,
    DocumentVersionStatus,
)
from oncall_agent.infrastructure.db.models import (
    ChatMessageORM,
    ChatSessionORM,
    DocumentORM,
    DocumentVersionORM,
)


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


class ChatRepository:
    """会话与消息（业务事实源，Spec 002 状态职责表）。"""

    @staticmethod
    def _to_session(row: ChatSessionORM) -> ChatSessionEntity:
        return ChatSessionEntity(
            session_id=row.session_id,
            memory_mode=row.memory_mode,
            summary=row.summary,
            created_at=row.created_at,
        )

    async def get_session(
        self, db: AsyncSession, session_id: str
    ) -> ChatSessionEntity | None:
        row = await db.get(ChatSessionORM, session_id)
        return self._to_session(row) if row else None

    async def create_session(
        self, db: AsyncSession, session: ChatSessionEntity
    ) -> None:
        db.add(
            ChatSessionORM(
                session_id=session.session_id,
                memory_mode=session.memory_mode,
                summary=session.summary,
            )
        )

    async def set_memory_mode(
        self, db: AsyncSession, session_id: str, memory_mode: str
    ) -> None:
        row = await db.get(ChatSessionORM, session_id)
        if row is None:
            raise ValueError(f"session 不存在: {session_id}")
        row.memory_mode = memory_mode

    async def update_summary(
        self, db: AsyncSession, session_id: str, summary: str
    ) -> None:
        row = await db.get(ChatSessionORM, session_id)
        if row is None:
            raise ValueError(f"session 不存在: {session_id}")
        row.summary = summary

    async def append_message(self, db: AsyncSession, msg: ChatMessageEntity) -> None:
        # seq：会话内单调递增（确定性、跨库可移植）
        max_seq = (
            await db.execute(
                select(ChatMessageORM.seq)
                .where(ChatMessageORM.session_id == msg.session_id)
                .order_by(ChatMessageORM.seq.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        db.add(
            ChatMessageORM(
                message_id=msg.message_id,
                seq=(max_seq or 0) + 1,
                session_id=msg.session_id,
                role=msg.role,
                content=msg.content,
                tool_calls_summary=msg.tool_calls_summary,
            )
        )

    async def list_recent(
        self, db: AsyncSession, session_id: str, limit: int
    ) -> list[ChatMessageEntity]:
        """最近 N 条消息（业务事实源读取，window 记忆）。"""
        stmt = (
            select(ChatMessageORM)
            .where(ChatMessageORM.session_id == session_id)
            .order_by(ChatMessageORM.seq.desc())  # seq 自增保证插入次序稳定
            .limit(limit)
        )
        rows = (await db.execute(stmt)).scalars().all()
        rows = list(reversed(rows))  # 恢复时间正序
        return [
            ChatMessageEntity(
                message_id=r.message_id,
                session_id=r.session_id,
                role=r.role,
                content=r.content,
                tool_calls_summary=r.tool_calls_summary,
                created_at=r.created_at,
            )
            for r in rows
        ]
