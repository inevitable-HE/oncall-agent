"""MCP 工具接入（M3 Plan §8，评审决策 5）：经 ToolRegistry 注册与治理。

- 启动发现：stdio 连接 → list_tools → inputSchema 动态构建 Pydantic →
  <server>.<tool> 命名空间注册（MCP 工具默认只读，写权限由 PolicyEngine 决定）
- Server 不可用 → 记录日志并降级（health 标注），不崩溃（FR-MCP-01）
- 错误归一化：MCP 异常（anyio ExceptionGroup 等）在包装层转 ToolResult.error
- 未来替换：CMDB / PagerDuty / Kubernetes 等真实 MCP Server 只需替换 command/args，
  Registry 契约不变（M3 实现要求 2）
"""

from __future__ import annotations

import logging
import os
from typing import Any

from pydantic import BaseModel, create_model

from oncall_agent.config import Settings
from oncall_agent.tools.registry import ToolRegistry
from oncall_agent.tools.schemas import ToolMetadata, ToolResult

logger = logging.getLogger("oncall_agent.mcp")


class McpTool:
    """MCP 工具包装：inputSchema → Pydantic 动态模型；每次调用按需重连 stdio（本地 server 廉价、健壮）。"""

    def __init__(
        self, server_name: str, tool_name: str, server_params, input_schema: dict
    ) -> None:  # type: ignore[no-untyped-def]
        self.server_name = server_name
        self.tool_name = tool_name
        self._params = server_params
        self.name = f"{server_name}.{tool_name}"
        self.args_schema = _schema_to_model(tool_name, input_schema)

    async def __call__(self, args: BaseModel) -> ToolResult:
        try:
            from mcp import ClientSession
            from mcp.client.stdio import stdio_client

            async with stdio_client(self._params) as (read, write):  # noqa: SIM117
                async with ClientSession(read, write) as session:
                    if hasattr(session, "initialize"):
                        await session.initialize()
                    res = await session.call_tool(self.tool_name, args.model_dump())
                    text = "".join(
                        str(getattr(c, "text", "") or "") for c in res.content
                    )
                    return ToolResult(
                        tool_name=self.name,
                        status="success",
                        data={"result": text[:500]},
                    )  # 输出截断（§10.4）
        except Exception as e:  # noqa: BLE001 — 归一化为结构化错误
            return ToolResult(
                tool_name=self.name, status="error", error=f"MCP_UNAVAILABLE: {e}"
            )


def _schema_to_model(name: str, schema: dict) -> type[BaseModel]:
    """MCP inputSchema → Pydantic 模型（properties/required）。"""
    props = schema.get("properties", {}) or {}
    fields: dict[str, Any] = {}
    required = set(schema.get("required", []) or [])
    for fname, fspec in props.items():
        ftype: Any = str
        if fspec.get("type") == "integer":
            ftype = int
        elif fspec.get("type") == "number":
            ftype = float
        elif fspec.get("type") == "boolean":
            ftype = bool
        fields[fname] = (ftype, ... if fname in required else None)
    return create_model(f"McpInput_{name}", **fields)


async def register_mcp_tools(registry: ToolRegistry, settings: Settings) -> list[str]:
    """连接本地 stdio MCP Server 并注册工具；失败降级返回空列表（不崩溃）。"""
    if not settings.mcp_server_command:
        return []
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=settings.mcp_server_command,
            args=settings.mcp_server_args,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        async with stdio_client(params) as (read, write):  # noqa: SIM117
            async with ClientSession(read, write) as session:
                if hasattr(session, "initialize"):
                    await session.initialize()
                tools = await session.list_tools()
                registered: list[str] = []
                for t in tools.tools:
                    # MCP 2.0 Tool 属性为 input_schema（snake_case）
                    schema = (
                        getattr(t, "input_schema", None)
                        or getattr(t, "inputSchema", None)
                        or {}
                    )
                    wrapped = McpTool("spike-mcp", t.name, params, schema)
                    registry.register(
                        wrapped,
                        ToolMetadata(
                            name=wrapped.name,
                            category="mcp",
                            side_effect="read",  # MCP 工具默认只读（评审决策 5）
                            risk_level="low",
                            timeout_seconds=settings.ops_tool_timeout_seconds,
                        ),
                    )
                    registered.append(wrapped.name)
                return registered
    except Exception as e:  # noqa: BLE001 — 降级不崩溃（FR-MCP-01）
        logger.warning("MCP Server 不可用，跳过注册（health 将标注 degraded）: %s", e)
        return []
