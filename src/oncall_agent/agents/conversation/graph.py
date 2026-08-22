"""对话图（Spec 002 §3，ADR-002 显式 StateGraph；状态职责表冻结）。

节点：load_memory → agent_model →（tool_calls 且未达上限）→ execute_tools → 循环
                        └─（达上限）→ finalize
                        └─（final answer）→ generate_final
                                    → save_memory → END
"""

from __future__ import annotations

import asyncio
from operator import add
from typing import Annotated, TypedDict

from langchain_core.messages import ToolMessage
from langgraph.graph import END, START, StateGraph

from oncall_agent.agents.conversation.decider import ModelDecider
from oncall_agent.agents.conversation.memory import ChatMemoryContext, MemoryService
from oncall_agent.config import Settings
from oncall_agent.domain.rag import Citation
from oncall_agent.tools.registry import ToolRegistry


class ToolEvent(TypedDict):
    event: str  # tool_start | tool_result
    tool_name: str
    call_id: str
    arguments_summary: str | None
    status: str | None
    summary: str | None
    duration_ms: int | None


class ConversationState(TypedDict):
    # 职责：messages=当前 graph execution message flow（仅图内）；memory=注入上下文；
    # chat_messages 由 save_memory 落业务库（事实源）；checkpoint=图恢复
    session_id: str
    messages: Annotated[list[ToolMessage], add]
    memory: ChatMemoryContext | None
    user_message: str
    pending_tool_calls: list
    tool_call_count: Annotated[int, add]
    tool_events: list[ToolEvent]
    citations: list[Citation]
    observations: list[str]
    final_answer: str | None


def make_graph(
    settings: Settings,
    memory_service: MemoryService,
    registry: ToolRegistry,
    decider: ModelDecider,
    checkpointer=None,
):
    def load_memory(state: ConversationState) -> dict:
        return {"memory": state["memory"]}

    async def agent_model(state: ConversationState) -> dict:
        memory = state["memory"]
        assert memory is not None, "memory 必须由 load_memory 注入"
        decision = await decider.decide(state["user_message"], memory, registry)
        if decision.tool_calls:
            return {"pending_tool_calls": decision.tool_calls}
        return {"final_answer": decision.final_answer}

    async def execute_tools(state: ConversationState) -> dict:
        events: list[ToolEvent] = []
        messages: list[ToolMessage] = []
        observations: list[str] = []
        collected_citations: list[Citation] = []

        async def _run_one(cand) -> None:  # type: ignore[no-untyped-def]
            """单工具：校验 →（通过）→ tool_start → 执行 → tool_result（实现约束 1）。"""
            nonlocal events, messages, observations, collected_citations
            validated, err = await registry.validate(cand.name, cand.arguments)
            if err is not None:
                events.append(
                    ToolEvent(
                        event="tool_result",
                        tool_name=cand.name,
                        call_id=cand.call_id,
                        arguments_summary=None,
                        status=err.status,
                        summary=err.error,
                        duration_ms=err.duration_ms,
                    )
                )
                observations.append(f"{cand.name} 校验失败: {err.error}")
                messages.append(
                    ToolMessage(
                        content=f"[{cand.name}] 校验失败: {err.error}",
                        name=cand.name,
                        tool_call_id=cand.call_id,
                    )
                )
                return
            if validated is None:
                return  # 理论不可达：validate 成功时必有 validated
            events.append(
                ToolEvent(
                    event="tool_start",
                    tool_name=cand.name,
                    call_id=cand.call_id,
                    arguments_summary=str(cand.arguments)[:120],
                    status=None,
                    summary=None,
                    duration_ms=None,
                )
            )
            result = await registry.execute(cand.name, validated)
            collected_citations.extend(result.citations)  # G4 citation 数据源
            events.append(
                ToolEvent(
                    event="tool_result",
                    tool_name=cand.name,
                    call_id=cand.call_id,
                    arguments_summary=None,
                    status=result.status,
                    summary=result.error or str(result.data)[:120],
                    duration_ms=result.duration_ms,
                )
            )
            observations.append(f"{cand.name}: {result.data or result.error}")
            messages.append(
                ToolMessage(
                    content=f"[{cand.name}] {result.model_dump_json()}",
                    name=cand.name,
                    tool_call_id=cand.call_id,
                )
            )

        # 并行执行（U-1：一次决策多工具时并行，缩短总延迟）
        await asyncio.gather(*(_run_one(c) for c in state["pending_tool_calls"]))
        # 事件按调用顺序稳定输出（SSE 展示友好）
        events.sort(key=lambda e: e["call_id"])
        # 知识工具引用汇入 state.citations（G4 citation 事件的数据源，M4 修复契约缺口）
        return {
            "tool_events": events,
            "messages": messages,
            "observations": observations,
            "citations": state["citations"] + collected_citations,
            "tool_call_count": len(state["pending_tool_calls"]),
            "pending_tool_calls": [],
        }

    def route_after_model(state: ConversationState) -> str:
        if state["pending_tool_calls"]:
            return (
                "limit"
                if state["tool_call_count"] >= settings.agent_max_tool_calls
                else "tool"
            )
        return "final"

    async def generate_final(state: ConversationState) -> dict:
        return {"final_answer": state["final_answer"] or "（无回答）"}

    async def finalize(state: ConversationState) -> dict:
        memory = state["memory"]
        assert memory is not None, "memory 必须由 load_memory 注入"
        answer = await decider.finalize(
            state["user_message"], memory, state["observations"]
        )
        return {"final_answer": answer}

    async def save_memory(state: ConversationState) -> dict:
        # chat_messages 为业务事实源：助理回答落库；摘要后置触发（不影响回答）
        return {"final_answer": state["final_answer"]}

    g = StateGraph(ConversationState)
    g.add_node("load_memory", load_memory)
    g.add_node("agent_model", agent_model)
    g.add_node("execute_tools", execute_tools)
    g.add_node("generate_final", generate_final)
    g.add_node("finalize", finalize)
    g.add_node("save_memory", save_memory)
    g.add_edge(START, "load_memory")
    g.add_edge("load_memory", "agent_model")
    g.add_conditional_edges(
        "agent_model",
        route_after_model,
        {"tool": "execute_tools", "final": "generate_final", "limit": "finalize"},
    )
    g.add_edge("execute_tools", "agent_model")  # 工具观察后回到模型（ReAct 循环）
    g.add_edge("generate_final", "save_memory")
    g.add_edge("finalize", "save_memory")
    g.add_edge("save_memory", END)
    return g.compile(checkpointer=checkpointer)
