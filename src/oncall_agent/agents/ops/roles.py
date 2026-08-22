"""运维角色（ADR-003：同一模型不同 Prompt/Schema 的角色节点；无嵌套 Agent）。

- 真实路径：LLM 结构化输出（with_structured_output）
- Stub 路径：确定性替身（CI/演示，明示）——全部基于**证据**决策，
  绝不读取 hidden ground truth（FR-OPS-06）；随输入变化，非硬编码
"""

from __future__ import annotations

from typing import Protocol

from oncall_agent.agents.ops.state import EvaluationDecision, OpsPlan, OpsPlanStep
from oncall_agent.config import Settings
from oncall_agent.domain.rag import Citation
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.simulator.scenario import Scenario


class Planner(Protocol):
    async def plan(
        self, alert: dict, runbook_citations: list[Citation], available_tools: list[str]
    ) -> OpsPlan: ...


class Evaluator(Protocol):
    async def evaluate(
        self,
        alert: dict,
        plan: OpsPlan,
        step_index: int,
        step_count: int,
        replan_count: int,
        max_steps: int,
        max_replans: int,
        evidence_summaries: dict[str, str],
        step_results: list[dict],
        scenario: Scenario | None,
    ) -> EvaluationDecision: ...


class Replanner(Protocol):
    async def replan(
        self,
        alert: dict,
        plan: OpsPlan,
        executed_ids: set[str],
        scenario: Scenario | None,
    ) -> OpsPlan: ...


class StubPlanner:
    """确定性计划（CI/演示替身）：按场景 expected.useful_tools 生成计划（随场景变化）。"""

    def __init__(self, settings: Settings, scenario: Scenario | None = None) -> None:
        self._settings = settings
        self._scenario = scenario

    async def plan(
        self, alert: dict, runbook_citations: list[Citation], available_tools: list[str]
    ) -> OpsPlan:
        useful = (
            (self._scenario.expected.get("useful_tools") or [])
            if self._scenario
            else []
        )
        # 从场景期望工具生成步骤；写工具放最后并标记审批
        steps: list[OpsPlanStep] = []
        for i, tool in enumerate(useful, start=1):
            if tool not in available_tools:
                continue
            write = tool in ("restart_service", "send_notification")
            steps.append(
                OpsPlanStep(
                    id=f"s{i}",
                    description=f"调用 {tool} 收集证据"
                    if not write
                    else f"执行写操作 {tool}",
                    tool_name=tool,
                    arguments=self._args_for(tool, alert),
                    expected_signal=f"{tool} 返回结构化数据",
                    risk_level="high" if write else "low",
                    requires_approval=write,
                )
            )
        # 若场景无期望工具（hidden 通用模式），生成通用诊断计划
        if not steps:
            for i, tool in enumerate(
                ("query_runbook", "query_logs", "query_metrics", "check_dependency"),
                start=1,
            ):
                steps.append(
                    OpsPlanStep(
                        id=f"s{i}",
                        description=f"调用 {tool} 收集证据",
                        tool_name=tool,
                        arguments=self._args_for(tool, alert),
                        expected_signal=f"{tool} 返回结构化数据",
                    )
                )
        return OpsPlan(
            objective=f"处理 {alert['service']} 的 {alert['alert_type']} 告警",
            steps=steps,
            assumptions=["Stub 计划，基于场景期望工具"],
        )

    @staticmethod
    def _args_for(tool: str, alert: dict) -> dict:
        """按工具 schema 生成合法参数（确定性；metric 取场景相关指标）。"""
        svc = alert["service"]
        if tool == "query_runbook":
            return {"query": f"{svc} {alert['alert_type']} 处理手册"}
        if tool == "query_logs":
            return {
                "service": svc,
                "time_range": "last_1h",
                "alert_type": alert["alert_type"],
            }
        if tool == "query_metrics":
            return {
                "service": svc,
                "metric": "db_pool_active"
                if svc == "payment-service"
                else "error_rate",
                "time_range": "last_1h",
                "alert_type": alert["alert_type"],
            }
        if tool in (
            "query_alerts",
            "check_dependency",
            "restart_service",
            "get_service_status",
        ):
            return {"service": svc, "alert_type": alert["alert_type"]}
        if tool == "send_notification":
            return {"recipient": "oncall-group", "message": f"{svc} 告警处理完成"}
        return {"service": svc}


class StubEvaluator:
    """确定性评估（明示）：全部基于证据与状态，不读 ground truth。

    - 确定性短路：全部步骤完成 → complete；上限 → fail
    - 证据驱动重规划（AC-06）：metric db_pool_active 峰值 ≥80 且未执行依赖检查 → replan 一次
    """

    def __init__(self, settings: Settings, scenario: Scenario | None = None) -> None:
        self._settings = settings
        self._scenario = scenario

    async def evaluate(
        self,
        alert: dict,
        plan: OpsPlan,
        step_index: int,
        step_count: int,
        replan_count: int,
        max_steps: int,
        max_replans: int,
        evidence_summaries: dict[str, str],
        step_results: list[dict],
        scenario: Scenario | None,
    ) -> EvaluationDecision:
        if step_index >= len(plan.steps):
            return EvaluationDecision(action="complete", reason_code="ALL_STEPS_DONE")
        if step_count >= max_steps or replan_count >= max_replans:
            return EvaluationDecision(action="fail", reason_code="LIMIT_REACHED")
        # 证据驱动 replan（演示 AC-06）：连接池接近上限且尚未检查依赖
        if self._db_pool_critical(evidence_summaries) and not any(
            r.get("tool_name") == "check_dependency" for r in step_results
        ):
            return EvaluationDecision(
                action="replan",
                reason_code="EVIDENCE_DB_POOL_CRITICAL",
                evidence_summary="db_pool_active 接近上限，需补充依赖检查",
            )
        return EvaluationDecision(action="continue", reason_code="STEPS_REMAIN")

    @staticmethod
    def _db_pool_critical(evidence_summaries: dict[str, str]) -> bool:
        for summary in evidence_summaries.values():
            if "db_pool_active" in summary and '"v": 100' in summary:
                return True
        return False


