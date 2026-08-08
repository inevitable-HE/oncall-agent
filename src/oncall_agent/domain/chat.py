"""领域模型：会话与消息（chat_messages 为业务事实源，ADR-015）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MemoryMode:
    WINDOW = "window"
    SUMMARY = "summary"


class MessageRole:
    USER = "user"
    ASSISTANT = "assistant"


@dataclass
class ChatSessionEntity:
    session_id: str
    memory_mode: str = MemoryMode.SUMMARY
    summary: str | None = None
    created_at: datetime = field(default_factory=_now)


@dataclass
class ChatMessageEntity:
    message_id: str
    session_id: str
    role: str
    content: str
    tool_calls_summary: str | None = None
    created_at: datetime = field(default_factory=_now)
