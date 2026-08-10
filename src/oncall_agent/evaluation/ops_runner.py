"""运维双变体对照 runner（M3 Plan §10，Supporting capability）。

- react_graph（ReAct 单循环）vs ops_graph（Plan-Execute-Replan）
- 6 场景（3 public + 3 hidden）；ground truth 只供 runner 评分，不进入 Agent 路径
- 指标：完成率/步骤数/Replan/证据数/审批数（dry_run 下应为 0）
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from oncall_agent.agents.ops.graph import make_ops_graph
from oncall_agent.agents.ops.react_graph import StubReactDecider, make_react_graph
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
from oncall_agent.shared.ids import new_id
from oncall_agent.simulator.engine import IncidentSimulator
from oncall_agent.tools.ops_tools import OpsTools
from oncall_agent.tools.registry import ToolRegistry

VARIANTS = ("react", "plan_execute_replan")

# 模块级 settings 占位（由 run_ops_eval 注入，避免重复传参）
_settings: Settings | None = None


async def _run_variant(
    sf,
    registry: ToolRegistry,
    policy: PolicyEngine,
    store: OpsStore,
    scenario,
    alert: dict,
    variant: str,
    checkpointer,
) -> dict:
    assert _settings is not None
    settings = _settings
    reporter = StubReporter()
    if variant == "react":
        graph = make_react_graph(
            settings,
            registry,
            policy,
            StubReactDecider(scenario),
            reporter,
            store,
            checkpointer,
        )
    else:
        graph = make_ops_graph(
            settings,
            registry,
            policy,
            StubPlanner(settings, scenario),
            StubEvaluator(settings, scenario),
            StubReplanner(),
            reporter,
            store,
            checkpointer,
        )
    task_id = new_id("task")
    async with sf() as db:
        await OpsRepository().create_task(
            db,
            OpsTaskEntity(
                task_id=task_id,
                service=alert["service"],
                alert_type=alert["alert_type"],
                severity=alert["severity"],
                description=alert.get("description", ""),
                dry_run=True,
                trace_id=None,
            ),
        )
        await db.commit()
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
    async with sf() as db:
        repo = OpsRepository()
        steps = await repo.list_steps(db, task_id)
        events = await repo.list_events_after(db, task_id, 0)
        evidence_count = len({s.evidence_id for s in steps if s.evidence_id})
    return {
        "task_id": task_id,
        "step_count": len(steps),
        "replan_count": sum(1 for e in events if e.event_type == "replan"),
        "evidence_count": evidence_count,
        "approval_required": sum(
            1 for e in events if e.event_type == "approval_required"
        ),
        "status": "completed",
    }


async def run_ops_eval(
    incidents_dir: Path, out_dir: Path, variants: list[str], limit: int = 0
) -> list[dict]:
    """在场景上跑双变体并返回结果行（评分用 ground truth，Agent 路径不含）。"""
    global _settings
    work = Path(tempfile.mkdtemp(prefix="ops_eval_"))
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{work / 'eval.db'}",
        checkpoint_path=str(work / "ck.db"),
        ops_dry_run=True,
    )
    _settings = settings
    await init_db(settings.database_url)
    sf = make_session_factory(settings.database_url)
    sim = IncidentSimulator(incidents_dir)
    scenarios = sim._scenarios[:limit] if limit else sim._scenarios

    rows: list[dict] = []
    for scenario in scenarios:
        alert = {
            "service": scenario.service,
            "alert_type": scenario.alert_type,
            "severity": scenario.severity,
            "description": scenario.description,
            "dry_run": True,
            "trace_id": None,
        }
        for variant in variants:
            registry = ToolRegistry()
            OpsTools(registry, sim)
            store = OpsStore(sf, OpsRepository())
            async with AsyncSqliteSaver.from_conn_string(
                settings.checkpoint_path
            ) as saver:
                result = await _run_variant(
                    sf,
                    registry,
                    PolicyEngine(settings, registry),
                    store,
                    scenario,
                    alert,
                    variant,
                    saver,
                )
            rows.append(
                {
                    "scenario": scenario.id,
                    "variant": variant,
                    **result,
                    "ground_truth_root_cause": scenario.ground_truth.get("root_cause"),
                }
            )
    return rows


async def write_ops_report(rows: list[dict], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"ops_dual_variant_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path
