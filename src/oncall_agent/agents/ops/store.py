"""OpsStore：图节点对业务库/事件表的访问封装（G6：业务库权威；G7：事件双写）。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from oncall_agent.domain.evidence import EvidenceEntity
from oncall_agent.domain.ops import ApprovalEntity, OpsStepEntity
from oncall_agent.infrastructure.db.ops_repository import OpsRepository


class OpsStore:
    """图节点可用的持久化助手：事件立即落表（SSE 回放权威），任务/步骤/审批同步。"""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], repo: OpsRepository
    ) -> None:
        self._sf = session_factory
        self._repo = repo

    async def emit(self, task_id: str, event_type: str, data: dict) -> None:
        """G4 运维事件双写：表（权威回放源）——图状态不承担回放职责。"""
        async with self._sf() as db:
            await self._repo.add_event(db, task_id, event_type, data)
            await db.commit()

    async def set_task_status(self, task_id: str, status: str) -> None:
        async with self._sf() as db:
            await self._repo.set_status(db, task_id, status)
            await db.commit()

    async def set_task_plan(self, task_id: str, plan: dict) -> None:
        async with self._sf() as db:
            await self._repo.set_plan(db, task_id, plan)
            await db.commit()

    async def set_task_report(self, task_id: str, report: dict) -> None:
        async with self._sf() as db:
            await self._repo.set_report(db, task_id, report)
            await db.commit()

    async def add_step(self, step: OpsStepEntity) -> None:
        async with self._sf() as db:
            await self._repo.add_step(db, step)
            await db.commit()

    async def update_step(
        self,
        step_id: str,
        *,
        status: str,
        output_summary: str | None = None,
        duration_ms: int | None = None,
        evidence_id: str | None = None,
    ) -> None:
        async with self._sf() as db:
            await self._repo.update_step_result(
                db,
                step_id,
                status=status,
                output_summary=output_summary,
                duration_ms=duration_ms,
                evidence_id=evidence_id,
            )
            await db.commit()

    async def get_step_by_plan_key(
        self, task_id: str, plan_step_id: str
    ) -> OpsStepEntity | None:
        async with self._sf() as db:
            return await self._repo.get_step_by_plan_key(db, task_id, plan_step_id)

    async def add_evidence(self, ev: EvidenceEntity) -> None:
        async with self._sf() as db:
            await self._repo.add_evidence(db, ev)
            await db.commit()

    async def register_pending_approval(self, approval: ApprovalEntity) -> None:
        async with self._sf() as db:
            await self._repo.add_approval(db, approval)
            await self._repo.set_status(db, approval.task_id, "waiting_approval")
            await db.commit()

    async def get_pending_approval(
        self, task_id: str, step_id: str
    ) -> ApprovalEntity | None:
        async with self._sf() as db:
            return await self._repo.get_approval(db, task_id, step_id)

    async def finalize_approval(
        self, task_id: str, step_id: str, approver: str, decision: str
    ) -> None:
        async with self._sf() as db:
            row = await self._repo.get_approval(db, task_id, step_id)
            if row is not None:
                row.approver = approver
                row.decision = decision
            await db.commit()
