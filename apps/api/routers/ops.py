"""运维路由（M3 Plan §9）：tasks 创建/详情/events(SSE)/approve（幂等）。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse, ServerSentEvent

from oncall_agent.shared.errors import DocumentNotFoundError
from oncall_agent.shared.trace import get_trace_id

router = APIRouter(prefix="/api/v1/ops", tags=["ops"])


class CreateTaskRequest(BaseModel):
    source: str = "manual"
    service: str = Field(min_length=1, max_length=64)
    alert_type: str = Field(min_length=1, max_length=64)
    severity: str = "warning"
    description: str = ""
    dry_run: bool = True


class ApproveRequest(BaseModel):
    approver: str = Field(min_length=1, max_length=64)
    decision: str = "approved"


@router.post("/tasks")
async def create_task(request: Request, req: CreateTaskRequest) -> dict:
    task = await request.app.state.container.ops.create_task(
        {**req.model_dump(), "trace_id": get_trace_id()}
    )
    return {"task_id": task.task_id, "status": task.status}


@router.get("/tasks/{task_id}")
async def get_task(request: Request, task_id: str) -> dict:
    task = await request.app.state.container.ops.get_task(task_id)
    if task is None:
        raise DocumentNotFoundError(f"任务不存在: {task_id}")
    return {
        "task_id": task.task_id,
        "service": task.service,
        "alert_type": task.alert_type,
        "severity": task.severity,
        "status": task.status,
        "dry_run": task.dry_run,
        "plan": task.plan,
        "report": task.report,
        "root_cause": task.root_cause,
        "trace_id": task.trace_id,
    }


@router.get("/tasks/{task_id}/events")
async def task_events(request: Request, task_id: str):
    """运维事件流（G4 九类）：GET + EventSource + Last-Event-ID 断点续传（V6 形态）。"""
    svc = request.app.state.container.ops
    task = await svc.get_task(task_id)
    if task is None:
        raise DocumentNotFoundError(f"任务不存在: {task_id}")
    last_id = int(request.headers.get("last-event-id", "0"))

    async def gen():
        events = await svc.get_events(task_id, last_id)
        for ev in events:
            yield ServerSentEvent(
                json.dumps(ev.data, ensure_ascii=False),
                event=ev.event_type,
                id=str(ev.event_id),
            )

    return EventSourceResponse(
        gen(),
        ping=15,  # G4 冻结：约 15s heartbeat
        ping_message_factory=lambda: ServerSentEvent(
            json.dumps({"t": "hb"}), event="heartbeat"
        ),
    )


@router.post("/tasks/{task_id}/approve")
async def approve(request: Request, task_id: str, req: ApproveRequest) -> dict:
    result = await request.app.state.container.ops.approve(
        task_id, req.approver, req.decision
    )
    return result
