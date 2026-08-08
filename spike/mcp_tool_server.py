"""M0-V7 MCP stdio Server（作为子进程被 v7 客户端拉起，非产品代码）。

mcp 2.0 规范高层用法：MCPServer + add_tool + run_stdio_async。
"""
from __future__ import annotations

import asyncio

from mcp.server.mcpserver import MCPServer

server = MCPServer(name="spike-mcp", title="M0 V7 spike MCP server", version="0.1.0")

SERVICE_OWNERS = {
    "order-service": "订单组",
    "payment-service": "支付组",
    "inventory-service": "库存组",
}


def lookup_service_owner(service: str) -> dict:
    """按服务名查询负责人（只读工具）。"""
    if service not in SERVICE_OWNERS:
        return {"found": False, "owner": None}
    return {"found": True, "owner": SERVICE_OWNERS[service]}


def calculate(expression: str) -> str:
    """安全计算器（只读工具）。"""
    safe = expression.replace(" ", "")
    if not all(c in "0123456789+-*/()." for c in safe):
        raise ValueError(f"非法表达式字符: {expression}")
    return f"{eval(safe, {'__builtins__': {}}, {}):.2f}"  # noqa: S307 — 已白名单校验


server.add_tool(lookup_service_owner, name="lookup_service_owner", description="按服务名查询负责人（只读）")
server.add_tool(calculate, name="calculate", description="安全计算器（只读）")

if __name__ == "__main__":
    asyncio.run(server.run_stdio_async())
