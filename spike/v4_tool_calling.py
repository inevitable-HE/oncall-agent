"""M0-V4 Tool Calling 验证（spike 最小版，非产品代码）。

验收:
(a) ToolRegistry 注册 1 个工具（Pydantic schema），图中调用成功
(b) 非法参数返回结构化校验错误不崩溃
(c) 记录当前 tool-calling 推荐 API 形态（为 M2 图结构提供证据）
"""

from __future__ import annotations

from typing import Literal, TypedDict

from langchain_core.tools import BaseTool, tool
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError


class ToolMetadata(BaseModel):
    """与设计 §9.3 一致的元数据（spike 最小版）。"""

    name: str
    category: Literal["knowledge", "diagnostic", "action", "mcp"]
    side_effect: Literal["none", "read", "write"]
    risk_level: Literal["low", "medium", "high"]
    timeout_seconds: int


class CalculateInput(BaseModel):
    expression: str = Field(description="只允许数字、+ - * / 和括号的表达式")
    scale: int = Field(default=2, ge=0, le=6, description="小数位数 0-6")


@tool(args_schema=CalculateInput)
def calculate(expression: str, scale: int = 2) -> str:
    """安全计算器：确定性工具示例。"""
    safe = expression.replace(" ", "")
    if not all(c in "0123456789+-*/()." for c in safe):
        raise ValueError(f"非法表达式字符: {expression}")
    return f"{eval(safe, {'__builtins__': {}}, {}):.{scale}f}"


class ToolRegistry:
    """统一注册表（spike 最小版）：注册 + 校验 + 调用。"""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}
        self._meta: dict[str, ToolMetadata] = {}

    def register(self, t: BaseTool, meta: ToolMetadata) -> None:
        if meta.name in self._tools:
            raise ValueError(f"重复注册: {meta.name}")
        self._tools[meta.name] = t
        self._meta[meta.name] = meta

    def get(self, name: str) -> BaseTool:
        if name not in self._tools:
            raise KeyError(f"TOOL_NOT_FOUND: {name}")
        return self._tools[name]

    def metadata(self, name: str) -> ToolMetadata:
        return self._meta[name]

    def validate_and_invoke(self, name: str, args: dict) -> dict:
        """Pydantic 参数校验 → 调用 → 结构化结果或结构化错误（不崩溃）。"""
        try:
            tool = self.get(name)
            validated = tool.args_schema.model_validate(args)
        except (KeyError, ValidationError) as e:
            return {
                "tool": name,
                "status": "validation_error",
                "errors": [str(e)],
            }
        try:
            # 1.x: invoke 需 dict（模型实例已由 args_schema 校验通过）
            result = tool.invoke(validated.model_dump())
            return {"tool": name, "status": "success", "result": result}
        except Exception as e:  # noqa: BLE001 — 工具错误转为结构化观察
            return {"tool": name, "status": "error", "error": str(e)}


class AgentState(TypedDict):
    calls: list[dict]


def agent_node(state: AgentState) -> dict:
    # 模拟"模型选择了工具"后的执行：经 Registry 校验并调用
    return {
        "calls": [
            registry.validate_and_invoke(
                "calculate", {"expression": "1.5*4+2", "scale": 2}
            ),
            registry.validate_and_invoke("calculate", {"expression": "abc"}),
            registry.validate_and_invoke("calculate", {"scale": 8}),  # ge/le 越界
            registry.validate_and_invoke("no_such_tool", {}),
        ]
    }


registry = ToolRegistry()
registry.register(
    calculate,
    ToolMetadata(
        name="calculate",
        category="diagnostic",
        side_effect="read",
        risk_level="low",
        timeout_seconds=5,
    ),
)


def main() -> None:
    print("=" * 60)
    print("V4 Tool Calling 验证")
    print("=" * 60)

    # (a) 注册 + 图中调用成功
    g = StateGraph(AgentState)
    g.add_node("agent", agent_node)
    g.add_edge(START, "agent")
    g.add_edge("agent", END)
    app = g.compile()
    result = app.invoke({"calls": []})
    print("[a] 工具调用链（注册→校验→执行→返回）:")
    for call in result["calls"]:
        print(f"    {call}")
    assert result["calls"][0]["status"] == "success", "正常参数调用失败"

    # (b) 非法参数 → 结构化错误（两层：schema 校验 + 工具业务校验），不抛异常
    assert result["calls"][1]["status"] == "error", "业务非法表达式未结构化拦截"
    assert result["calls"][2]["status"] == "validation_error", "scale 越界未拦截"
    assert result["calls"][3]["status"] == "validation_error", "未知工具未拦截"
    print(
        "[b] 非法参数两层拦截均返回结构化结果：schema 层 validation_error"
        "（缺失/越界/未知工具）、业务层 error（白名单字符），无异常崩溃 ✓"
    )

    # (c) 记录官方 tool-calling API 形态（供 M2 决策）
    import langgraph.prebuilt
    from langchain import agents as lc_agents
    from langchain_openai import ChatOpenAI

    m = ChatOpenAI(
        model_name="deepseek-chat", openai_api_base="x", openai_api_key="sk-x"
    )
    bound = m.bind_tools([calculate])
    print(f"[c] bind_tools 构建成功: {type(bound).__name__}")
    print(
        f"[c] langgraph.prebuilt 可用 Agent API: "
        f"create_react_agent={hasattr(langgraph.prebuilt, 'create_react_agent')}, "
        f"ToolNode={hasattr(langgraph.prebuilt, 'ToolNode')}"
    )
    print(
        f"[c] langchain.agents.create_agent 存在: {hasattr(lc_agents, 'create_agent')}"
    )
    print(
        "[c] 结论: 1.x 推荐 bind_tools 绑定 Schema 到模型；图内执行走 ToolRegistry"
        "（validate_and_invoke 统一校验）；Agent 快速构建可用 langchain.agents.create_agent"
        " 或 langgraph.prebuilt.create_react_agent，但 ADR-002 显式 StateGraph 路径"
        "已验证可用（V2/V4 组合），M2 决策时将三者在同一数据集上对照后确定"
    )

    print("\nV4 验收全部通过 ✓")


if __name__ == "__main__":
    main()
