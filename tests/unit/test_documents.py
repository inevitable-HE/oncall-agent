"""U-05 / U-06：幂等判定与版本状态机（Spec 001 §8.1）。"""

from __future__ import annotations

import pytest

from oncall_agent.domain.documents import (
    DocumentVersionStatus,
    validate_transition,
)


def test_status_machine_legal() -> None:
    validate_transition(DocumentVersionStatus.PROCESSING, DocumentVersionStatus.READY)
    validate_transition(DocumentVersionStatus.PROCESSING, DocumentVersionStatus.FAILED)
    validate_transition(DocumentVersionStatus.READY, DocumentVersionStatus.SUPERSEDED)


def test_status_machine_illegal() -> None:
    with pytest.raises(ValueError):
        validate_transition(
            DocumentVersionStatus.READY, DocumentVersionStatus.PROCESSING
        )
    with pytest.raises(ValueError):
        validate_transition(
            DocumentVersionStatus.SUPERSEDED, DocumentVersionStatus.READY
        )
    with pytest.raises(ValueError):
        validate_transition(DocumentVersionStatus.FAILED, DocumentVersionStatus.READY)


def test_hash_sha256_deterministic() -> None:
    import hashlib

    h1 = hashlib.sha256(b"same content").hexdigest()
    h2 = hashlib.sha256(b"same content").hexdigest()
    assert h1 == h2  # 幂等判定的基础
