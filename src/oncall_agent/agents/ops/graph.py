"""运维图（M3 Plan §6）：单一 StateGraph，Planner/Executor/Evaluator/Replanner/Reporter 角色节点。

审批：真实 LangGraph interrupt + Command(resume) + AsyncSqliteSaver（评审决策 3）。
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from oncall_agent.agents.ops.roles import Evaluator, Planner, Replanner
from oncall_agent.agents.ops.state import OpsPlan, OpsState
from oncall_agent.agents.ops.store import OpsStore
from oncall_agent.config import Settings
from oncall_agent.domain.ops import ApprovalEntity, OpsStepEntity, OpsTaskStatus
from oncall_agent.evidence.converter import tool_result_to_evidence
from oncall_agent.policy.engine import PolicyEngine
from oncall_agent.shared.ids import new_id
from oncall_agent.tools.registry import ToolRegistry

MAX_PLAN_ATTEMPTS = 2


def validate_plan_deterministic(
    plan: OpsPlan, registry: ToolRegistry, settings: Settings
) -> list[str]:
    """确定性计划校验（ADR-008）：工具存在/参数 schema/步数上限/写工具强制审批/无 shell。"""
    errors: list[str] = []
    if len(plan.steps) > settings.ops_max_steps:
        errors.append(f"步骤数 {len(plan.steps)} 超过上限 {settings.ops_max_steps}")
    for step in plan.steps:
        if step.tool_name not in registry.names():
            errors.append(f"工具不存在: {step.tool_name}")
            continue
        meta = registry.metadata(step.tool_name)
        if meta.side_effect == "write" and not step.requires_approval:
            errors.append(f"写工具必须标记审批: {step.tool_name}")
        # 参数 schema 校验在执行时进行（executor registry.validate，同一确定性路径）
    return errors


def make_ops_graph(
    settings: Settings,
    registry: ToolRegistry,
    policy: PolicyEngine,
    planner: Planner,
    evaluator: Evaluator,
    replanner: Replanner,
    reporter,
    store: OpsStore,
    checkpointer,
):
    async def load_runbook(state: OpsState) -> dict:
        validated, err = await registry.validate(
            "query_runbook",
            {
                "query": f"{state['alert']['service']} {state['alert']['alert_type']} 处理手册"
            },
        )
        if err is not None or validated is None:
            return {"runbook_citations": []}
        result = await registry.execute("query_runbook", validated)
        return {"runbook_citations": result.citations}

    async def planner_node(state: OpsState) -> dict:
        plan = await planner.plan(
            state["alert"], state["runbook_citations"], registry.names()
        )
        return {"plan": plan.model_dump(), "plan_attempts": 1}

    async def validate_node(state: OpsState) -> dict:
        plan = OpsPlan.model_validate(state["plan"])
        errors = validate_plan_deterministic(plan, registry, settings)
        if errors:
            return {"errors": errors}  # 路由：重试计划或失败（见 route_after_validate）
        await store.set_task_plan(state["task_id"], state["plan"] or {})
        await store.set_task_status(state["task_id"], OpsTaskStatus.RUNNING)
        await store.emit(
            state["task_id"],
            "plan_created",
            {
                "task_id": state["task_id"],
                "objective": plan.objective,
                "step_count": len(plan.steps),
            },
        )
        return {"status": OpsTaskStatus.RUNNING, "errors": []}

    def route_after_validate(state: OpsState) -> str:
        if state["errors"]:
            return "fail" if state["plan_attempts"] >= MAX_PLAN_ATTEMPTS else "planner"
        return "executor"

    async def executor_node(state: OpsState) -> dict:
        plan = OpsPlan.model_validate(state["plan"])
        index = state["plan_step_index"]
        step = plan.steps[index]
        alert = state["alert"]
        step_result: dict = {
            "plan_step_id": step.id,
            "tool_name": step.tool_name,
            "status": "pending",
        }

        # 幂等化（关键：resume 时 langgraph 从头重放节点——interrupt 前的副作用必须只执行一次）
        existing_step = await store.get_step_by_plan_key(state["task_id"], step.id)
        first_pass = existing_step is None
        step_entity = (
            existing_step
            if existing_step is not None
            else OpsStepEntity(
                step_id=new_id("stp"),
                task_id=state["task_id"],
                plan_step_id=step.id,
                tool_name=step.tool_name,
                input_json=step.arguments,
                risk_level=step.risk_level,
            )
        )
        if first_pass:
            await store.add_step(step_entity)
            await store.emit(
                state["task_id"],
                "step_started",
                {
                    "task_id": state["task_id"],
                    "step_id": step.id,
                    "tool_name": step.tool_name,
                },
            )

        validated, err = await registry.validate(step.tool_name, step.arguments)
        if err is not None or validated is None:
            await store.update_step(
                step_entity.step_id,
                status="failed",
                output_summary=err.error if err else "参数无效",
            )
            await store.emit(
                state["task_id"],
                "step_completed",
                {
                    "task_id": state["task_id"],
                    "step_id": step.id,
                    "status": "failed",
                    "evidence_summary": err.error if err else "",
                },
            )
            step_result["status"] = "failed"
            return {
                "step_results": state["step_results"] + [step_result],
                "step_count": 1,
                "plan_step_index": index + 1,
                "errors": [f"{step.tool_name} 校验失败"],
            }

        decision = policy.decide(
            step.tool_name, step.arguments, dry_run=alert.get("dry_run", True)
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
                    "step_id": step.id,
                    "status": "skipped",
                    "evidence_summary": decision.reason_code,
                },
            )
            step_result["status"] = "skipped"
            return {
                "step_results": state["step_results"] + [step_result],
                "step_count": 1,
                "plan_step_index": index + 1,
            }

        if decision.requires_approval:
            pending = {
                "task_id": state["task_id"],
                "step_id": step.id,
                "tool_name": step.tool_name,
                "arguments": step.arguments,
                "action_summary": f"{step.tool_name} on {step.arguments.get('service', '')}",
                "risk_level": step.risk_level,
            }
            existing_approval = await store.get_pending_approval(
                state["task_id"], step.id
            )
            if existing_approval is None and first_pass:
                approval = ApprovalEntity(
                    approval_id=new_id("apr"),
                    task_id=state["task_id"],
                    step_id=step.id,
                    pending_action=pending,
                    approver="",
                    decision="pending",
                    action_summary=str(pending["action_summary"]),
                    trace_id=alert.get("trace_id"),
                )
                await store.register_pending_approval(approval)
                await store.emit(
                    state["task_id"],
                    "approval_required",
                    {
                        "task_id": state["task_id"],
                        "step_id": step.id,
                        "action_summary": pending["action_summary"],
                        "risk_level": step.risk_level,
                    },
                )
            # 真实 checkpoint 挂起（评审决策 3）；resume 时 langgraph 重放节点至此并注入 payload
            resume_payload: dict = interrupt(pending)
            if resume_payload.get("decision") != "approved":
                await store.update_step(
                    step_entity.step_id, status="skipped", output_summary="审批未通过"
                )
                await store.emit(
                    state["task_id"],
                    "step_completed",
                    {
                        "task_id": state["task_id"],
                        "step_id": step.id,
                        "status": "skipped",
                        "evidence_summary": "审批未通过",
                    },
                )
                step_result["status"] = "skipped"
                return {
                    "step_results": [step_result],
                    "step_count": 1,
                    "plan_step_index": index + 1,
                }
            await store.finalize_approval(
                state["task_id"],
                step.id,
                resume_payload.get("approver", "unknown"),
                "approved",
            )

        # 幂等检查（防 resume 重复副作用，FR-OPS-02）
        existing = await store.get_step_by_plan_key(state["task_id"], step.id)
        if existing is not None and existing.status == "succeeded":
            await store.emit(
                state["task_id"],
                "step_completed",
                {
                    "task_id": state["task_id"],
                    "step_id": step.id,
                    "status": "already_executed",
                    "evidence_summary": "",
                },
            )
            step_result["status"] = "already_executed"
            return {
                "step_results": [step_result],
                "step_count": 1,
                "plan_step_index": index + 1,
            }

        # 执行：dry_run 注入（PolicyEngine effective_mode，模型不可自设）
        args = dict(step.arguments)
        if decision.effective_mode == "dry_run" and step.tool_name in (
            "restart_service",
            "send_notification",
        ):
            args["dry_run"] = True
            validated, _ = await registry.validate(step.tool_name, args)
        if validated is None:
            return {
                "step_results": state["step_results"] + [step_result],
                "step_count": 1,
                "plan_step_index": index + 1,
            }
        result = await registry.execute(step.tool_name, validated)
        ev = tool_result_to_evidence(result)
        await store.add_evidence(ev)
        await store.update_step(
            step_entity.step_id,
            status=result.status,
            output_summary=result.error or str(result.data)[:200],
            duration_ms=result.duration_ms,
            evidence_id=ev.evidence_id,
        )
        await store.emit(
            state["task_id"],
            "step_completed",
            {
                "task_id": state["task_id"],
                "step_id": step.id,
                "status": result.status,
                "evidence_summary": (result.error or str(result.data))[:120],
            },
        )
        step_result.update({"status": result.status, "evidence_id": ev.evidence_id})
        return {
            "step_results": state["step_results"] + [step_result],
            "step_count": 1,
            "plan_step_index": index + 1,
            "evidence_ids": [ev.evidence_id],
            "evidence_summaries": {ev.evidence_id: ev.summary},
        }

    async def evaluator_node(state: OpsState) -> dict:
        plan = OpsPlan.model_validate(state["plan"])
        decision = await evaluator.evaluate(
            alert=state["alert"],
            plan=plan,
            step_index=state["plan_step_index"],
            step_count=state["step_count"],
            replan_count=state["replan_count"],
            max_steps=settings.ops_max_steps,
            max_replans=settings.ops_max_replans,
            evidence_summaries=state["evidence_summaries"],
            step_results=state["step_results"],
            scenario=None,
        )
        return {"status": decision.action}

    def route_after_evaluator(state: OpsState) -> str:
        action = state["status"]
        if action == "continue":
            return "executor"
        if action == "replan":
            return "replanner"
        return "reporter"

    async def replanner_node(state: OpsState) -> dict:
        plan = OpsPlan.model_validate(state["plan"])
        executed = {r["plan_step_id"] for r in state["step_results"]}
        new_plan = await replanner.replan(state["alert"], plan, executed, None)
        await store.emit(
            state["task_id"],
            "replan",
            {"task_id": state["task_id"], "reason_code": "EVIDENCE_DB_POOL_CRITICAL"},
        )
        return {"plan": new_plan.model_dump(), "replan_count": 1, "status": "running"}

    async def reporter_node(state: OpsState) -> dict:
        status = (
            OpsTaskStatus.COMPLETED
            if state["status"] in ("complete", "completed")
            else OpsTaskStatus.FAILED
        )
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
    g.add_node("load_runbook", load_runbook)
    g.add_node("planner", planner_node)
    g.add_node("validate", validate_node)
    g.add_node("executor", executor_node)
    g.add_node("evaluator", evaluator_node)
    g.add_node("replanner", replanner_node)
    g.add_node("reporter", reporter_node)
    g.add_edge(START, "load_runbook")
    g.add_edge("load_runbook", "planner")
    g.add_edge("planner", "validate")
    g.add_conditional_edges(
        "validate",
        route_after_validate,
        {"planner": "planner", "executor": "executor", "fail": "reporter"},
    )
    g.add_edge("executor", "evaluator")
    g.add_conditional_edges(
        "evaluator",
        route_after_evaluator,
        {"executor": "executor", "replanner": "replanner", "reporter": "reporter"},
    )
    g.add_edge("replanner", "executor")
    g.add_edge("reporter", END)
    return g.compile(checkpointer=checkpointer)
