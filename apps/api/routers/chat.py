"""对话路由（Spec 002 §6）：/api/v1/chat + /chat/stream（G4 SSE）。"""

from __future__ import annotations

import json
import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse, ServerSentEvent

from oncall_agent.shared.trace import get_trace_id

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
    memory_mode: Literal["window", "summary"] = "summary"
    knowledge_base_id: str = "kb_default"


@router.post("")
async def chat(request: Request, req: ChatRequest) -> dict:
    """普通对话（FR-API-01）。"""
    svc = request.app.state.container.chat
    result = await svc.chat(
        req.session_id, req.message, req.memory_mode, req.knowledge_base_id
    )
    result["trace_id"] = get_trace_id()
    result["usage"] = None
    return result


@router.get("/{session_id}/messages")
async def chat_history(request: Request, session_id: str) -> dict:
    """会话历史（U-2：前端切页/刷新后可恢复，业务库 chat_messages 为权威来源）。"""
    from oncall_agent.domain.chat import MemoryMode, MessageRole

    c = request.app.state.container
    async with c.session_factory() as db:
        sess = await c.chat._repo.get_session(db, session_id)
        if sess is None:
            return {
                "session_id": session_id,
                "messages": [],
                "memory_mode": MemoryMode.SUMMARY,
            }
        recent = await c.chat._repo.list_recent(db, session_id, 200)
    return {
        "session_id": session_id,
        "memory_mode": sess.memory_mode,
        "messages": [
            {"role": m.role, "content": m.content}
            for m in recent
            if m.role in (MessageRole.USER, MessageRole.ASSISTANT)
        ],
    }


@router.post("/stream")
async def chat_stream(request: Request, req: ChatRequest):
    """SSE 流式对话（FR-API-02 / G4 冻结 schema，M0-V6 验证形态）。"""
    svc = request.app.state.container.chat
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    model = request.app.state.container.settings.llm_provider

    async def gen():
        event_id = 0

        def sse(event: str, data: dict) -> ServerSentEvent:
            nonlocal event_id
            event_id += 1
            return ServerSentEvent(
                json.dumps(data, ensure_ascii=False), event=event, id=str(event_id)
            )

        yield sse(
            "metadata",
            {
                "session_id": req.session_id,
                "trace_id": get_trace_id(),
                "model": model,
                "started_at": started,
            },
        )
        try:
            async for ev in svc.chat_stream(
                req.session_id, req.message, req.memory_mode, req.knowledge_base_id
            ):
                yield sse(ev["event"], ev["data"])
        except Exception as e:  # noqa: BLE001 — error 事件后关闭连接（G4）
            yield sse(
                "error",
                {
                    "code": "INTERNAL_ERROR",
                    "message": str(e),
                    "trace_id": get_trace_id(),
                },
            )
            return

    return EventSourceResponse(
        gen(),
        ping=15,  # G4 冻结：约 15s heartbeat
        ping_message_factory=lambda: ServerSentEvent(
            json.dumps({"t": "hb"}), event="heartbeat"
        ),
    )
