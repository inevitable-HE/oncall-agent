"""M0-V3 Checkpoint 验证（spike 最小版，非产品代码）。

验收:
(a) InMemorySaver 下 interrupt 后 resume 继续执行到 End
(b) AsyncSqliteSaver 同场景通过且 checkpoint 文件落盘可见
(c) 记录当前官方恢复 API 用法（interrupt / Command(resume=...)）
"""

from __future__ import annotations

import asyncio
import os
from operator import add
from typing import Annotated, TypedDict

# langgraph 1.x: checkpoint 包并入 langgraph 命名空间（langgraph.checkpoint.memory / .sqlite.aio）
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class OpsState(TypedDict):
    task_id: str
    status: str
    steps: Annotated[list[str], add]


def run_readonly(state: OpsState) -> dict:
    return {"steps": ["query_logs"], "status": "running"}


def approve_gate(state: OpsState) -> dict:
    """写操作审批门：interrupt 暂停，等待外部 Command(resume=...) 恢复。"""
    decision = interrupt({"pending_action": "restart_service", "risk_level": "high"})
    return {"status": f"approved:{decision}"}


def finalize(state: OpsState) -> dict:
    return {"steps": ["report"], "status": "completed"}


def build_app(checkpointer):
    g = StateGraph(OpsState)
    g.add_node("readonly", run_readonly)
    g.add_node("approve", approve_gate)
    g.add_node("finalize", finalize)
    g.add_edge(START, "readonly")
    g.add_edge("readonly", "approve")
    g.add_edge("approve", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


def run_interrupt_resume(app, config: dict, label: str) -> None:
    result = app.invoke({"task_id": "task_1", "status": "created", "steps": []}, config)
    print(f"[{label}] interrupt 结果: {result}")
    resumed = app.invoke(Command(resume="approved"), config)
    print(
        f"[{label}] resume 最终状态: status={resumed['status']}, steps={resumed['steps']}"
    )
    # approve_gate 写 "approved:approved" 后继续执行，finalize 覆盖为 "completed"
    assert resumed["status"] == "completed", "恢复后未执行完到 finalize"
    assert "report" in resumed["steps"], "未执行到 finalize 节点"


def main() -> None:
    print("=" * 60)
    print("V3 Checkpoint 验证")
    print("=" * 60)

    # (a) InMemorySaver（同步）
    config = {"configurable": {"thread_id": "task_inmem"}}
    run_interrupt_resume(build_app(MemorySaver()), config, "InMemorySaver")
    print("[a] InMemorySaver: interrupt → resume 到 End 通过 ✓")

    # (b) AsyncSqliteSaver（异步 + 落盘检查）
    async def run_async_sqlite() -> None:
        db_path = "./spike/checkpoint_test.sqlite3"
        if os.path.exists(db_path):
            os.remove(db_path)
        async with AsyncSqliteSaver.from_conn_string(db_path) as saver:
            app = build_app(saver)
            cfg = {"configurable": {"thread_id": "task_async"}}
            # 第一次运行：中断
            result = await app.ainvoke(
                {"task_id": "task_1", "status": "created", "steps": []}, cfg
            )
            print(f"[b] AsyncSqliteSaver interrupt 结果: {result}")
            # 恢复（新的调用进程/连接也能按 thread_id 恢复 —— 由 SQLite 持久化保证）
            resumed = await app.ainvoke(Command(resume="approved"), cfg)
            print(f"[b] AsyncSqliteSaver resume 最终状态: status={resumed['status']}")
        exists = os.path.exists(db_path) and os.path.getsize(db_path) > 0
        print(
            f"[b] checkpoint 文件落盘: {db_path} size={os.path.getsize(db_path) if exists else 0}"
        )
        assert exists, "checkpoint 未落盘"
        assert resumed["status"] == "completed"

    asyncio.run(run_async_sqlite())
    print("[b] AsyncSqliteSaver: interrupt → resume 到 End + 文件落盘 通过 ✓")

    print("\nV3 验收全部通过 ✓")


if __name__ == "__main__":
    main()
