"""OpsTaskService（G7）：任务创建/后台执行/审批恢复/查询；业务库权威（G6）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from oncall_agent.agents.ops.graph import make_ops_graph
from oncall_agent.agents.ops.roles import (
    StubEvaluator,
    StubPlanner,
    StubReplanner,
    StubReporter,
)
from oncall_agent.agents.ops.store import OpsStore
from oncall_agent.config import Settings
from oncall_agent.domain.ops import OpsTaskEntity, OpsTaskStatus
from oncall_agent.infrastructure.db.ops_repository import OpsRepository
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.policy.engine import PolicyEngine
from oncall_agent.shared.errors import DocumentNotFoundError
from oncall_agent.shared.ids import new_id
from oncall_agent.simulator.engine import IncidentSimulator
from oncall_agent.tools.ops_tools import OpsTools
from oncall_agent.tools.registry import ToolRegistry


class TaskExecutor:
    """G7：asyncio 后台任务抽象（不引入 Celery/Kafka/Temporal）。"""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}

    def submit(self, task_id: str, coro) -> None:  # type: ignore[no-untyped-def]
        self._tasks[task_id] = asyncio.create_task(coro)


class OpsTaskService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        factory: ModelFactory,
        retrieval=None,
        executor: TaskExecutor | None = None,
    ) -> None:
        self._settings = settings
        self._sf = session_factory
        self._repo = OpsRepository()
        self._factory = factory
        self._retrieval = retrieval
        self._sim = IncidentSimulator(Path("data/incidents"))
        self._registry = ToolRegistry()
        OpsTools(self._registry, self._sim, retrieval)
        self._policy = PolicyEngine(settings, self._registry)
        self._executor = executor or TaskExecutor()
        self._mcp_registered = False

    # ---- 图构建（场景按任务注入；LLM 缺省用 Stub 角色）----
    def _build_graph(self, task_id: str, alert: dict, checkpointer):
        scenario = self._sim.scenario_for(alert["service"], alert["alert_type"])
        planner = StubPlanner(self._settings, scenario)
        evaluator = StubEvaluator(self._settings, scenario)
        replanner = StubReplanner()
        reporter = StubReporter()
        store = OpsStore(self._sf, self._repo)
        return make_ops_graph(
            self._settings,
            self._registry,
            self._policy,
            planner,
            evaluator,
            replanner,
            reporter,
            store,
            checkpointer,
        )

    async def create_task(self, payload: dict) -> OpsTaskEntity:
        task = OpsTaskEntity(
            task_id=new_id("task"),
            service=payload["service"],
            alert_type=payload["alert_type"],
            severity=payload.get("severity", "warning"),
            description=payload.get("description", ""),
            dry_run=payload.get("dry_run", True),
            source=payload.get("source", "manual"),
            trace_id=payload.get("trace_id"),
        )
        async with self._sf() as db:
            await self._repo.create_task(db, task)
            await db.commit()
        alert = {
            "service": task.service,
            "alert_type": task.alert_type,
            "severity": task.severity,
            "description": task.description,
            "dry_run": task.dry_run,
            "trace_id": task.trace_id,
        }
        await self._ensure_mcp()  # MCP 懒注册（失败降级不阻塞）
        self._executor.submit(task.task_id, self._run_graph(task.task_id, alert))
        return task

    async def _ensure_mcp(self) -> None:
        if self._mcp_registered:
            return
        from oncall_agent.tools.mcp_tools import register_mcp_tools

        names = await register_mcp_tools(self._registry, self._settings)
        self._mcp_registered = True
        if names:
            print(f"[mcp] 已注册: {names}")

    async def _run_graph(self, task_id: str, alert: dict) -> None:
        async with AsyncSqliteSaver.from_conn_string(
            self._settings.checkpoint_path
        ) as saver:
            graph = self._build_graph(task_id, alert, saver)
            await graph.ainvoke(
                {
                    "task_id": task_id,
                    "alert": alert,
                    "runbook_citations": [],
                    "plan": None,
                    "plan_step_index": 0,
                    "step_count": 0,
                    "replan_count": 0,
                    "plan_attempts": 0,
                    "step_results": [],
                    "evidence_ids": [],
                    "evidence_summaries": {},
                    "status": OpsTaskStatus.PLANNING,
                    "pending_action": None,
                    "pending_tool": None,
                    "final_answer": None,
                    "root_cause": None,
                    "recommendations": [],
                    "errors": [],
                    "report": None,
                },
                config={"configurable": {"thread_id": task_id}},
            )

    async def approve(self, task_id: str, approver: str, decision: str) -> dict:
        """审批（幂等）：仅 waiting_approval + pending 匹配可审批；恢复图执行（真实 checkpoint）。"""
        async with self._sf() as db:
            task = await self._repo.get_task(db, task_id)
            if task is None:
                raise DocumentNotFoundError(f"任务不存在: {task_id}")
            if task.status != OpsTaskStatus.WAITING_APPROVAL:
                raise DocumentNotFoundError(f"任务不在等待审批状态: {task.status}")
        if decision != "approved":
            raise DocumentNotFoundError("仅支持 decision=approved")
        alert = {
            "service": task.service,
            "alert_type": task.alert_type,
            "severity": task.severity,
            "description": task.description,
            "dry_run": task.dry_run,
            "trace_id": task.trace_id,
        }
        async with AsyncSqliteSaver.from_conn_string(
            self._settings.checkpoint_path
        ) as saver:
            graph = self._build_graph(task_id, alert, saver)
            await graph.ainvoke(
                Command(resume={"decision": "approved", "approver": approver}),
                config={"configurable": {"thread_id": task_id}},
            )
        async with self._sf() as db:
            task = await self._repo.get_task(db, task_id)
        return {"task_id": task_id, "status": task.status if task else "unknown"}

    async def get_task(self, task_id: str) -> OpsTaskEntity | None:
        async with self._sf() as db:
            return await self._repo.get_task(db, task_id)

    async def get_events(self, task_id: str, last_event_id: int) -> list:
        async with self._sf() as db:
            return await self._repo.list_events_after(db, task_id, last_event_id)
