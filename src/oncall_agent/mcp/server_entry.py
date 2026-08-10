"""本地 MCP stdio Server 入口（M0-V7 形态，MCP SDK 2.0：MCPServer + run_stdio_async）。

P0 最小验证：lookup_service_owner（只读）。
未来可替换为真实 CMDB / PagerDuty / Kubernetes 等 MCP Server——ToolRegistry 的
<server>.<tool> 命名空间与 Tool contract 保持不变（M3 实现要求 2）。
"""

from __future__ import annotations

import asyncio

from mcp.server.mcpserver import MCPServer

server = MCPServer(name="spike-mcp", title="OnCall 本地 MCP server", version="0.1.0")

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


server.add_tool(
    lookup_service_owner,
    name="lookup_service_owner",
    description="按服务名查询负责人（只读）",
)

if __name__ == "__main__":
    asyncio.run(server.run_stdio_async())
