"""ReAct 基线图（M3 Plan §10）：无 Planner/Replanner 的单循环变体。

共享：工具集/PolicyEngine/Simulator/证据/上限/事件。与 ops_graph 在相同场景对照。
"""

from __future__ import annotations

from typing import Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from oncall_agent.agents.ops.state import OpsState
from oncall_agent.agents.ops.store import OpsStore
from oncall_agent.config import Settings
from oncall_agent.domain.ops import ApprovalEntity, OpsStepEntity, OpsTaskStatus
from oncall_agent.evidence.converter import tool_result_to_evidence
from oncall_agent.policy.engine import PolicyEngine
from oncall_agent.shared.ids import new_id
from oncall_agent.tools.registry import ToolRegistry


class ReactDecider(Protocol):
    async def decide(
        self,
        alert: dict,
        evidence_summaries: dict[str, str],
        executed_tools: list[str],
        available: list[str],
    ) -> dict: ...  # {"tool": name, "args": {...}} 或 {"final": True}


class StubReactDecider:
    """确定性替身（明示）：按场景期望工具逐个推进；用尽后结束。"""

    def __init__(self, scenario) -> None:  # type: ignore[no-untyped-def]
        self._scenario = scenario

    async def decide(
        self,
        alert: dict,
        evidence_summaries: dict[str, str],
        executed_tools: list[str],
        available: list[str],
    ) -> dict:
        useful = (
            (self._scenario.expected.get("useful_tools") or [])
            if self._scenario
            else []
        )
        for tool in useful:
            if tool in available and tool not in executed_tools:
                if tool == "query_runbook":
                    return {
                        "tool": tool,
                        "args": {
                            "query": f"{alert['service']} {alert['alert_type']} 处理手册"
                        },
                    }
                if tool == "query_logs":
                    return {
                        "tool": tool,
                        "args": {
                            "service": alert["service"],
                            "time_range": "last_1h",
                            "alert_type": alert["alert_type"],
                        },
                    }
                if tool == "query_metrics":
                    return {
                        "tool": tool,
                        "args": {
                            "service": alert["service"],
                            "metric": "db_pool_active"
                            if alert["service"] == "payment-service"
                            else "error_rate",
                            "time_range": "last_1h",
                            "alert_type": alert["alert_type"],
                        },
                    }
                return {
                    "tool": tool,
                    "args": {
                        "service": alert["service"],
                        "alert_type": alert["alert_type"],
                    },
                }
        return {"final": True}


