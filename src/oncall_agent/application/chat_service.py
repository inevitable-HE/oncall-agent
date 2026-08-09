"""ChatService（Spec 002 §6）：会话编排、图运行、消息持久化、SSE 事件流。"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator

from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from oncall_agent.agents.conversation.decider import ModelDecider, StubDecider
from oncall_agent.agents.conversation.graph import make_graph
from oncall_agent.agents.conversation.memory import MemoryService
from oncall_agent.config import Settings
from oncall_agent.domain.chat import ChatMessageEntity, ChatSessionEntity, MemoryMode
from oncall_agent.infrastructure.db.repository import ChatRepository
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.shared.errors import DocumentParseError
from oncall_agent.shared.ids import new_id
from oncall_agent.tools.chat_tools import (
    CalculateTool,
    KnowledgeTool,
    ServiceStatusTool,
)
from oncall_agent.tools.registry import ToolRegistry
from oncall_agent.tools.schemas import ToolMetadata


class ChatService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        factory: ModelFactory,
        retrieval=None,  # RetrievalService（容器注入）
        checkpointer=None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._repo = ChatRepository()
        self._memory = MemoryService(settings)
        self._registry = self._build_registry(retrieval)
        self._decider: ModelDecider = (
            StubDecider(settings)
            if settings.llm_provider == "fake"
            else self._llm_decider(factory)
        )
        self._graph = make_graph(
            settings,
            self._memory,
            self._registry,
            self._decider,
            checkpointer=checkpointer or MemorySaver(),
        )

    def _build_registry(self, retrieval) -> ToolRegistry:
        reg = ToolRegistry()
        reg.register(
            KnowledgeTool(retrieval),
            ToolMetadata(
                name="query_knowledge_base",
                category="knowledge",
                side_effect="read",
                risk_level="low",
                timeout_seconds=30,
            ),
        )
        reg.register(
            CalculateTool(),
            ToolMetadata(
                name="calculate",
                category="diagnostic",
                side_effect="read",
                risk_level="low",
                timeout_seconds=5,
            ),
        )
        reg.register(
            ServiceStatusTool(),
            ToolMetadata(
                name="get_service_status",
                category="diagnostic",
                side_effect="read",
                risk_level="low",
                timeout_seconds=5,
            ),
        )
        return reg

    def _llm_decider(self, factory: ModelFactory):
        from oncall_agent.agents.conversation.decider import LLMDecider

        return LLMDecider(self._settings, factory)

    async def chat(
        self, session_id: str, message: str, memory_mode: str, kb: str
    ) -> dict:
        if kb != self._settings.kb_default:
            raise DocumentParseError(
                f"知识库不存在: {kb}（P0 仅支持 {self._settings.kb_default}）"
            )
        start = time.monotonic()
        async with self._session_factory() as db:
            session = await self._ensure_session(db, session_id, memory_mode)
            await self._repo.append_message(
                db,
                ChatMessageEntity(
                    message_id=new_id("msg"),
                    session_id=session_id,
                    role="user",
                    content=message,
                ),
            )
            memory = await self._memory.load(db, session)
            await db.commit()
        state = await self._run_graph(session_id, message, memory)
        async with self._session_factory() as db:
            await self._repo.append_message(
                db,
                ChatMessageEntity(
                    message_id=new_id("msg"),
                    session_id=session_id,
                    role="assistant",
                    content=state["final_answer"] or "",
                ),
            )
            sess_after = await self._repo.get_session(db, session_id)
            if sess_after:
                await self._memory.maybe_summarize(db, sess_after)
            await db.commit()
        return {
            "answer": state["final_answer"] or "",
            "citations": [c.model_dump() for c in state["citations"]],
            "tool_calls": self._tool_calls_summary(state["tool_events"]),
            "latency_ms": round((time.monotonic() - start) * 1000, 1),
        }

    async def chat_stream(
        self, session_id: str, message: str, memory_mode: str, kb: str
    ) -> AsyncIterator[dict]:
        """SSE 事件流（G4 schema）：metadata 由 API 层发射；此处产出 token/tool/citation/done。"""
        if kb != self._settings.kb_default:
            raise DocumentParseError(
                f"知识库不存在: {kb}（P0 仅支持 {self._settings.kb_default}）"
            )
        async with self._session_factory() as db:
            session = await self._ensure_session(db, session_id, memory_mode)
            await self._repo.append_message(
                db,
                ChatMessageEntity(
                    message_id=new_id("msg"),
                    session_id=session_id,
                    role="user",
                    content=message,
                ),
            )
            memory = await self._memory.load(db, session)
            await db.commit()

        seen_events = 0
        seen_citations = 0
        answer_text = ""
        async for state in self._graph.astream(
            {
                "session_id": session_id,
                "messages": [],
                "memory": memory,
                "user_message": message,
                "pending_tool_calls": [],
                "tool_call_count": 0,
                "tool_events": [],
                "citations": [],
                "observations": [],
                "final_answer": None,
            },
            config={"configurable": {"thread_id": session_id}},
            stream_mode="values",
        ):
            for ev in state.get("tool_events", [])[seen_events:]:
                seen_events += 1
                if ev["event"] == "tool_start":
                    yield {
                        "event": "tool_start",
                        "data": {
                            "tool_name": ev["tool_name"],
                            "call_id": ev["call_id"],
                            "arguments_summary": ev["arguments_summary"],
                        },
                    }
                else:
                    yield {
                        "event": "tool_result",
                        "data": {
                            "tool_name": ev["tool_name"],
                            "call_id": ev["call_id"],
                            "status": ev["status"],
                            "summary": ev["summary"],
                            "duration_ms": ev["duration_ms"],
                        },
                    }
            for c in state.get("citations", [])[seen_citations:]:
                seen_citations += 1
                yield {"event": "citation", "data": c.model_dump()}
            answer = state.get("final_answer") or ""
            if answer != answer_text:
                chunk = answer[len(answer_text) :]
                answer_text = answer
                # token 流：最终回答确定性切块（4 字符）
                for i in range(0, len(chunk), 4):
                    yield {"event": "token", "data": {"text": chunk[i : i + 4]}}

        async with self._session_factory() as db:
            await self._repo.append_message(
                db,
                ChatMessageEntity(
                    message_id=new_id("msg"),
                    session_id=session_id,
                    role="assistant",
                    content=answer_text,
                ),
            )
            sess_after = await self._repo.get_session(db, session_id)
            if sess_after:
                await self._memory.maybe_summarize(db, sess_after)
            await db.commit()
        yield {
            "event": "done",
            "data": {
                "resource_url": f"/api/v1/chat/{session_id}",
                "usage": None,
                "duration_ms": 0,
            },
        }

    async def _ensure_session(
        self, db: AsyncSession, session_id: str, memory_mode: str
    ) -> ChatSessionEntity:
        session = await self._repo.get_session(db, session_id)
        if session is None:
            mode = (
                memory_mode
                if memory_mode in (MemoryMode.WINDOW, MemoryMode.SUMMARY)
                else self._settings.memory_mode
            )
            session = ChatSessionEntity(session_id=session_id, memory_mode=mode)
            await self._repo.create_session(db, session)
        return session

    async def _run_graph(self, session_id: str, message: str, memory) -> dict:
        result = await self._graph.ainvoke(
            {
                "session_id": session_id,
                "messages": [],
                "memory": memory,
                "user_message": message,
                "pending_tool_calls": [],
                "tool_call_count": 0,
                "tool_events": [],
                "citations": [],
                "observations": [],
                "final_answer": None,
            },
            config={"configurable": {"thread_id": session_id}},
        )
        return result

    @staticmethod
    def _tool_calls_summary(events: list[dict]) -> list[dict]:
        out = []
        for ev in events:
            if ev["event"] == "tool_start":
                out.append({"name": ev["tool_name"], "status": "running"})
            else:
                for item in out:
                    if item["name"] == ev["tool_name"] and item["status"] == "running":
                        item["status"] = ev["status"]
        return out
