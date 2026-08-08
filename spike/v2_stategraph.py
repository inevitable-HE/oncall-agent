"""M0-V2 LangGraph StateGraph 验证（spike 最小版，非产品代码）。

验收:
(a) 最小图（≥2 节点 + 条件边 + 循环）运行成功
(b) 状态正确合并（含 reducer 字段）
(c) 循环上限触发后正常终止
(d) 记录当前官方 API 形态 → 影响 ADR-002（显式 StateGraph 可行性）
"""

from __future__ import annotations

from operator import add
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph


class LoopState(TypedDict):
    """最小图状态：counter 用 reducer 合并，trace 累积节点路径。"""

    counter: Annotated[int, add]
    trace: Annotated[list[str], add]
    final_note: str | None


MAX_LOOPS = 3


def node_plan(state: LoopState) -> dict:
    """模拟 Planner 节点。"""
    return {"counter": 1, "trace": ["plan"]}


def node_execute(state: LoopState) -> dict:
    """模拟 Executor 节点。"""
    return {"counter": 1, "trace": ["execute"]}


def route(state: LoopState) -> str:
    """条件边：循环上限到达后终止。"""
    return "end" if state["counter"] >= MAX_LOOPS * 2 else "execute"


def node_finalize(state: LoopState) -> dict:
    return {"final_note": f"counter={state['counter']}, 已到循环上限"}


def main() -> None:
    print("=" * 60)
    print("V2 LangGraph StateGraph 验证")
    print("=" * 60)

    g = StateGraph(LoopState)
    g.add_node("plan", node_plan)
    g.add_node("execute", node_execute)
    g.add_node("finalize", node_finalize)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", route, {"execute": "execute", "end": "finalize"})
    g.add_edge("execute", "plan")  # 形成循环: plan → execute → plan ...
    g.add_edge("finalize", END)

    app = g.compile()

    print("[a] 图结构（拓扑）: 1.x 的 Graph.nodes / Graph.edges")
    gr = app.get_graph()
    print(f"    nodes: {list(gr.nodes.keys())}")
    for e in gr.edges:
        print(f"    edge: {e.source} -> {e.target} (conditional={e.conditional})")
    assert {"plan", "execute", "finalize"} <= set(gr.nodes.keys())

    # (b)(c) 运行 + 状态合并 + 循环上限
    result = app.invoke({"counter": 0, "trace": [], "final_note": None})
    # counter=7 = plan×4 + execute×3（第 4 次 plan 后 route 判定 ≥6 触发终止）
    print(
        f"[b] 状态合并: counter={result['counter']}（reducer add: plan×4 + execute×3）"
    )
    print(f"[b] trace={result['trace']}")
    print(f"[c] 终止: final_note={result['final_note']!r}")
    assert result["final_note"] is not None, "未到达终止节点"
    assert len(result["trace"]) >= MAX_LOOPS * 2, "循环未按上限终止"

    # 流式输出（可观测性：逐步观察节点执行）
    print("[d] stream 逐步输出:")
    events = list(app.stream({"counter": 0, "trace": [], "final_note": None}))
    for ev in events:
        print(f"    {ev}")
    print(f"[d] 共 {len(events)} 个事件块")
    assert len(events) > 0

    print("\nV2 验收全部通过 ✓")


if __name__ == "__main__":
    main()
