"""模型决策层（Spec 002 §1 Agent Decision Boundary，ADR-003/008）。

- LLMDecider：真实模型 bind_tools 决策（产品路径唯一）
- StubDecider：测试/CI 替身（明示，非产品路由；随输入变化，非硬编码）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from oncall_agent.agents.conversation.memory import ChatMemoryContext
from oncall_agent.config import Settings
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.tools.registry import ToolRegistry


@dataclass
class ToolCallCandidate:
    name: str
    call_id: str
    arguments: dict


@dataclass
class ModelDecision:
    tool_calls: list[ToolCallCandidate] = field(default_factory=list)
    final_answer: str | None = None


class ModelDecider(Protocol):
    async def decide(
        self, user_message: str, memory: ChatMemoryContext, registry: ToolRegistry
    ) -> ModelDecision: ...

    async def finalize(
        self, user_message: str, memory: ChatMemoryContext, observations: list[str]
    ) -> str: ...


class StubDecider:
    """确定性替身（测试/CI，明示）：按输入关键词决定工具调用或回答，随输入变化。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def decide(
        self, user_message: str, memory: ChatMemoryContext, registry: ToolRegistry
    ) -> ModelDecision:
        calls: list[ToolCallCandidate] = []
        if (
            "手册" in user_message
            or "知识" in user_message
            or "怎么处理" in user_message
        ):
            calls.append(
                ToolCallCandidate(
                    name="query_knowledge_base",
                    call_id="c1",
                    arguments={"query": user_message},
                )
            )
        if "状态" in user_message:
            service = "order-service"
            for known in ("order", "payment", "inventory"):
                if known in user_message:
                    service = f"{known}-service"
            calls.append(
                ToolCallCandidate(
                    name="get_service_status",
                    call_id="c2",
                    arguments={"service": service},
                )
            )
        if "计算" in user_message or "等于" in user_message or "加上" in user_message:
            calls.append(
                ToolCallCandidate(
                    name="calculate",
                    call_id="c3",
                    arguments={"expression": user_message},
                )
            )
        if calls:
            return ModelDecision(tool_calls=calls)
        return ModelDecision(final_answer=self._stub_answer(user_message, memory))

    async def finalize(
        self, user_message: str, memory: ChatMemoryContext, observations: list[str]
    ) -> str:
        # 循环上限安全收尾：基于已收集的工具观察回答（不崩溃）
        if observations:
            return "已到达工具调用上限，基于已有观察回答：" + observations[-1][:100]
        return "已到达工具调用上限，暂无更多信息。" + self._stub_answer(
            user_message, memory
        )

    def _stub_answer(self, user_message: str, memory: ChatMemoryContext) -> str:
        recent = [m.content for m in memory.recent_messages[-2:]]
        mem_note = f"最近对话：{' / '.join(recent[-2:])}" if recent else "无历史"
        return f"（Stub回答）关于「{user_message[:20]}」：{mem_note}。完整语义回答需真实模型。"


class LLMDecider:
    """真实 LLM 决策（bind_tools，V4 验证形态）；无 key 时由 readiness 前置拦截。"""

    def __init__(self, settings: Settings, factory: ModelFactory) -> None:
        self._settings = settings
        self._factory = factory

    async def decide(
        self, user_message: str, memory: ChatMemoryContext, registry: ToolRegistry
    ) -> ModelDecision:
        ok, reason = self._factory.chat_readiness()
        if not ok:
            raise ValueError(reason)
        from oncall_agent.agents.conversation.prompts import build_system_prompt

        model = self._factory.build_chat_model()
        tools = [self._as_tool(t.name, registry) for t in registry._meta.values()]
        bound = model.bind_tools(tools)
        system = build_system_prompt(
            self._settings.chat_prompt_version,
            memory,
            self._settings.agent_max_tool_calls,
        )
        resp = await bound.ainvoke([("system", system), ("human", user_message)])
        if not getattr(resp, "tool_calls", None):
            content = (
                resp.content if isinstance(resp.content, str) else str(resp.content)
            )
            return ModelDecision(final_answer=content)
        return ModelDecision(
            tool_calls=[
                ToolCallCandidate(
                    name=tc["name"],
                    call_id=str(tc.get("id") or ""),
                    arguments=tc.get("args", {}),
                )
                for tc in resp.tool_calls
            ]
        )

    async def finalize(
        self, user_message: str, memory: ChatMemoryContext, observations: list[str]
    ) -> str:
        ok, reason = self._factory.chat_readiness()
        if not ok:
            raise ValueError(reason)
        model = self._factory.build_chat_model()
        resp = await model.ainvoke(
            [
                ("system", "基于已有工具观察回答用户问题，不得再调用工具。"),
                ("human", f"用户问题：{user_message}\n观察：{'；'.join(observations)}"),
            ]
        )
        return resp.content if isinstance(resp.content, str) else str(resp.content)

    @staticmethod
    def _as_tool(name: str, registry: ToolRegistry) -> dict:
        meta = registry.metadata(name)
        schema = registry._tools[name].args_schema
        # 参数约束提示（U-1 实测：模型传 "payment" 而非 "payment-service" 导致工具失败）
        extra: dict[str, str] = {
            "get_service_status": "service 必填，可选值: order-service / payment-service / inventory-service",
            "query_logs": "service 可选值: order-service / payment-service / inventory-service",
            "query_knowledge_base": "query 为中文问题原文（不要翻译）",
            "calculate": "expression 只含数字与 + - * / ( ) .",
        }
        description = f"category={meta.category}; risk={meta.risk_level}; side_effect={meta.side_effect}"
        if name in extra:
            description += "; " + extra[name]
        return {
            "name": meta.name,
            "description": description,
            "input_schema": schema.model_json_schema(),
        }
