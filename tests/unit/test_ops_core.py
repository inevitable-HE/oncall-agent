"""M3 单元测试：PolicyEngine / Plan 校验 / 场景隔离 / Evidence 转换（M3 Plan §12）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from oncall_agent.agents.ops.graph import validate_plan_deterministic
from oncall_agent.agents.ops.state import OpsPlan, OpsPlanStep
from oncall_agent.config import Settings
from oncall_agent.evidence.converter import tool_result_to_evidence
from oncall_agent.policy.engine import PolicyEngine
from oncall_agent.simulator.engine import IncidentSimulator
from oncall_agent.tools.ops_tools import OpsTools
from oncall_agent.tools.registry import ToolRegistry
from oncall_agent.tools.schemas import ToolResult

INCIDENTS = Path("data/incidents")


def _registry() -> ToolRegistry:
    reg = ToolRegistry()
    OpsTools(reg, IncidentSimulator(INCIDENTS))
    return reg


def test_policy_default_deny_and_rules() -> None:
    pe = PolicyEngine(Settings(), _registry())
    assert (
        pe.decide("no_such_tool", {}, dry_run=True).reason_code == "DENY_UNKNOWN_TOOL"
    )
    assert (
        pe.decide(
            "query_logs", {"service": "payment-service"}, dry_run=True
        ).effective_mode
        == "read"
    )
    d = pe.decide("restart_service", {"service": "payment-service"}, dry_run=True)
    assert d.effective_mode == "dry_run" and not d.requires_approval
    d2 = pe.decide("restart_service", {"service": "payment-service"}, dry_run=False)
    assert d2.requires_approval and d2.effective_mode == "execute"
    assert (
        pe.decide("query_logs", {"service": "evil-service"}, dry_run=False).reason_code
        == "DENY_SERVICE_NOT_ALLOWED"
    )


def test_validate_plan_write_requires_approval() -> None:
    reg = _registry()
    bad = OpsPlan(
        objective="t",
        steps=[
            OpsPlanStep(
                id="s1",
                description="x",
                tool_name="restart_service",
                arguments={"service": "payment-service"},
                requires_approval=False,
            )
        ],
    )
    errors = validate_plan_deterministic(bad, reg, Settings())
    assert any("写工具必须标记审批" in e for e in errors)

    unknown = OpsPlan(
        objective="t",
        steps=[OpsPlanStep(id="s1", description="x", tool_name="nope", arguments={})],
    )
    errors2 = validate_plan_deterministic(unknown, reg, Settings())
    assert any("工具不存在" in e for e in errors2)


def test_scenario_isolation_by_alert_type() -> None:
    sim = IncidentSimulator(INCIDENTS)
    # 同一 service 不同 alert_type → 不同数据分支（场景隔离）
    db_pool = sim.query_metrics(
        "payment-service", "db_pool_active", "last_1h", "high_error_rate"
    )
    timeout = sim.query_metrics(
        "payment-service", "db_pool_active", "last_1h", "downstream_timeout"
    )
    assert db_pool and db_pool[-1]["v"] == 100, "db pool 场景应有数据"
    assert timeout == [], "timeout 场景不应有 db_pool 数据（隔离）"
    logs_a = sim.query_logs("payment-service", "last_1h", "high_error_rate")
    logs_b = sim.query_logs("payment-service", "last_1h", "downstream_timeout")
    assert logs_a[0]["message"] != logs_b[0]["message"]


def test_tool_result_to_evidence() -> None:
    tr = ToolResult(
        tool_name="query_metrics",
        status="success",
        data={"metric": "db_pool_active", "points": [{"t": 0, "v": 1}], "count": 1},
    )
    ev = tool_result_to_evidence(tr)
    assert ev.kind == "metric" and ev.content_digest and ev.summary


def test_ops_tools_branching_via_registry() -> None:
    reg = _registry()
    r1 = asyncio.run(
        reg.validate_and_invoke(
            "query_logs",
            {
                "service": "payment-service",
                "alert_type": "high_error_rate",
                "time_range": "last_1h",
            },
        )
    )
    r2 = asyncio.run(
        reg.validate_and_invoke(
            "query_logs",
            {
                "service": "payment-service",
                "alert_type": "downstream_timeout",
                "time_range": "last_1h",
            },
        )
    )
    assert r1.status == "success" and r2.status == "success"
    assert r1.data["logs"][0]["message"] != r2.data["logs"][0]["message"]
