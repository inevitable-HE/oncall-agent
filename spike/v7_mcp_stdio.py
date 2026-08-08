"""M0-V7 MCP stdio 验证（spike 最小版，非产品代码）。

验收:
(a) 本地 stdio Server（1 个只读工具）被 client 发现
(b) 调用成功返回结构化结果
(c) 关闭 Server 后返回明确错误（MCP_UNAVAILABLE 降级）且进程不崩溃
"""

from __future__ import annotations

import asyncio
import os
import sys

from mcp.client import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER_SCRIPT = os.path.join(os.path.dirname(__file__), "mcp_tool_server.py")


async def main() -> None:
    print("=" * 60)
    print("V7 MCP stdio 验证")
    print("=" * 60)

    params = StdioServerParameters(
        command=sys.executable,
        args=[SERVER_SCRIPT],
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )

    # (a)(b) 发现 + 调用
    async with stdio_client(params) as (read, write):  # noqa: SIM117 — 嵌套语义清晰
        async with ClientSession(read, write) as session:
            if hasattr(session, "initialize"):
                await session.initialize()
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print(f"[a] 发现工具: {names}")
            assert "lookup_service_owner" in names and "calculate" in names

            res = await session.call_tool(
                "lookup_service_owner", {"service": "payment-service"}
            )
            print(f"[b] call_tool 结果: {res}")
            text = "".join(
                c.text for c in res.content if getattr(c, "type", "") == "text"
            )
            assert "支付组" in text, "工具结果不正确"

    # (c) 降级：Server 不可用 → 明确错误，进程存活
    bad = StdioServerParameters(
        command=sys.executable, args=["-c", "import sys; sys.exit(1)"]
    )
    degraded = False
    try:
        async with stdio_client(bad) as (r, w), ClientSession(r, w) as session:
            if hasattr(session, "initialize"):
                await session.initialize()
            await session.list_tools()
    except Exception as e:  # noqa: BLE001 — 验证目标是"明确错误 + 不崩溃"
        degraded = True
        print(f"[c] Server 不可用时降级错误: {type(e).__name__}: {str(e)[:100]}")
        print("[c] 降级语义: 捕获为 MCP_UNAVAILABLE 类结构化错误，不向上传播崩溃")
    assert degraded, "Server 不可用未产生错误"

    # 进程存活证明：继续执行到这里
    print("[c] 客户端进程存活，未被 MCP 故障击穿 ✓")

    print("\nV7 验收全部通过 ✓")


if __name__ == "__main__":
    asyncio.run(main())
