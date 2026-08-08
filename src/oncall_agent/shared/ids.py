"""ID 与时间工具。"""

from __future__ import annotations

import uuid


def new_id(prefix: str) -> str:
    """生成短前缀 ID：doc_/ver_/chk_/tr_。"""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def new_trace_id() -> str:
    return new_id("tr")
