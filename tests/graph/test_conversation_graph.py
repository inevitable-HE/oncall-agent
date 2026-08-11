"""G-01~04：对话四条图路径（Spec 002 §8.2，设计 §20.3）。"""

from __future__ import annotations

import asyncio

import pytest

from oncall_agent.application.chat_service import ChatService
from oncall_agent.config import Settings
from oncall_agent.infrastructure.db.database import init_db, make_session_factory
from oncall_agent.infrastructure.models.factory import ModelFactory


@pytest.fixture()
def chat_service(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path / 'g.db'}"
    asyncio.run(init_db(url))
    sf = make_session_factory(url)
    s = Settings(agent_max_tool_calls=8, llm_provider="fake", embedding_provider="fake")
    return ChatService(s, sf, ModelFactory(s))


def _chat(svc, session_id: str, message: str) -> dict:
    return asyncio.run(svc.chat(session_id, message, "window", "kb_default"))


def test_g01_direct_answer_no_tools(chat_service):
    r = _chat(chat_service, "s1", "你好，介绍一下你自己")
    assert r["tool_calls"] == []
    assert r["answer"].startswith("（Stub回答）")


def test_g02_single_tool_then_answer(chat_service, tmp_path):
    """ADR-017 基线：max_tool_calls=1 → 恰 1 次工具后必答。"""
    url = f"sqlite+aiosqlite:///{tmp_path / 'g1.db'}"
    asyncio.run(init_db(url))
    svc = ChatService(
        Settings(
            agent_max_tool_calls=1, llm_provider="fake", embedding_provider="fake"
        ),
        make_session_factory(url),
        ModelFactory(
            Settings(
                agent_max_tool_calls=1, llm_provider="fake", embedding_provider="fake"
            )
        ),
    )
    r = _chat(svc, "s2", "订单服务当前状态如何")
    assert len(r["tool_calls"]) == 1
    assert "上限" in r["answer"], "单次后应进入 finalize 安全收尾"


def test_g03_tool_failure_degrades(chat_service):
    r = _chat(chat_service, "s3", "帮我计算 abc")
    assert r["tool_calls"][0]["status"] == "error"
    assert "abc" in r["answer"], "错误应作为观察反馈并进入最终回答"


def test_g04_loop_limit_finalize(chat_service):
    r = _chat(chat_service, "s4", "查一下支付服务处理手册")
    assert "上限" in r["answer"], "持续工具提议应被上限拦截并安全收尾"
    assert r["tool_calls"], "上限前应有工具执行"
