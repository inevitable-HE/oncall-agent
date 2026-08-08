"""领域模型：文档与版本（ADR-016：document_id 稳定、版本承载内容）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime


def _now() -> datetime:
    return datetime.now(UTC)


class DocumentVersionStatus:
    PROCESSING = "processing"
    READY = "ready"
    SUPERSEDED = "superseded"
    FAILED = "failed"

    ALLOWED_TRANSITIONS: dict[str, set[str]] = {  # noqa: RUF012 — 只读常量
        PROCESSING: {READY, FAILED},
        READY: {SUPERSEDED},
        SUPERSEDED: set(),
        FAILED: set(),
    }


@dataclass
class DocumentEntity:
    document_id: str
    knowledge_base_id: str
    title: str
    current_version_id: str | None = None
    created_at: datetime = field(default_factory=_now)


@dataclass
class DocumentVersionEntity:
    version_id: str
    document_id: str
    content_hash: str
    status: str
    file_path: str
    mime_type: str
    size_bytes: int
    chunk_count: int = 0
    error: str | None = None
    created_at: datetime = field(default_factory=_now)


def validate_transition(current: str, target: str) -> None:
    """版本状态机：非法流转直接拒绝（确定性代码，ADR-008）。"""
    if target not in DocumentVersionStatus.ALLOWED_TRANSITIONS.get(current, set()):
        raise ValueError(f"非法状态流转: {current} -> {target}")
