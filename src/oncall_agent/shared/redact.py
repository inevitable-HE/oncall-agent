"""日志脱敏（NFR-05）：统一 redaction，防止密钥/敏感参数写入日志。"""

from __future__ import annotations

import re

_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),  # OpenAI/DeepSeek 风格 key
    re.compile(
        r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*[\"']?[A-Za-z0-9_\-\.]{6,}"
    ),
]


def redact_secrets(text: str) -> str:
    """把常见密钥形态替换为 ***（对日志/错误消息统一调用）。"""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("***REDACTED***", text)
    return text
