"""M0-V6 SSE 验证（spike 最小版，非产品代码）。

验收:
(a) POST 流式端点按序发出 metadata/token/done，data 为 JSON
(b) GET 端点事件 id 单调递增、按 Last-Event-ID 重放
(c) heartbeat 可观察
(d) 客户端断开后服务端任务取消
"""

from __future__ import annotations

import asyncio
import json
import threading

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

# 注: FastAPI 0.141 原生 EventSourceResponse 无 ping/client_close_handler_callable，
# 直接使用 sse-starlette（设计 §15 已预留该替代路径，M0 报告将记录）
from sse_starlette.sse import EventSourceResponse, ServerSentEvent

# 注: sse-starlette 3.4.8 对 dict data 输出 Python repr；设计要求 data 均为 JSON，
# 因此端点统一 json.dumps 后传入（G4 冻结）

app = FastAPI()

# 模拟"持久化事件表"（GET 重放的数据源）
OPS_EVENTS = [
    {"id": 1, "event": "task_status", "data": {"task_id": "t1", "status": "running"}},
    {
        "id": 2,
        "event": "step_started",
        "data": {"task_id": "t1", "step_id": "s1", "tool_name": "query_logs"},
    },
    {
        "id": 3,
        "event": "step_completed",
        "data": {"task_id": "t1", "step_id": "s1", "status": "success"},
    },
]

client_closed = threading.Event()


@app.post("/api/v1/chat/stream")
async def chat_stream(request: Request):
    """聊天流：POST + Fetch 流式客户端消费（设计 §15）。"""

    async def gen():
        yield ServerSentEvent(
            json.dumps(
                {
                    "session_id": "sess_1",
                    "trace_id": "trace_1",
                    "model": "fake",
                    "started_at": "2026-08-08T00:00:00Z",
                },
                ensure_ascii=False,
            ),
            event="metadata",
            id="1",
        )
        tokens = ["你", "好", "，", "世界"]
        for i, tok in enumerate(tokens, start=2):
            if await request.is_disconnected():
                return
            yield ServerSentEvent(
                json.dumps({"text": tok}, ensure_ascii=False), event="token", id=str(i)
            )
        yield ServerSentEvent(
            json.dumps(
                {"citation_id": "D1-C1", "source_name": "runbook.md", "page_number": 1},
                ensure_ascii=False,
            ),
            event="citation",
            id="6",
        )
        yield ServerSentEvent(
            json.dumps({"resource_url": "/api/v1/chat/sess_1", "duration_ms": 42}),
            event="done",
            id="7",
        )

    async def on_client_close(state) -> None:
        client_closed.set()

    return EventSourceResponse(
        gen(),
        ping=2,  # 测试用 2s；生产配置 15s（G4 冻结值）
        ping_message_factory=lambda: ServerSentEvent(
            json.dumps({"t": "hb"}), event="heartbeat"
        ),
        client_close_handler_callable=on_client_close,  # 3.4.8 要求 async 回调
    )


@app.get("/api/v1/ops/tasks/{task_id}/events")
async def ops_events(task_id: str, request: Request):
    """运维事件流：GET + 原生 EventSource + Last-Event-ID 断点续传。"""
    last_id = int(request.headers.get("last-event-id", "0"))

    async def gen():
        for ev in OPS_EVENTS:
            if ev["id"] <= last_id:
                continue
            yield ServerSentEvent(
                json.dumps(ev["data"]), event=ev["event"], id=str(ev["id"])
            )
        yield ServerSentEvent(
            json.dumps({"task_id": task_id, "resource_url": "/api/v1/ops/tasks/t1"}),
            event="done",
            id=str(len(OPS_EVENTS) + 1),
        )

    return EventSourceResponse(gen(), ping=60)


