"""PolicyEngine（ADR-012）：独立于 LLM 的确定性授权，默认拒绝。

- 模型输出 / Prompt / 文档内容 均不能提升权限
- 调用点唯一：executor validate 之后、execute 之前（评审决策 4）
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from oncall_agent.config import Settings
from oncall_agent.tools.registry import ToolRegistry


class ToolDecision(BaseModel):
    allowed: bool
    requires_approval: bool
    effective_mode: Literal["read", "dry_run", "execute"]
    reason_code: str


class PolicyEngine:
    def __init__(self, settings: Settings, registry: ToolRegistry) -> None:
        self._settings = settings
        self._registry = registry

    def decide(
        self,
        tool_name: str,
        args: dict,
        *,
        dry_run: bool,
    ) -> ToolDecision:
        """确定性判定。dry_run 为任务级配置（OPS_DRY_RUN / 请求参数），非模型可控。"""
        # 1. 白名单：未注册工具一律拒绝
        if tool_name not in self._registry.names():
            return ToolDecision(
                allowed=False,
                requires_approval=False,
                effective_mode="read",
                reason_code="DENY_UNKNOWN_TOOL",
            )
        meta = self._registry.metadata(tool_name)

        # 2. 服务参数白名单（运维域）
        service = args.get("service")
        if service is not None and not self._service_allowed(service):
            return ToolDecision(
                allowed=False,
                requires_approval=False,
                effective_mode="read",
                reason_code="DENY_SERVICE_NOT_ALLOWED",
            )

        # 3. 读工具放行
        if meta.side_effect == "read":
            return ToolDecision(
                allowed=True,
                requires_approval=False,
                effective_mode="read",
                reason_code="ALLOWED_READ",
            )

        # 4. 写工具：dry_run → 仅展示；否则必须审批
        if meta.side_effect == "write":
            if dry_run:
                return ToolDecision(
                    allowed=True,
                    requires_approval=False,
                    effective_mode="dry_run",
                    reason_code="DRY_RUN",
                )
            return ToolDecision(
                allowed=True,
                requires_approval=True,
                effective_mode="execute",
                reason_code="APPROVAL_REQUIRED",
            )

        # 5. 兜底拒绝
        return ToolDecision(
            allowed=False,
            requires_approval=False,
            effective_mode="read",
            reason_code="DENY_DEFAULT",
        )

    def _service_allowed(self, service: str) -> bool:
        allowed = {"order-service", "payment-service", "inventory-service"}
        return service in allowed
