"""证据模型（ADR-010：报告结论只能基于 Evidence；设计 §8.6）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class EvidenceEntity:
    evidence_id: str
    kind: Literal["document", "log", "metric", "alert", "dependency", "tool"]
    source: str
    summary: str
    collected_at: datetime = field(default_factory=_now)
    observed_at: datetime | None = None
    freshness_seconds: int | None = None
    content_digest: str = ""
    raw_ref: str | None = None
    sensitivity: Literal["public", "internal", "restricted"] = "internal"
