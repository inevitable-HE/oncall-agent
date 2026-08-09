"""领域模型：运维任务/步骤/审批/事件（业务库权威，G6）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OpsTaskStatus:
    CREATED = "created"
    PLANNING = "planning"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    REPLANNING = "replanning"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class OpsStepStatus:
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class OpsTaskEntity:
    task_id: str
    service: str
    alert_type: str
    severity: str
    description: str
    status: str = OpsTaskStatus.CREATED
    source: str = "manual"
    dry_run: bool = True
    plan: dict[str, Any] | None = None
    report: dict[str, Any] | None = None
    root_cause: str | None = None
    trace_id: str | None = None
    created_at: datetime = field(default_factory=_now)


@dataclass
class OpsStepEntity:
    step_id: str
    task_id: str
    plan_step_id: str
    tool_name: str
    input_json: dict[str, Any] | None = None
    output_summary: str | None = None
    risk_level: str = "low"
    status: str = OpsStepStatus.PENDING
    retry_count: int = 0
    duration_ms: int = 0
    evidence_id: str | None = None
    created_at: datetime = field(default_factory=_now)


@dataclass
class ApprovalEntity:
    approval_id: str
    task_id: str
    step_id: str
    pending_action: dict[str, Any]
    approver: str
    decision: str
    action_summary: str
    trace_id: str | None = None
    created_at: datetime = field(default_factory=_now)


@dataclass
class OpsEventEntity:
    event_id: int
    task_id: str
    event_type: str
    data: dict[str, Any]
    created_at: datetime = field(default_factory=_now)


@dataclass
class OutboxEntity:
    id: str
    recipient: str
    payload: dict[str, Any]
    status: str = "pending"
    created_at: datetime = field(default_factory=_now)
