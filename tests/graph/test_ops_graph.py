"""M3 图路径测试：运维完成 / Replan / 审批恢复 / 上限（M3 Plan §12）。"""

from __future__ import annotations

import asyncio

import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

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
from oncall_agent.infrastructure.db.database import init_db, make_session_factory
from oncall_agent.infrastructure.db.ops_repository import OpsRepository
from oncall_agent.policy.engine import PolicyEngine
from oncall_agent.simulator.engine import IncidentSimulator
from oncall_agent.tools.ops_tools import OpsTools
from oncall_agent.tools.registry import ToolRegistry

INCIDENTS = __import__("pathlib").Path("data/incidents")


@pytest.fixture()
def env(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'g.db'}",
        checkpoint_path=str(tmp_path / "ck.db"),
        ops_dry_run=True,
        llm_provider="fake",
        embedding_provider="fake",
        reranker_enabled=False,
    )
    asyncio.run(init_db(settings.database_url))
    sf = make_session_factory(settings.database_url)
    sim = IncidentSimulator(INCIDENTS)
    return settings, sf, sim


def _build_approval_graph(settings, reg, scenario, store, checkpointer):
    return make_ops_graph(
        settings,
        reg,
        __import__(
            "oncall_agent.policy.engine", fromlist=["PolicyEngine"]
        ).PolicyEngine(settings, reg),
        StubPlanner(settings, scenario),
        StubEvaluator(settings, scenario),
        StubReplanner(),
        StubReporter(),
        store,
        checkpointer,
    )


def _run(settings, sf, sim, scenario_key, dry_run: bool, approve: bool = False) -> dict:
    scenario = sim.scenario_for(*scenario_key)
    alert = {
        "service": scenario.service,
        "alert_type": scenario.alert_type,
        "severity": scenario.severity,
        "description": scenario.description,
        "dry_run": dry_run,
    }
    reg = ToolRegistry()
    OpsTools(reg, sim)
    store = OpsStore(sf, OpsRepository())
    graph = make_ops_graph(
        settings,
        reg,
        PolicyEngine(settings, reg),
        StubPlanner(settings, scenario),
        StubEvaluator(settings, scenario),
        StubReplanner(),
        StubReporter(),
        store,
        None,
    )
    task = OpsTaskEntity(
        task_id="t1",
        service=alert["service"],
        alert_type=alert["alert_type"],
        severity=alert["severity"],
        description="",
        dry_run=dry_run,
    )
    asyncio.run(_seed(sf, task))
    state = {
        "task_id": "t1",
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
    }
    config = {"configurable": {"thread_id": "t1"}}
    result = asyncio.run(graph.ainvoke(state, config))
    if approve and result.get("status") == OpsTaskStatus.WAITING_APPROVAL:
        result = asyncio.run(
            graph.ainvoke(
                __import__("langgraph.types", fromlist=["Command"]).Command(
                    resume={"decision": "approved", "approver": "alice"}
                ),
                config,
            )
        )
    return result


async def _seed(sf, task: OpsTaskEntity) -> None:
    async with sf() as db:
        await OpsRepository().create_task(db, task)
        await db.commit()


def test_ops_complete_with_replan(env):
    settings, sf, sim = env
    r = _run(settings, sf, sim, ("payment-service", "high_error_rate"), dry_run=True)
    assert r["status"] == OpsTaskStatus.COMPLETED
    assert r["report"] and r["report"].get("evidence_ids"), "报告应含证据"
    assert r["replan_count"] == 1, "db pool 场景应触发一次 replan"


def test_ops_dry_run_no_approval(env):
    settings, sf, sim = env
    r = _run(settings, sf, sim, ("payment-service", "high_error_rate"), dry_run=True)
    assert r["status"] != OpsTaskStatus.WAITING_APPROVAL


def test_ops_approval_flow(env):
    settings, sf, sim = env
    scenario = sim.scenario_for("payment-service", "high_error_rate")
    alert = {
        "service": scenario.service,
        "alert_type": scenario.alert_type,
        "severity": scenario.severity,
        "description": "",
        "dry_run": False,
    }
    reg = ToolRegistry()
    OpsTools(reg, sim)
    store = OpsStore(sf, OpsRepository())
    asyncio.run(
        _seed(
            sf,
            OpsTaskEntity(
                task_id="t2",
                service=alert["service"],
                alert_type=alert["alert_type"],
                severity=alert["severity"],
                description="",
                dry_run=False,
            ),
        )
    )
    state = {
        "task_id": "t2",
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
    }
    config = {"configurable": {"thread_id": "t2"}}

    async def _task_status() -> str:
        async with sf() as db:
            task = await OpsRepository().get_task(db, "t2")
            return task.status

    from langgraph.types import Command

    async def _invoke(cmd=None) -> None:
        # 审批恢复必须真实 checkpoint（评审决策 3）
        async with AsyncSqliteSaver.from_conn_string(settings.checkpoint_path) as saver:
            graph = _build_approval_graph(settings, reg, scenario, store, saver)
            if cmd is None:
                await graph.ainvoke(state, config)
            else:
                await graph.ainvoke(cmd, config)

    asyncio.run(_invoke())
    # 挂起状态以业务库为准（G6；图状态 status 承载路由标签）
    assert asyncio.run(_task_status()) == OpsTaskStatus.WAITING_APPROVAL, "写操作应挂起"
    asyncio.run(_invoke(Command(resume={"decision": "approved", "approver": "alice"})))
    assert asyncio.run(_task_status()) == OpsTaskStatus.COMPLETED, "审批后应完成"


def test_ops_plan_invalid_fails(env):
    """计划无效（写工具未标记审批）→ 重试后失败路径。"""
    settings, sf, sim = env
    scenario = sim.scenario_for("inventory-service", "sync_failure")

    class BadPlanner:
        async def plan(self, alert, runbook_citations, available_tools):
            from oncall_agent.agents.ops.state import OpsPlan, OpsPlanStep

            return OpsPlan(
                objective="bad",
                steps=[
                    OpsPlanStep(
                        id="s1",
                        description="x",
                        tool_name="restart_service",
                        arguments={"service": alert["service"]},
                        requires_approval=False,
                    )
                ],
            )

    alert = {
        "service": scenario.service,
        "alert_type": scenario.alert_type,
        "severity": scenario.severity,
        "description": "",
        "dry_run": True,
    }
    reg = ToolRegistry()
    OpsTools(reg, sim)
    store = OpsStore(sf, OpsRepository())
    graph = make_ops_graph(
        settings,
        reg,
        PolicyEngine(settings, reg),
        BadPlanner(),
        StubEvaluator(settings, scenario),
        StubReplanner(),
        StubReporter(),
        store,
        None,
    )
    asyncio.run(
        _seed(
            sf,
            OpsTaskEntity(
                task_id="t3",
                service=alert["service"],
                alert_type=alert["alert_type"],
                severity=alert["severity"],
                description="",
                dry_run=True,
            ),
        )
    )
    state = {
        "task_id": "t3",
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
    }
    r = asyncio.run(graph.ainvoke(state, {"configurable": {"thread_id": "t3"}}))
    assert r["status"] == OpsTaskStatus.FAILED, "无效计划重试后应 failed"
