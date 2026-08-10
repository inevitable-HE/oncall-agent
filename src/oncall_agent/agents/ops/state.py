"""OpsState 与结构化 OpsReport（Spec：单一 StateGraph 共享状态；Reporter 结构化输出）。"""

from __future__ import annotations

from operator import add
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field

from oncall_agent.domain.rag import Citation


class OpsState(TypedDict):
    task_id: str
    alert: dict[str, Any]  # service/alert_type/severity/description/dry_run
    runbook_citations: list[Citation]
    plan: dict[str, Any] | None  # OpsPlan dict
    plan_step_index: int
    step_count: Annotated[int, add]
    replan_count: Annotated[int, add]
    plan_attempts: Annotated[int, add]
    step_results: list[dict[str, Any]]
    evidence_ids: Annotated[list[str], add]
    evidence_summaries: dict[str, str]  # evidence_id -> summary（reporter 用）
    status: str
    pending_action: dict[str, Any] | None
    pending_tool: dict[str, Any] | None  # react 变体：单步工具候选
    final_answer: bool | None  # react 变体：决策结束
    root_cause: str | None
    recommendations: list[str]
    errors: Annotated[list[str], add]
    report: dict[str, Any] | None


class OpsPlanStep(BaseModel):
    """Planner 结构化输出（FR-OPS-01 / M3 Plan §3）。"""

    id: str
    description: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    expected_signal: str = ""
    risk_level: Literal["low", "medium", "high"] = "low"
    requires_approval: bool = False


class OpsPlan(BaseModel):
    objective: str
    steps: list[OpsPlanStep]
    assumptions: list[str] = Field(default_factory=list)


class EvaluationDecision(BaseModel):
    action: Literal["continue", "replan", "complete", "fail"]
    evidence_summary: str = ""
    next_step_id: str | None = None
    reason_code: str = ""


class OpsReport(BaseModel):
    """结构化报告（用户要求 1）：避免只有自然语言。"""

    summary: str
    root_cause: str | None = None
    confidence: str = ""  # high | medium | low（附依据说明）
    evidence_ids: list[str] = Field(default_factory=list)
    executed_steps: list[dict[str, Any]] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
