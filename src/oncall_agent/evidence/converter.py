"""工具结果 → Evidence 转换（ADR-010：报告结论只能基于 Evidence）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from oncall_agent.domain.evidence import EvidenceEntity
from oncall_agent.tools.schemas import ToolResult
from oncall_agent.shared.ids import new_id

_KIND_BY_TOOL = {
    "query_logs": "log",
    "query_metrics": "metric",
    "query_alerts": "alert",
    "check_dependency": "dependency",
    "query_runbook": "document",
    "query_knowledge_base": "document",
    "get_service_status": "tool",
    "restart_service": "tool",
    "send_notification": "tool",
    "calculate": "tool",
    "lookup_service_owner": "tool",
}


def tool_result_to_evidence(result: ToolResult, *, observed_at: datetime | None = None) -> EvidenceEntity:
    """ToolResult → EvidenceEntity（摘要截断，全文不塞入状态）。"""
    payload = result.data or {}
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return EvidenceEntity(
        evidence_id=new_id("ev"),
        kind=_KIND_BY_TOOL.get(result.tool_name, "tool"),  # type: ignore[arg-type]
        source=result.tool_name,
        summary=json.dumps(payload, ensure_ascii=False)[:500],
        observed_at=observed_at or datetime.now(timezone.utc),
        collected_at=datetime.now(timezone.utc),
        content_digest=digest,
        raw_ref=result.tool_name,
    )