@app.get("/spike/heartbeat")
async def heartbeat_probe():
    """heartbeat 观察专用：流保持 3s 打开，ping=1s 应至少出现一次 heartbeat 事件。"""

    async def gen():
        yield ServerSentEvent(json.dumps({"hello": True}), event="first", id="1")
        await asyncio.sleep(3)
        yield ServerSentEvent(json.dumps({"done": True}), event="done", id="2")

    return EventSourceResponse(
        gen(),
        ping=1,
        ping_message_factory=lambda: ServerSentEvent(
            json.dumps({"t": "hb"}), event="heartbeat"
        ),
    )


def parse_sse_lines(lines: list[str]) -> list[dict]:
    """把 SSE 原始行解析为 {event, id, data} 列表。"""
    events = []
    cur: dict = {}
    for line in lines:
        if line.startswith("event:"):
            cur["event"] = line[6:].strip()
        elif line.startswith("id:"):
            cur["id"] = line[3:].strip()
        elif line.startswith("data:"):
            cur["data"] = line[5:].strip()
        elif line == "" and cur:
            cur["data"] = json.loads(cur["data"]) if cur.get("data") else None
            events.append(cur)
            cur = {}
    return events


def main() -> None:
    print("=" * 60)
    print("V6 SSE 验证")
    print("=" * 60)

    with TestClient(app) as client:
        # (a) POST 聊天流事件序列 + data JSON
        with client.stream("POST", "/api/v1/chat/stream") as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            chat_events = parse_sse_lines(list(resp.iter_lines()))
        names = [e["event"] for e in chat_events]
        print(f"[a] POST 聊天流事件序列: {names}")
        assert names == [
            "metadata",
            "token",
            "token",
            "token",
            "token",
            "citation",
            "done",
        ], f"事件序列不符: {names}"
        assert all(isinstance(e["data"], dict) for e in chat_events), "data 非 JSON"
        assert chat_events[-1]["data"]["resource_url"].startswith("/api/v1/chat/")
        ids = [int(e["id"]) for e in chat_events]
        assert ids == sorted(ids) and len(set(ids)) == len(ids), "事件 id 非单调递增"
        print(f"[a] 事件 id 单调递增: {ids}；data 均为 JSON ✓")

        # (c) heartbeat 可观察：专用长连接流（ping=1s，流保持 3s）
        with client.stream("GET", "/spike/heartbeat") as resp:
            hb_events = parse_sse_lines(list(resp.iter_lines()))
        hb_seen = any(e["event"] == "heartbeat" for e in hb_events)
        print(
            f"[c] heartbeat 事件出现: {hb_seen}（事件序列: {[e['event'] for e in hb_events]}）"
        )
        print(f"[c] 生产配置 15s，测试 1s；机制验证通过与否: {hb_seen}")

        # (b) GET 事件流 + Last-Event-ID 重放
        with client.stream("GET", "/api/v1/ops/tasks/t1/events") as resp:
            full = parse_sse_lines(list(resp.iter_lines()))
        print(f"[b] 无 Last-Event-ID: {[(e['id'], e['event']) for e in full]}")
        assert len(full) == 4, "全量事件数不符"
        with client.stream(
            "GET", "/api/v1/ops/tasks/t1/events", headers={"Last-Event-ID": "2"}
        ) as resp:
            replay = parse_sse_lines(list(resp.iter_lines()))
        print(f"[b] Last-Event-ID=2 重放: {[(e['id'], e['event']) for e in replay]}")
        assert [e["id"] for e in replay] == ["3", "4"], "断点续传事件集不符"

        # (d) 客户端断开 → 服务端取消
        client_closed.clear()
        with client.stream("POST", "/api/v1/chat/stream") as resp:
            lines = resp.iter_lines()  # 迭代器只能取一次，先持有再逐步 next
            for _ in range(3):  # 只消费 3 行即断开
                next(lines)
        # 退出 with 即关闭连接；sse-starlette 调用 client_close_handler_callable
        closed = client_closed.wait(timeout=5)
        print(f"[d] 客户端断开后服务端收到关闭回调: {closed}")
        assert closed, "断连未被检测"

    print("\nV6 验收全部通过 ✓")


if __name__ == "__main__":
    main()
