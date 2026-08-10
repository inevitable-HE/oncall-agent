"""运维工具集（FR-OPS-02）：注册进共享 ToolRegistry；Simulator 为确定性数据源。

- 写工具 restart_service/send_notification：dry_run 标志由 PolicyEngine effective_mode
  注入（executor 确定性传入，模型不能自设），保证 dry-run 不产生副作用
"""

from __future__ import annotations

from typing import cast

from pydantic import BaseModel, Field

from oncall_agent.application.retrieval_service import RetrievalService
from oncall_agent.simulator.engine import IncidentSimulator
from oncall_agent.tools.chat_tools import KnowledgeTool
from oncall_agent.tools.registry import ToolRegistry
from oncall_agent.tools.schemas import ToolMetadata, ToolResult


class ServiceQueryInput(BaseModel):
    service: str = Field(min_length=1, max_length=64)
    alert_type: str = Field(default="", max_length=64)


class LogsQueryInput(BaseModel):
    service: str = Field(min_length=1, max_length=64)
    time_range: str = Field(default="last_1h", pattern=r"^(last_\d+[mh]|all)$")
    alert_type: str = Field(default="", max_length=64)


class MetricsQueryInput(BaseModel):
    service: str = Field(min_length=1, max_length=64)
    metric: str = Field(min_length=1, max_length=64)
    time_range: str = Field(default="last_1h", pattern=r"^(last_\d+[mh]|all)$")
    alert_type: str = Field(default="", max_length=64)


class RestartInput(BaseModel):
    service: str = Field(min_length=1, max_length=64)
    dry_run: bool = Field(default=True)  # 由 PolicyEngine 注入，模型不可自设


class NotificationInput(BaseModel):
    recipient: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=500)
    dry_run: bool = Field(default=True)


class QueryLogsTool:
    args_schema = LogsQueryInput

    def __init__(self, sim: IncidentSimulator) -> None:
        self._sim = sim

    async def __call__(self, args: BaseModel) -> ToolResult:
        inp = cast(LogsQueryInput, args)
        rows = self._sim.query_logs(inp.service, inp.time_range, inp.alert_type)
        return ToolResult(
            tool_name="query_logs",
            status="success",
            data={"logs": rows, "count": len(rows)},
        )


class QueryMetricsTool:
    args_schema = MetricsQueryInput

    def __init__(self, sim: IncidentSimulator) -> None:
        self._sim = sim

    async def __call__(self, args: BaseModel) -> ToolResult:
        inp = cast(MetricsQueryInput, args)
        rows = self._sim.query_metrics(
            inp.service, inp.metric, inp.time_range, inp.alert_type
        )
        return ToolResult(
            tool_name="query_metrics",
            status="success",
            data={"metric": inp.metric, "points": rows, "count": len(rows)},
        )


class QueryAlertsTool:
    args_schema = ServiceQueryInput

    def __init__(self, sim: IncidentSimulator) -> None:
        self._sim = sim

    async def __call__(self, args: BaseModel) -> ToolResult:
        inp = cast(ServiceQueryInput, args)
        rows = self._sim.query_alerts(inp.service, inp.alert_type)
        return ToolResult(
            tool_name="query_alerts",
            status="success",
            data={"alerts": rows, "count": len(rows)},
        )


class CheckDependencyTool:
    args_schema = ServiceQueryInput

    def __init__(self, sim: IncidentSimulator) -> None:
        self._sim = sim

    async def __call__(self, args: BaseModel) -> ToolResult:
        inp = cast(ServiceQueryInput, args)
        rows = self._sim.check_dependency(inp.service, inp.alert_type)
        return ToolResult(
            tool_name="check_dependency", status="success", data={"dependencies": rows}
        )


class RestartServiceTool:
    """写工具：dry_run 由 PolicyEngine 注入（executor 确定性传入）。"""

    args_schema = RestartInput

    def __init__(self, sim: IncidentSimulator) -> None:
        self._sim = sim

    async def __call__(self, args: BaseModel) -> ToolResult:
        inp = cast(RestartInput, args)
        if inp.dry_run:
            return ToolResult(
                tool_name="restart_service",
                status="success",
                data={
                    "service": inp.service,
                    "action": "restart_service",
                    "dry_run": True,
                    "would_execute": True,
                },
            )
        result = self._sim.restart_service(inp.service)
        return ToolResult(
            tool_name="restart_service",
            status="success",
            data={**result, "dry_run": False},
        )


class SendNotificationTool:
    """写工具：dry_run 由 PolicyEngine 注入；非 dry-run 产生 outbox 内容（由 executor 落库）。"""

    args_schema = NotificationInput

    async def __call__(self, args: BaseModel) -> ToolResult:
        inp = cast(NotificationInput, args)
        if inp.dry_run:
            return ToolResult(
                tool_name="send_notification",
                status="success",
                data={
                    "recipient": inp.recipient,
                    "dry_run": True,
                    "would_send": inp.message[:80],
                },
            )
        return ToolResult(
            tool_name="send_notification",
            status="success",
            data={
                "recipient": inp.recipient,
                "message": inp.message[:80],
                "dry_run": False,
            },
        )


class OpsTools:
    """运维工具工厂：注册全部运维工具到共享 ToolRegistry。"""

    def __init__(
        self,
        registry: ToolRegistry,
        simulator: IncidentSimulator,
        retrieval: RetrievalService | None = None,
    ) -> None:
        registry.register(
            QueryLogsTool(simulator),
            ToolMetadata(
                name="query_logs",
                category="diagnostic",
                side_effect="read",
                risk_level="low",
                timeout_seconds=10,
            ),
        )
        registry.register(
            QueryMetricsTool(simulator),
            ToolMetadata(
                name="query_metrics",
                category="diagnostic",
                side_effect="read",
                risk_level="low",
                timeout_seconds=10,
            ),
        )
        registry.register(
            QueryAlertsTool(simulator),
            ToolMetadata(
                name="query_alerts",
                category="diagnostic",
                side_effect="read",
                risk_level="low",
                timeout_seconds=10,
            ),
        )
        registry.register(
            CheckDependencyTool(simulator),
            ToolMetadata(
                name="check_dependency",
                category="diagnostic",
                side_effect="read",
                risk_level="low",
                timeout_seconds=10,
            ),
        )
        registry.register(
            RestartServiceTool(simulator),
            ToolMetadata(
                name="restart_service",
                category="action",
                side_effect="write",
                risk_level="high",
                timeout_seconds=30,
            ),
        )
        registry.register(
            SendNotificationTool(),
            ToolMetadata(
                name="send_notification",
                category="action",
                side_effect="write",
                risk_level="medium",
                timeout_seconds=10,
            ),
        )
        if retrieval is not None:
            registry.register(
                KnowledgeTool(retrieval),
                ToolMetadata(
                    name="query_runbook",
                    category="knowledge",
                    side_effect="read",
                    risk_level="low",
                    timeout_seconds=30,
                ),
            )
