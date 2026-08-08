"""健康检查（V1 结论：无 key/依赖不可用时 degraded 而非崩溃）。"""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

router = APIRouter(tags=["health"])


async def _readiness(request: Request) -> dict:
    c = request.app.state.container
    issues: list[str] = []
    ok_model, reason_model = c.factory.readiness()
    if not ok_model:
        issues.append(reason_model)

    try:
        async with c.session_factory() as db:
            await db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        issues.append("degraded: 数据库不可用")
    if not c.milvus.ping():
        issues.append("degraded: Milvus 不可用")
    if issues:
        return {"status": "degraded", "detail": "; ".join(issues)}
    return {"status": "ready", "detail": "ok"}


@router.get("/health/live")
async def live() -> dict:
    return {"status": "alive"}


@router.get("/health/ready")
async def ready(request: Request) -> dict:
    return await _readiness(request)


@router.get("/health")
async def health(request: Request) -> dict:
    """别名：返回与 /health/ready 一致的组合状态（执行约束：GET /health 优先）。"""
    return await _readiness(request)