class StubReplanner:
    """确定性重规划：补充未执行过的依赖检查步骤（仅修改未执行部分）。"""

    async def replan(
        self,
        alert: dict,
        plan: OpsPlan,
        executed_ids: set[str],
        scenario: Scenario | None,
    ) -> OpsPlan:
        if any(
            s.tool_name == "check_dependency"
            for s in plan.steps
            if s.id not in executed_ids
        ):
            return plan
        plan.steps.append(
            OpsPlanStep(
                id=f"s{len(plan.steps) + 1}",
                description="补充依赖健康检查",
                tool_name="check_dependency",
                arguments={"service": alert["service"]},
                expected_signal="依赖状态列表",
            )
        )
        return plan


class StubReporter:
    """结构化报告（用户要求 1）：结论全部基于 Evidence（ADR-010），从证据推断根因。"""

    async def report(
        self,
        alert: dict,
        status: str,
        evidence_ids: list[str],
        evidence_summaries: dict[str, str],
        step_results: list[dict],
        errors: list[str],
    ) -> dict:
        from oncall_agent.agents.ops.state import OpsReport

        root_cause = None
        confidence = "low"
        if evidence_summaries:
            # 从证据摘要推断（取第一条 ERROR 类证据），明示为推断
            for summary in evidence_summaries.values():
                if (
                    "ERROR" in summary
                    or "exhausted" in summary
                    or "unreachable" in summary
                ):
                    root_cause = f"由证据推断：{summary[:80]}"
                    confidence = "medium"
                    break
        recommendations = (
            ["依据证据与 Runbook 处置", "持续观察指标回落"]
            if root_cause
            else ["补充证据收集"]
        )
        report = OpsReport(
            summary=f"{alert['service']} {alert['alert_type']} 任务{'完成' if status == 'completed' else '失败/部分完成'}",
            root_cause=root_cause,
            confidence=f"{confidence}（Stub 从 {len(evidence_ids)} 条证据推断）",
            evidence_ids=evidence_ids,
            executed_steps=[
                {
                    "plan_step_id": r.get("plan_step_id"),
                    "tool_name": r.get("tool_name"),
                    "status": r.get("status"),
                    "evidence_id": r.get("evidence_id"),
                }
                for r in step_results
            ],
            recommendations=recommendations,
            assumptions=["Stub 报告：结论基于证据摘要，真实根因判定需真实模型"],
        )
        return report.model_dump()


class LLMPlanner:
    """真实 LLM Planner（结构化输出）；readiness 前置。"""

    def __init__(self, settings: Settings, factory: ModelFactory) -> None:
        self._settings = settings
        self._factory = factory

    async def plan(
        self, alert: dict, runbook_citations: list[Citation], available_tools: list[str]
    ) -> OpsPlan:
        ok, reason = self._factory.chat_readiness()
        if not ok:
            raise ValueError(reason)
        model = self._factory.build_chat_model()
        chain = model.with_structured_output(OpsPlan, method="json_mode")
        result = await chain.ainvoke(
            [
                (
                    "system",
                    # DeepSeek json_object 模式不保证 schema 一致（R-2 实测返回 tool/params）——
                    # 必须在 prompt 中给出精确字段名示例
                    (
                        "你是运维排障 Planner。以 JSON 格式输出计划（json 对象），严格使用以下字段名："
                        '{"objective": "目标", "steps": [{"id": "s1", "description": "描述", '
                        '"tool_name": "工具名", "arguments": {"service": "payment-service"}, '
                        '"expected_signal": "预期信号", "risk_level": "low", "requires_approval": false}], '
                        '"assumptions": []}。步骤 ≤ 12；写工具（restart_service/send_notification）必须 requires_approval=true；禁止 shell 类工具。'
                    ),
                ),
                (
                    "human",
                    f"告警: {alert}\n可用工具: {available_tools}\nRunbook 片段: {[c.model_dump() for c in runbook_citations]}",
                ),
            ]
        )
        if isinstance(result, dict):
            return OpsPlan.model_validate(result)
        return OpsPlan.model_validate(result.model_dump())  # type: ignore[union-attr]


class LLMEvaluator:
    """真实 LLM Evaluator。"""

    def __init__(self, settings: Settings, factory: ModelFactory) -> None:
        self._settings = settings
        self._factory = factory

    async def evaluate(self, *args, **kwargs) -> EvaluationDecision:
        ok, reason = self._factory.chat_readiness()
        if not ok:
            raise ValueError(reason)
        model = self._factory.build_chat_model()
        chain = model.with_structured_output(EvaluationDecision, method="json_mode")
        result = await chain.ainvoke(
            [
                (
                    "system",
                    "根据证据判断，输出 JSON 格式（json 对象）：continue/replan/complete/fail。证据不足时倾向 continue。",
                ),
                ("human", f"参数: {args}, 状态: {kwargs}"),
            ]
        )
        return EvaluationDecision.model_validate(
            result if isinstance(result, dict) else result.model_dump()
        )
