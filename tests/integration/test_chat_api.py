"""I-12~18：/chat 与 /chat/stream（Spec 002 §8.3）。"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from oncall_agent.config import Settings
from oncall_agent.infrastructure.db.database import init_db


@pytest.fixture()
def chat_client(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'c.db'}",
        milvus_uri=str(tmp_path / "milvus.db"),
        upload_dir=str(tmp_path / "uploads"),
        memory_window_messages=4,
        memory_summary_trigger_tokens=60,
        llm_provider="fake",
        embedding_provider="fake",
        reranker_enabled=False,
    )
    asyncio.run(init_db(settings.database_url))
    app = create_app(settings)
    with TestClient(app) as client:
        yield client
    try:
        app.state.container.milvus._client.close()
    except Exception:  # noqa: BLE001, S110
        pass


def _chat(client, session_id: str, message: str, mode: str = "window") -> dict:
    r = client.post(
        "/api/v1/chat",
        json={"session_id": session_id, "message": message, "memory_mode": mode},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _sse_events(
    client, session_id: str, message: str, mode: str = "window"
) -> list[dict]:
    with client.stream(
        "POST",
        "/api/v1/chat/stream",
        json={"session_id": session_id, "message": message, "memory_mode": mode},
    ) as resp:
        lines = list(resp.iter_lines())
    events, cur = [], {}
    for ln in lines:
        if ln.startswith("event:"):
            cur["e"] = ln[6:].strip()
        elif ln.startswith("data:"):
            cur["d"] = json.loads(ln[5:].strip())
        elif ln == "" and cur:
            events.append(cur)
            cur = {}
    return events


def test_i12_chat_basic_response(chat_client):
    b = _chat(chat_client, "s1", "支付服务的处理手册")
    assert b["answer"]
    assert "trace_id" in b and b["trace_id"].startswith("tr_")
    assert "tool_calls" in b and "latency_ms" in b
    assert isinstance(b["citations"], list)


def test_i13_sse_sequence_and_g4_fields(chat_client):
    events = _sse_events(chat_client, "s2", "支付服务的处理手册")
    names = [e["e"] for e in events]
    assert names[0] == "metadata" and names[-1] == "done"
    assert "tool_start" in names and "tool_result" in names and "token" in names
    # G4 字段严格校验
    assert set(events[0]["d"].keys()) == {
        "session_id",
        "trace_id",
        "model",
        "started_at",
    }
    ts = next(e["d"] for e in events if e["e"] == "tool_start")
    assert set(ts.keys()) == {"tool_name", "call_id", "arguments_summary"}
    tr = next(e["d"] for e in events if e["e"] == "tool_result")
    assert set(tr.keys()) == {
        "tool_name",
        "call_id",
        "status",
        "summary",
        "duration_ms",
    }
    tok = next(e["d"] for e in events if e["e"] == "token")
    assert set(tok.keys()) == {"text"}
    done = events[-1]["d"]
    assert set(done.keys()) == {"resource_url", "usage", "duration_ms"}


def test_i14_window_memory_across_turns(chat_client):
    _chat(chat_client, "s3", "我叫小明")
    b = _chat(chat_client, "s3", "我刚刚说了我叫什么？")
    assert "小明" in b["answer"], "window 应引用最近对话（AC-04）"


def test_i15_summary_triggered_and_priority(chat_client):
    # 触发摘要（超过 60 token 触发值）
    for i in range(6):
        _chat(
            chat_client,
            "s4",
            f"这是第{i}条足够长的历史消息，用于触发摘要生成机制验证",
            "summary",
        )
    b = _chat(chat_client, "s4", "我刚刚说了我叫什么？", "summary")
    assert b["answer"], "摘要模式回答正常"

    from sqlalchemy import select

    from oncall_agent.infrastructure.db.models import ChatSessionORM

    c = chat_client.app.state.container

    async def _summary() -> str | None:
        async with c.session_factory() as db:
            row = (
                await db.execute(
                    select(ChatSessionORM).where(ChatSessionORM.session_id == "s4")
                )
            ).scalar_one()
            return row.summary

    summary = asyncio.run(_summary())
    assert summary and "Stub摘要" in summary, "摘要应已写入 chat_sessions.summary"


def test_i16_sessions_isolated(chat_client):
    _chat(chat_client, "sa", "我是A用户")
    _chat(chat_client, "sb", "我是B用户，完全不相关内容")
    b = _chat(chat_client, "sa", "我刚刚说了我是什么身份？")
    assert "A用户" in b["answer"], "会话间不得串线（AC-04）"
    assert "B用户" not in b["answer"]


def test_i17_ac03_double_tool(chat_client):
    b = _chat(chat_client, "s5", "订单服务当前状态以及相关处理手册")
    names = [t["name"] for t in b["tool_calls"]]
    assert "get_service_status" in names and "query_knowledge_base" in names, (
        "AC-03 需两工具"
    )


def test_i18_invalid_request_422(chat_client):
    r = chat_client.post("/api/v1/chat", json={"session_id": "", "message": "x"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