def make_react_graph(
    settings: Settings,
    registry: ToolRegistry,
    policy: PolicyEngine,
    decider: ReactDecider,
    reporter,
    store: OpsStore,
    checkpointer,
):
    async def react_agent(state: OpsState) -> dict:
        executed = [str(r.get("tool_name")) for r in state["step_results"]]
        decision = await decider.decide(
            state["alert"], state["evidence_summaries"], executed, registry.names()
        )
        if decision.get("final"):
            return {"final_answer": True}
        return {"pending_tool": decision}

    async def execute_one(state: OpsState) -> dict:
        call = state["pending_tool"] or {}
        step_id = f"r{state['step_count'] + 1}"
        step_entity = OpsStepEntity(
            step_id=new_id("stp"),
            task_id=state["task_id"],
            plan_step_id=step_id,
            tool_name=call["tool"],
            input_json=call["args"],
        )
        existing = await store.get_step_by_plan_key(state["task_id"], step_id)
        first_pass = existing is None
        if first_pass:
            await store.add_step(step_entity)
            await store.emit(
                state["task_id"],
                "step_started",
                {
                    "task_id": state["task_id"],
                    "step_id": step_id,
                    "tool_name": call["tool"],
                },
            )

        validated, err = await registry.validate(call["tool"], call["args"])
        if err is not None:
            await store.update_step(
                step_entity.step_id, status="failed", output_summary=err.error or ""
            )
            await store.emit(
                state["task_id"],
                "step_completed",
                {
                    "task_id": state["task_id"],
                    "step_id": step_id,
                    "status": "failed",
                    "evidence_summary": err.error or "",
                },
            )
            return {
                "step_results": state["step_results"]
                + [
                    {
                        "plan_step_id": step_id,
                        "tool_name": call["tool"],
                        "status": "failed",
                    }
                ],
                "step_count": 1,
            }
        if validated is None:
            return {
                "step_results": state["step_results"]
                + [
                    {
                        "plan_step_id": step_id,
                        "tool_name": call["tool"],
                        "status": "failed",
                    }
                ],
                "step_count": 1,
            }

        decision = policy.decide(
            call["tool"], call["args"], dry_run=state["alert"].get("dry_run", True)
        )
        if not decision.allowed:
            await store.update_step(
                step_entity.step_id,
                status="skipped",
                output_summary=f"策略拒绝: {decision.reason_code}",
            )
            await store.emit(
                state["task_id"],
                "step_completed",
                {
                    "task_id": state["task_id"],
                    "step_id": step_id,
                    "status": "skipped",
                    "evidence_summary": decision.reason_code,
                },
            )
            return {
                "step_results": state["step_results"]
                + [
                    {
                        "plan_step_id": step_id,
                        "tool_name": call["tool"],
                        "status": "skipped",
                    }
                ],
                "step_count": 1,
            }

        if decision.requires_approval:
            pending = {
                "task_id": state["task_id"],
                "step_id": step_id,
                "tool_name": call["tool"],
                "arguments": call["args"],
                "action_summary": f"{call['tool']} on {call['args'].get('service')}",
            }
            existing_approval = await store.get_pending_approval(
                state["task_id"], step_id
            )
            if existing_approval is None and first_pass:
                await store.register_pending_approval(
                    ApprovalEntity(
                        approval_id=new_id("apr"),
                        task_id=state["task_id"],
                        step_id=step_id,
                        pending_action=pending,
                        approver="",
                        decision="pending",
                        action_summary=pending["action_summary"],
                    )
                )
                await store.emit(
                    state["task_id"],
                    "approval_required",
                    {
                        "task_id": state["task_id"],
                        "step_id": step_id,
                        "action_summary": pending["action_summary"],
                        "risk_level": "high",
                    },
                )
            payload: dict = interrupt(pending)
            if payload.get("decision") != "approved":
                await store.update_step(
                    step_entity.step_id, status="skipped", output_summary="审批未通过"
                )
                return {
                    "step_results": [
                        {
                            "plan_step_id": step_id,
                            "tool_name": call["tool"],
                            "status": "skipped",
                        }
                    ],
                    "step_count": 1,
                }

        args = dict(call["args"])
        if decision.effective_mode == "dry_run" and call["tool"] in (
            "restart_service",
            "send_notification",
        ):
            args["dry_run"] = True
            validated, _ = await registry.validate(call["tool"], args)
        if validated is None:
            return {
                "step_results": state["step_results"]
                + [
                    {
                        "plan_step_id": step_id,
                        "tool_name": call["tool"],
                        "status": "failed",
                    }
                ],
                "step_count": 1,
            }
        result = await registry.execute(call["tool"], validated)
        ev = tool_result_to_evidence(result)
        await store.add_evidence(ev)
        await store.update_step(
            step_entity.step_id,
            status=result.status,
            output_summary=(result.error or str(result.data))[:200],
            evidence_id=ev.evidence_id,
        )
        await store.emit(
            state["task_id"],
            "step_completed",
            {
                "task_id": state["task_id"],
                "step_id": step_id,
                "status": result.status,
                "evidence_summary": (result.error or str(result.data))[:120],
            },
        )
        return {
            "step_results": state["step_results"]
            + [
                {
                    "plan_step_id": step_id,
                    "tool_name": call["tool"],
                    "status": result.status,
                    "evidence_id": ev.evidence_id,
                }
            ],
            "step_count": 1,
            "evidence_ids": [ev.evidence_id],
            "evidence_summaries": {ev.evidence_id: ev.summary},
        }

    def route(state: OpsState) -> str:
        if state.get("final_answer"):
            return "reporter"
        if state["step_count"] >= settings.ops_max_steps:
            return "reporter"
        return "execute"

    async def reporter_node(state: OpsState) -> dict:
        status = OpsTaskStatus.COMPLETED
        report = await reporter.report(
            alert=state["alert"],
            status=status,
            evidence_ids=state["evidence_ids"],
            evidence_summaries=state["evidence_summaries"],
            step_results=state["step_results"],
            errors=state["errors"],
        )
        await store.set_task_report(state["task_id"], report)
        await store.set_task_status(state["task_id"], status)
        await store.emit(
            state["task_id"],
            "report",
            {"task_id": state["task_id"], "report_summary": report.get("summary", "")},
        )
        await store.emit(
            state["task_id"],
            "done",
            {
                "task_id": state["task_id"],
                "resource_url": f"/api/v1/ops/tasks/{state['task_id']}",
            },
        )
        return {"report": report, "status": status}

    g = StateGraph(OpsState)
    g.add_node("react_agent", react_agent)
    g.add_node("execute", execute_one)
    g.add_node("reporter", reporter_node)
    g.add_edge(START, "react_agent")
    g.add_conditional_edges(
        "react_agent", route, {"execute": "execute", "reporter": "reporter"}
    )
    g.add_edge("execute", "react_agent")
    g.add_edge("reporter", END)
    return g.compile(checkpointer=checkpointer)
