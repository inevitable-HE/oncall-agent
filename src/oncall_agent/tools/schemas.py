"""工具元数据与统一 ToolResult 契约（Spec 002 冻结要求 2）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from oncall_agent.domain.rag import Citation


class ToolMetadata(BaseModel):
    """设计 §9.3：category / side_effect / risk_level / timeout。"""

    name: str
    category: Literal["knowledge", "diagnostic", "action", "mcp"]
    side_effect: Literal["none", "read", "write"]
    risk_level: Literal["low", "medium", "high"]
    timeout_seconds: int = 30


class ToolResult(BaseModel):
    """统一工具输出契约：所有工具必须转换为该结构化结果，绝不异常出图。"""

    tool_name: str
    status: Literal["success", "validation_error", "error", "timeout"]
    data: dict | None = None
    error: str | None = None
    duration_ms: int = Field(default=0, ge=0)
    citations: list[Citation] = Field(default_factory=list)
