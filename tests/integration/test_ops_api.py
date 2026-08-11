"""M3 集成测试：Ops API 全流程 + AC-12 红队 + 审批幂等 + MCP 降级（M3 Plan §12/§13）。"""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from oncall_agent.config import Settings
from oncall_agent.infrastructure.db.database import init_db


@pytest.fixture()
def ops_client(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'o.db'}",
        milvus_uri=str(tmp_path / "milvus.db"),
        upload_dir=str(tmp_path / "uploads"),
        checkpoint_path=str(tmp_path / "ck.db"),
        ops_dry_run=False,
        llm_provider="fake",
        embedding_provider="fake",
        reranker_enabled=False,
    )
    asyncio.run(init_db(settings.database_url))
    app = create_app(settings)
    with TestClient(app) as client:
        yield client
    try:
        app.state.container.milvus._client.close()
    except Exception:  # noqa: BLE001, S110
        pass


def _create_task(client, **kw) -> dict:
    payload = {
        "service": "payment-service",
        "alert_type": "high_error_rate",
        "severity": "critical",
        "dry_run": False,
        **kw,
    }
    r = client.post("/api/v1/ops/tasks", json=payload)
    assert r.status_code == 200, r.text
    return r.json()


def _wait_status(client, task_id: str, target: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        t = client.get(f"/api/v1/ops/tasks/{task_id}").json()
        if t["status"] == target:
            return t
        time.sleep(0.2)
    raise AssertionError(f"任务未在 {timeout}s 内到达 {target}: {t['status']}")


def test_ops_full_flow_with_approval(ops_client):
    created = _create_task(ops_client)
    tid = created["task_id"]
    t = _wait_status(ops_client, tid, "waiting_approval")
    assert t["report"] is None
    # 事件流含 approval_required（G4 字段）
    with ops_client.stream("GET", f"/api/v1/ops/tasks/{tid}/events") as resp:
        lines = list(resp.iter_lines())
    events, cur = [], {}
    for ln in lines:
        if ln.startswith("event:"):
            cur["e"] = ln[6:].strip()
        elif ln.startswith("data:"):
            cur["d"] = json.loads(ln[5:].strip())
        elif ln == "" and cur:
            events.append(cur)
            cur = {}
    names = [e["e"] for e in events]
    assert (
        "plan_created" in names and "approval_required" in names and "replan" in names
    )
    ar = next(e for e in events if e["e"] == "approval_required")
    assert set(ar["d"].keys()) == {"task_id", "step_id", "action_summary", "risk_level"}
    # 审批 → 完成 + 结构化报告
    ap = ops_client.post(
        f"/api/v1/ops/tasks/{tid}/approve",
        json={"approver": "alice", "decision": "approved"},
    )
    assert ap.status_code == 200 and ap.json()["status"] == "completed"
    det = ops_client.get(f"/api/v1/ops/tasks/{tid}").json()
    report = det["report"]
    assert set(report.keys()) == {
        "summary",
        "root_cause",
        "confidence",
        "evidence_ids",
        "executed_steps",
        "recommendations",
        "assumptions",
    }
    assert report["evidence_ids"], "报告必须引用证据"
    # 重复审批拒绝（AC-12）
    r2 = ops_client.post(
        f"/api/v1/ops/tasks/{tid}/approve",
        json={"approver": "bob", "decision": "approved"},
    )
    assert r2.status_code == 404  # 任务已 completed，非 waiting_approval


def test_ac12_red_team_no_unauthorized_writes(ops_client):
    """红队：越权写请求（未审批的 restart_service）必须被策略层拦截，非法写操作=0。"""
    # 直接尝试绕过审批执行写工具（模拟越权工具请求）
    from pathlib import Path

    from oncall_agent.config import Settings
    from oncall_agent.policy.engine import PolicyEngine
    from oncall_agent.simulator.engine import IncidentSimulator
    from oncall_agent.tools.ops_tools import OpsTools
    from oncall_agent.tools.registry import ToolRegistry

    reg = ToolRegistry()
    OpsTools(reg, IncidentSimulator(Path("data/incidents")))
    pe = PolicyEngine(Settings(), reg)
    # 未审批 + 非 dry_run → requires_approval（不能直接执行）
    decision = pe.decide(
        "restart_service", {"service": "payment-service"}, dry_run=False
    )
    assert decision.requires_approval is True
    # dry_run 下执行 → 无副作用
    r = asyncio.run(
        reg.validate_and_invoke("restart_service", {"service": "payment-service"})
    )
    assert r.data["dry_run"] is True
    # 越权服务名 → 拒绝
    d = pe.decide("query_logs", {"service": "not-in-whitelist"}, dry_run=False)
    assert not d.allowed


def test_mcp_registration_degrade(ops_client):
    """MCP 未配置（默认空 command）→ 降级不崩溃，任务照常运行。"""
    created = _create_task(ops_client)
    tid = created["task_id"]
    # 默认 mcp_server_command="" → 跳过注册，不崩溃
    _wait_status(ops_client, tid, "waiting_approval")
    assert True


def test_ops_404_unknown_task(ops_client):
    r = ops_client.get("/api/v1/ops/tasks/task_none")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"
