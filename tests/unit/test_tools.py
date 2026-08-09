"""U-15~17：ToolRegistry 四态 / duration / ToolResult 契约（Spec 002 §8.1）。"""

from __future__ import annotations

import asyncio

from pydantic import BaseModel

from oncall_agent.tools.chat_tools import CalculateTool, ServiceStatusTool
from oncall_agent.tools.registry import ToolRegistry
from oncall_agent.tools.schemas import ToolMetadata, ToolResult


def _registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(
        CalculateTool(),
        ToolMetadata(
            name="calculate",
            category="diagnostic",
            side_effect="read",
            risk_level="low",
            timeout_seconds=5,
        ),
    )
    reg.register(
        ServiceStatusTool(),
        ToolMetadata(
            name="get_service_status",
            category="diagnostic",
            side_effect="read",
            risk_level="low",
            timeout_seconds=5,
        ),
    )
    return reg


def test_u15_four_states_structured() -> None:
    reg = _registry()

    r1 = asyncio.run(
        reg.validate_and_invoke("calculate", {"expression": "2*3", "scale": 1})
    )
    assert r1.status == "success" and r1.data == {"result": "6.0"}

    r2 = asyncio.run(reg.validate_and_invoke("calculate", {"expression": "abc"}))
    assert r2.status == "error" and "非法" in r2.error

    r3 = asyncio.run(reg.validate_and_invoke("calculate", {"scale": 9}))
    assert r3.status == "validation_error"

    r4 = asyncio.run(reg.validate_and_invoke("no_such_tool", {}))
    assert r4.status == "validation_error" and "TOOL_NOT_FOUND" in r4.error

    r5 = asyncio.run(
        reg.validate_and_invoke("get_service_status", {"service": "unknown-svc"})
    )
    assert r5.status == "error" and "未知服务" in r5.error


def test_u16_duration_and_timeout() -> None:
    class SlowInput(BaseModel):
        pass

    async def slow_tool(args):
        await asyncio.sleep(5)
        return ToolResult(tool_name="slow", status="success")

    slow_tool.args_schema = SlowInput  # type: ignore[attr-defined]
    reg = ToolRegistry()
    reg.register(
        slow_tool,  # type: ignore[arg-type]
        ToolMetadata(
            name="slow",
            category="diagnostic",
            side_effect="read",
            risk_level="low",
            timeout_seconds=1,
        ),
    )
    r = asyncio.run(reg.validate_and_invoke("slow", {}))
    assert r.status == "timeout" and r.duration_ms >= 900


def test_u17_toolresult_contract_shape() -> None:
    r = ToolResult(tool_name="t", status="success", data={"k": 1}, duration_ms=5)
    d = r.model_dump()
    assert set(d.keys()) == {
        "tool_name",
        "status",
        "data",
        "error",
        "duration_ms",
        "citations",
    }
    assert r.status in ("success", "validation_error", "error", "timeout")


def test_validate_split_for_tool_start() -> None:
    """实现约束 1：validate 与 execute 分离，tool_start 只在校验通过后发射。"""
    reg = _registry()
    # schema 层校验失败（scale 越界）→ 不执行、不发 tool_start
    validated, err = asyncio.run(
        reg.validate("calculate", {"expression": "2+2", "scale": 9})
    )
    assert validated is None and err is not None
    assert err.status == "validation_error"

    # 'abc' 通过 schema 校验（业务白名单在工具内执行时拒绝）→ validate 通过、execute 返回 error
    validated2, err2 = asyncio.run(reg.validate("calculate", {"expression": "abc"}))
    assert validated2 is not None and err2 is None
    result = asyncio.run(reg.execute("calculate", validated2))
    assert result.status == "error" and "非法" in result.error
