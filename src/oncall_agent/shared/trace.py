"""请求级 trace_id 中间件 + JSON 结构化日志（NFR-03）。"""

from __future__ import annotations

import contextvars
import json
import logging
import time

from oncall_agent.shared.ids import new_trace_id
from oncall_agent.shared.redact import redact_secrets

_trace_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")


def get_trace_id() -> str:
    return _trace_var.get()


class TraceMiddleware:
    """为每个 HTTP 请求生成 trace_id：注入 contextvar、响应头 X-Trace-Id、结构化访问日志。"""

    async def __call__(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        if scope["type"] != "http":
            await self._call_next(scope, receive, send)
            return

        trace_id = new_trace_id()
        token = _trace_var.set(trace_id)
        start = time.monotonic()
        status_holder: dict[str, int] = {"status": 0}

        async def send_wrapper(message) -> None:  # type: ignore[no-untyped-def]
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-trace-id", trace_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self._call_next(scope, receive, send_wrapper)
        finally:
            latency_ms = (time.monotonic() - start) * 1000
            logging.getLogger("oncall_agent.access").info(
                redact_secrets(
                    json.dumps(
                        {
                            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "level": "INFO",
                            "trace_id": trace_id,
                            "method": scope.get("method"),
                            "path": scope.get("path"),
                            "status": status_holder["status"],
                            "latency_ms": round(latency_ms, 1),
                        },
                        ensure_ascii=False,
                    )
                )
            )
            _trace_var.reset(token)

    async def _call_next(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        # 最小 ASGI 透传：无 app 实例时直接进入下一层（FastAPI 在构造时追加本中间件）
        raise NotImplementedError


class AsgiTraceMiddleware(TraceMiddleware):
    """适配 FastAPI 的中间件形态。"""

    def __init__(self, app) -> None:  # type: ignore[no-untyped-def]
        self.app = app

    async def _call_next(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        await self.app(scope, receive, send)
