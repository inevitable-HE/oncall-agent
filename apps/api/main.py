"""FastAPI 入口（执行约束：先 vertical slice 端点 + 统一错误体系，不做过度框架）。"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from apps.api.dependencies import AppContainer
from apps.api.routers import chat, documents, health, ops, rag
from oncall_agent.config import Settings
from oncall_agent.shared.errors import OnCallError
from oncall_agent.shared.redact import redact_secrets
from oncall_agent.shared.trace import AsgiTraceMiddleware, get_trace_id


def create_app(settings: Settings | None = None) -> FastAPI:
    """应用工厂：测试可注入自定义 Settings（隔离 DB/Milvus）。"""
    app = FastAPI(title="OnCall Agent", version="0.1.0")
    app.state.container = AppContainer(settings or Settings())
    app.add_middleware(AsgiTraceMiddleware)
    app.include_router(documents.router)
    app.include_router(rag.router)
    app.include_router(chat.router)
    app.include_router(ops.router)
    app.include_router(health.router)

    # ---- 统一错误体系（Spec 001 §6：envelope {error:{code,message,trace_id}}）----
    @app.exception_handler(OnCallError)
    async def oncall_error_handler(request: Request, exc: OnCallError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={
                "error": {
                    "code": exc.code,
                    "message": redact_secrets(exc.message),
                    "trace_id": get_trace_id(),
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "请求参数非法",
                    "trace_id": get_trace_id(),
                    "detail": exc.errors(),
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logging.getLogger("oncall_agent.error").exception(
            "未处理异常（已脱敏）", exc_info=exc
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "服务内部错误",
                    "trace_id": get_trace_id(),
                }
            },
        )

    @app.on_event("startup")
    async def startup() -> None:
        c = app.state.container
        os.makedirs(c.settings.upload_dir, exist_ok=True)
        try:
            c.milvus.ensure_collection(c.factory.embedding_dim())
        except Exception as e:  # noqa: BLE001 — NFR-04：依赖不可用时 degraded 而非崩溃
            logging.getLogger("oncall_agent.startup").warning(
                "Milvus 初始化失败（/health 将标记 degraded）: %s", e
            )

    return app


app = create_app()
