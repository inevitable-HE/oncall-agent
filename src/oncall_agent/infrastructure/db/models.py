"""ORM 模型（Spec 001 §3.1：documents / document_versions）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from oncall_agent.infrastructure.db.database import Base


class DocumentORM(Base):
    __tablename__ = "documents"

    document_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(512))
    current_version_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    versions: Mapped[list[DocumentVersionORM]] = relationship(
        back_populates="document", order_by="DocumentVersionORM.created_at"
    )


class DocumentVersionORM(Base):
    __tablename__ = "document_versions"

    version_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id"), index=True
    )
    content_hash: Mapped[str] = mapped_column(
        String(64), index=True
    )  # 去重判定在服务层（ADR-008）
    status: Mapped[str] = mapped_column(String(16), index=True)
    file_path: Mapped[str] = mapped_column(String(512))
    mime_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    document: Mapped[DocumentORM] = relationship(back_populates="versions")


class ChatSessionORM(Base):
    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    memory_mode: Mapped[str] = mapped_column(String(16), default="summary")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    messages: Mapped[list[ChatMessageORM]] = relationship(
        back_populates="session", order_by="ChatMessageORM.created_at"
    )


class ChatMessageORM(Base):
    __tablename__ = "chat_messages"

    message_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    seq: Mapped[int] = mapped_column(
        Integer
    )  # 稳定插入次序（Repository 按会话计算，跨库可移植）
    session_id: Mapped[str] = mapped_column(
        ForeignKey("chat_sessions.session_id"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    tool_calls_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    session: Mapped[ChatSessionORM] = relationship(back_populates="messages")
