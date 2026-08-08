"""RAG 问答路由（Spec 001 §4.4）。"""

from __future__ import annotations

import time

from fastapi import APIRouter, Request

from oncall_agent.domain.rag import RagAnswer, RagQueryRequest
from oncall_agent.shared.trace import get_trace_id

router = APIRouter(prefix="/api/v1", tags=["rag"])


@router.post("/rag/query")
async def rag_query(request: Request, req: RagQueryRequest) -> dict:
    start = time.monotonic()
    answer: RagAnswer = await request.app.state.container.retrieval.query(req)
    latency_ms = round((time.monotonic() - start) * 1000, 1)
    payload = answer.model_dump()
    payload["trace_id"] = get_trace_id()
    payload["latency_ms"] = latency_ms
    return payload
