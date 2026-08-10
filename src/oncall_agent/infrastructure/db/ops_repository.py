"""OpsRepository：运维业务状态权威持久化（G6 / ADR-015）。"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from oncall_agent.domain.evidence import EvidenceEntity
from oncall_agent.domain.ops import (
    ApprovalEntity,
    OpsEventEntity,
    OpsStepEntity,
    OpsTaskEntity,
    OutboxEntity,
)
from oncall_agent.infrastructure.db.models import (
    ApprovalORM,
    EvidenceORM,
    OpsEventORM,
    OpsStepORM,
    OpsTaskORM,
    OutboxORM,
)


class OpsRepository:
    # ---- OpsTask ----
    async def create_task(self, db: AsyncSession, task: OpsTaskEntity) -> None:
        db.add(
            OpsTaskORM(
                task_id=task.task_id,
                source=task.source,
                service=task.service,
                alert_type=task.alert_type,
                severity=task.severity,
                description=task.description,
                status=task.status,
                dry_run=task.dry_run,
                plan=json.dumps(task.plan) if task.plan else None,
                report=json.dumps(task.report) if task.report else None,
                root_cause=task.root_cause,
                trace_id=task.trace_id,
            )
        )

    async def get_task(self, db: AsyncSession, task_id: str) -> OpsTaskEntity | None:
        row = await db.get(OpsTaskORM, task_id)
        if row is None:
            return None
        return OpsTaskEntity(
            task_id=row.task_id,
            source=row.source,
            service=row.service,
            alert_type=row.alert_type,
            severity=row.severity,
            description=row.description,
            status=row.status,
            dry_run=row.dry_run,
            plan=json.loads(row.plan) if row.plan else None,
            report=json.loads(row.report) if row.report else None,
            root_cause=row.root_cause,
            trace_id=row.trace_id,
            created_at=row.created_at,
        )

    async def set_status(self, db: AsyncSession, task_id: str, status: str) -> None:
        row = await db.get(OpsTaskORM, task_id)
        if row is None:
            raise ValueError(f"task 不存在: {task_id}")
        row.status = status

    async def set_plan(self, db: AsyncSession, task_id: str, plan: dict) -> None:
        row = await db.get(OpsTaskORM, task_id)
        if row is None:
            raise ValueError(f"task 不存在: {task_id}")
        row.plan = json.dumps(plan, ensure_ascii=False)

    async def set_report(self, db: AsyncSession, task_id: str, report: dict) -> None:
        row = await db.get(OpsTaskORM, task_id)
        if row is None:
            raise ValueError(f"task 不存在: {task_id}")
        row.report = json.dumps(report, ensure_ascii=False)

    # ---- OpsStep（幂等键 = (task_id, plan_step_id)）----
    async def add_step(self, db: AsyncSession, step: OpsStepEntity) -> None:
        db.add(
            OpsStepORM(
                step_id=step.step_id,
                task_id=step.task_id,
                plan_step_id=step.plan_step_id,
                tool_name=step.tool_name,
                input_json=json.dumps(step.input_json) if step.input_json else None,
                output_summary=step.output_summary,
                risk_level=step.risk_level,
                status=step.status,
                retry_count=step.retry_count,
                duration_ms=step.duration_ms,
                evidence_id=step.evidence_id,
            )
        )

    async def update_step_result(
        self,
        db: AsyncSession,
        step_id: str,
        *,
        status: str,
        output_summary: str | None = None,
        duration_ms: int | None = None,
        evidence_id: str | None = None,
        retry_count: int | None = None,
    ) -> None:
        row = await db.get(OpsStepORM, step_id)
        if row is None:
            raise ValueError(f"step 不存在: {step_id}")
        row.status = status
        if output_summary is not None:
            row.output_summary = output_summary
        if duration_ms is not None:
            row.duration_ms = duration_ms
        if evidence_id is not None:
            row.evidence_id = evidence_id
        if retry_count is not None:
            row.retry_count = retry_count

    async def get_step_by_plan_key(
        self, db: AsyncSession, task_id: str, plan_step_id: str
    ) -> OpsStepEntity | None:
        """幂等键查询：同 (task_id, plan_step_id) 已执行 → 防 resume 重复副作用。"""
        stmt = (
            select(OpsStepORM)
            .where(
                OpsStepORM.task_id == task_id, OpsStepORM.plan_step_id == plan_step_id
            )
            .limit(1)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return OpsStepEntity(
            step_id=row.step_id,
            task_id=row.task_id,
            plan_step_id=row.plan_step_id,
            tool_name=row.tool_name,
            input_json=json.loads(row.input_json) if row.input_json else None,
            output_summary=row.output_summary,
            risk_level=row.risk_level,
            status=row.status,
            retry_count=row.retry_count,
            duration_ms=row.duration_ms,
            evidence_id=row.evidence_id,
        )

    async def list_steps(self, db: AsyncSession, task_id: str) -> list[OpsStepEntity]:
        stmt = (
            select(OpsStepORM)
            .where(OpsStepORM.task_id == task_id)
            .order_by(OpsStepORM.created_at)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [
            OpsStepEntity(
                step_id=r.step_id,
                task_id=r.task_id,
                plan_step_id=r.plan_step_id,
                tool_name=r.tool_name,
                input_json=json.loads(r.input_json) if r.input_json else None,
                output_summary=r.output_summary,
                risk_level=r.risk_level,
                status=r.status,
                retry_count=r.retry_count,
                duration_ms=r.duration_ms,
                evidence_id=r.evidence_id,
            )
            for r in rows
        ]

    # ---- Approval ----
    async def add_approval(self, db: AsyncSession, approval: ApprovalEntity) -> None:
        db.add(
            ApprovalORM(
                approval_id=approval.approval_id,
                task_id=approval.task_id,
                step_id=approval.step_id,
                pending_action=json.dumps(approval.pending_action, ensure_ascii=False),
                approver=approval.approver,
                decision=approval.decision,
                action_summary=approval.action_summary,
                trace_id=approval.trace_id,
            )
        )

    async def get_approval(
        self, db: AsyncSession, task_id: str, step_id: str
    ) -> ApprovalEntity | None:
        stmt = (
            select(ApprovalORM)
            .where(ApprovalORM.task_id == task_id, ApprovalORM.step_id == step_id)
            .limit(1)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return ApprovalEntity(
            approval_id=row.approval_id,
            task_id=row.task_id,
            step_id=row.step_id,
            pending_action=json.loads(row.pending_action),
            approver=row.approver,
            decision=row.decision,
            action_summary=row.action_summary,
            trace_id=row.trace_id,
        )

    # ---- Evidence ----
    async def add_evidence(self, db: AsyncSession, ev: EvidenceEntity) -> None:
        db.add(
            EvidenceORM(
                evidence_id=ev.evidence_id,
                kind=ev.kind,
                source=ev.source,
                summary=ev.summary,
                observed_at=ev.observed_at,
                collected_at=ev.collected_at,
                freshness_seconds=ev.freshness_seconds,
                content_digest=ev.content_digest,
                raw_ref=ev.raw_ref,
                sensitivity=ev.sensitivity,
            )
        )

    async def get_evidence(
        self, db: AsyncSession, evidence_id: str
    ) -> EvidenceEntity | None:
        row = await db.get(EvidenceORM, evidence_id)
        if row is None:
            return None
        return EvidenceEntity(
            evidence_id=row.evidence_id,
            kind=row.kind,  # type: ignore[arg-type]
            source=row.source,
            summary=row.summary,
            observed_at=row.observed_at,
            collected_at=row.collected_at,
            freshness_seconds=row.freshness_seconds,
            content_digest=row.content_digest,
            raw_ref=row.raw_ref,
            sensitivity=row.sensitivity,  # type: ignore[arg-type]
        )

    # ---- Events（SSE 回放权威，G7）----
    async def add_event(
        self, db: AsyncSession, task_id: str, event_type: str, data: dict
    ) -> int:
        row = OpsEventORM(
            task_id=task_id,
            event_type=event_type,
            data=json.dumps(data, ensure_ascii=False),
        )
        db.add(row)
        await db.flush()
        return row.event_id

    async def list_events_after(
        self, db: AsyncSession, task_id: str, last_event_id: int
    ) -> list[OpsEventEntity]:
        stmt = (
            select(OpsEventORM)
            .where(OpsEventORM.task_id == task_id, OpsEventORM.event_id > last_event_id)
            .order_by(OpsEventORM.event_id)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [
            OpsEventEntity(
                event_id=r.event_id,
                task_id=r.task_id,
                event_type=r.event_type,
                data=json.loads(r.data),
                created_at=r.created_at,
            )
            for r in rows
        ]

    # ---- Outbox ----
    async def add_outbox(self, db: AsyncSession, msg: OutboxEntity) -> None:
        db.add(
            OutboxORM(
                id=msg.id,
                recipient=msg.recipient,
                payload=json.dumps(msg.payload, ensure_ascii=False),
                status=msg.status,
            )
        )

    async def list_outbox(
        self, db: AsyncSession, status: str = "pending"
    ) -> list[OutboxEntity]:
        stmt = select(OutboxORM).where(OutboxORM.status == status)
        rows = (await db.execute(stmt)).scalars().all()
        return [
            OutboxEntity(
                id=r.id,
                recipient=r.recipient,
                payload=json.loads(r.payload),
                status=r.status,
            )
            for r in rows
        ]
