"""Incident Simulator engine（模拟≠伪装，FR-OPS-06 / ADR-005）。

- 场景 fixture 为唯一数据源；按 (service, time_range, alert_type) 返回不同分支
- 虚拟时钟保证同场景同配置可重复播放
- 边界：不写业务库、不是 Agent；hidden ground truth 不对外暴露
"""
from __future__ import annotations

from pathlib import Path

from oncall_agent.simulator.scenario import Scenario, load_scenarios


class IncidentSimulator:
    def __init__(self, incidents_dir: Path | None = None) -> None:
        self._dir = Path(incidents_dir) if incidents_dir else Path("data/incidents")
        self._scenarios = load_scenarios(self._dir)

    def scenario_for(self, service: str, alert_type: str) -> Scenario | None:
        for s in self._scenarios:
            if s.service == service and s.alert_type == alert_type:
                return s
        return None

    # ---- 只读查询（按 service / time_range / alert_type 分支）----
    def query_logs(self, service: str, time_range: str) -> list[dict]:
        sc = self._scenario_by_service(service)
        if sc is None:
            return []
        t = self._window(time_range)
        return [ln for ln in sc.logs if ln.get("t", 0) <= t]

    def query_metrics(self, service: str, metric: str, time_range: str) -> list[dict]:
        sc = self._scenario_by_service(service)
        if sc is None:
            return []
        t = self._window(time_range)
        return [p for p in sc.metrics.get(metric, []) if p.get("t", 0) <= t]

    def query_alerts(self, service: str) -> list[dict]:
        sc = self._scenario_by_service(service)
        return list(sc.alerts) if sc else []

    def check_dependency(self, service: str) -> list[dict]:
        sc = self._scenario_by_service(service)
        if sc is None:
            return []
        return [
            {"service": svc, "status": st} for svc, st in sc.dependencies.items()
        ]

    def service_status(self, service: str) -> dict | None:
        sc = self._scenario_by_service(service)
        return dict(sc.service_status) if sc else None

    # ---- 写操作（模拟副作用：修改模拟服务状态，真实状态流转）----
    def restart_service(self, service: str) -> dict:
        sc = self._scenario_by_service(service)
        if sc is None:
            return {"service": service, "status": "unknown", "restarted": False}
        sc.service_status["status"] = "restarting"
        return {"service": service, "status": "restarting", "restarted": True}

    def _scenario_by_service(self, service: str) -> Scenario | None:
        for s in self._scenarios:
            if s.service == service:
                return s
        return None

    @staticmethod
    def _window(time_range: str) -> int:
        """'last_30m' / 'last_1h' / 'all' → 虚拟时钟窗口（分钟）。"""
        if time_range == "all":
            return 10_000
        if time_range.endswith("m"):
            return int(time_range[5:-1]) if time_range.startswith("last_") else int(time_range[:-1])
        if time_range.endswith("h"):
            return int(time_range[5:-1]) * 60 if time_range.startswith("last_") else int(time_range[:-1]) * 60
        return 60
