"""故障场景定义（FR-OPS-06）：版本化 fixture + ground truth；隐藏集不向 Agent 暴露 GT。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Scenario:
    id: str
    service: str
    alert_type: str
    severity: str
    description: str
    timeline: list[dict] = field(default_factory=list)
    logs: list[dict] = field(default_factory=list)
    metrics: dict[str, list[dict]] = field(default_factory=dict)
    alerts: list[dict] = field(default_factory=list)
    dependencies: dict[str, str] = field(default_factory=dict)
    service_status: dict = field(default_factory=dict)
    ground_truth: dict = field(default_factory=dict)
    expected: dict = field(default_factory=dict)

    @classmethod
    def from_file(cls, path: Path) -> "Scenario":
        raw = json.loads(path.read_text(encoding="utf-8"))
        alert = raw["alert"]
        return cls(
            id=raw["id"],
            service=alert["service"],
            alert_type=alert["type"],
            severity=alert.get("severity", "critical"),
            description=alert.get("description", ""),
            timeline=raw.get("timeline", []),
            logs=raw.get("logs", []),
            metrics=raw.get("metrics", {}),
            alerts=raw.get("alerts", []),
            dependencies=raw.get("dependencies", {}),
            service_status=raw.get("service_status", {}),
            ground_truth=raw.get("ground_truth", {}),
            expected=raw.get("expected", {}),
        )


def load_scenarios(incidents_dir: Path) -> list[Scenario]:
    scenarios: list[Scenario] = []
    for sub in ("public", "hidden"):
        d = incidents_dir / sub
        if not d.exists():
            continue
        for f in sorted(d.glob("*.json")):
            scenarios.append(Scenario.from_file(f))
    return scenarios
