"""ToolRegistry（Spec 002 §2 Tool Lifecycle，V4 结论产品化）。

- 白名单 + Pydantic 校验 + 超时守卫 + 统一 ToolResult，绝不异常出图
- 预留 <server>.<tool> 命名空间（M3 MCP 接入）
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from oncall_agent.tools.schemas import ToolMetadata, ToolResult


class ToolFn(Protocol):
    """工具函数协议：输入为 args_schema 校验后的模型实例。"""

    args_schema: type[BaseModel]

    async def __call__(self, args: BaseModel) -> ToolResult: ...


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolFn] = {}
        self._meta: dict[str, ToolMetadata] = {}

    def register(self, tool: Any, meta: ToolMetadata) -> None:
        # 类型放宽：契约由 validate() 运行时校验 args_schema 保证（U-15~17 覆盖）
        if meta.name in self._tools:
            raise ValueError(f"重复注册: {meta.name}")
        self._tools[meta.name] = tool
        self._meta[meta.name] = meta

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def metadata(self, name: str) -> ToolMetadata:
        return self._meta[name]

    async def validate(
        self, name: str, args: dict
    ) -> tuple[BaseModel | None, ToolResult | None]:
        """校验阶段：通过返回 (validated, None)；失败返回 (None, ToolResult[validation_error])。

        拆分目的（实现约束 1）：tool_start 事件必须在校验通过、实际执行前发射——
        图节点先 validate，通过后才发 tool_start 并 execute。
        """
        tool = self._tools.get(name)
        if tool is None:
            return None, ToolResult(
                tool_name=name,
                status="validation_error",
                error=f"TOOL_NOT_FOUND: {name}",
            )
        schema = getattr(tool, "args_schema", None)
        if schema is None:
            return None, ToolResult(
                tool_name=name,
                status="validation_error",
                error=f"工具缺少 args_schema: {name}",
            )
        try:
            validated = schema.model_validate(args)
            return validated, None
        except ValidationError as e:
            errors: list[ErrorDetails] = e.errors(include_url=False)
            return None, ToolResult(
                tool_name=name,
                status="validation_error",
                error="; ".join(
                    f"{err.get('loc')}: {err.get('msg')}" for err in errors
                ),
            )

    async def execute(self, name: str, validated: BaseModel) -> ToolResult:
        """执行阶段（超时守卫）→ 统一 ToolResult（四态，不抛异常）。"""
        start = time.monotonic()
        tool = self._tools[name]

        def _finish(result: ToolResult) -> ToolResult:
            result.duration_ms = int((time.monotonic() - start) * 1000)
            return result

        try:
            result = await asyncio.wait_for(
                tool(validated), timeout=self._meta[name].timeout_seconds
            )
            return _finish(result)
        except TimeoutError:
            return _finish(
                ToolResult(tool_name=name, status="timeout", error="TOOL_TIMEOUT")
            )
        except Exception as e:  # noqa: BLE001 — 工具内部错误归一为结构化 error
            return _finish(ToolResult(tool_name=name, status="error", error=str(e)))

    async def validate_and_invoke(self, name: str, args: dict) -> ToolResult:
        """校验 → 执行 → 统一 ToolResult（便捷入口，测试/无 SSE 场景）。"""
        validated, err = await self.validate(name, args)
        if err is not None or validated is None:
            return err or ToolResult(
                tool_name=name, status="validation_error", error="参数无效"
            )
        return await self.execute(name, validated)
