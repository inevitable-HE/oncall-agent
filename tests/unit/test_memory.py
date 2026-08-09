"""U-11~14：WindowMemory 裁剪 / Summary 触发与回退 / 优先级（Spec 002 §8.1）。"""

from __future__ import annotations

import asyncio

import pytest

from oncall_agent.agents.conversation.memory import (
    MemoryService,
    StubSummarizer,
    SummaryMemory,
    WindowMemory,
)
from oncall_agent.config import Settings
from oncall_agent.domain.chat import (
    ChatMessageEntity,
    ChatSessionEntity,
)
from oncall_agent.infrastructure.db.database import init_db, make_session_factory
from oncall_agent.infrastructure.db.repository import ChatRepository


@pytest.fixture()
def session_factory(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path / 'mem.db'}"
    asyncio.run(init_db(url))
    return make_session_factory(url)


async def _seed(sf, session_id: str, n: int, content: str) -> None:
    repo = ChatRepository()
    async with sf() as db:
        await repo.create_session(db, ChatSessionEntity(session_id=session_id))
        for i in range(n):
            await repo.append_message(
                db,
                ChatMessageEntity(
                    message_id=f"m{i}",
                    session_id=session_id,
                    role="user" if i % 2 == 0 else "assistant",
                    content=content,
                ),
            )
        await db.commit()


def test_u11_window_trims_by_message_count(session_factory):
    s = Settings(memory_window_messages=4, memory_window_tokens=10_000)
    asyncio.run(_seed(session_factory, "s1", 10, "内容"))

    async def _load() -> int:
        async with session_factory() as db:
            sess = await ChatRepository().get_session(db, "s1")
            ctx = await WindowMemory(s).load(db, sess)
            return len(ctx.recent_messages)

    assert asyncio.run(_load()) == 4


def test_u12_summary_triggered_and_written(session_factory):
    s = Settings(memory_summary_trigger_tokens=20)
    asyncio.run(
        _seed(session_factory, "s2", 10, "这是一条足够长的消息内容用于触发摘要")
    )

    async def _run() -> str | None:
        svc = MemoryService(s)
        async with session_factory() as db:
            sess = await ChatRepository().get_session(db, "s2")
            await svc.maybe_summarize(db, sess)
            sess2 = await ChatRepository().get_session(db, "s2")
            return sess2.summary

    summary = asyncio.run(_run())
    assert summary and "Stub摘要" in summary


def test_u13_summary_timeout_falls_back(session_factory):
    class SlowSummarizer:
        async def summarize(self, history):
            await asyncio.sleep(60)
            return "太慢"

    s = Settings(memory_summary_trigger_tokens=1)
    sm = SummaryMemory(s, SlowSummarizer())
    asyncio.run(_seed(session_factory, "s3", 3, "内容"))

    async def _run() -> str | None:
        async with session_factory() as db:
            sess = await ChatRepository().get_session(db, "s3")
            await sm.maybe_summarize(db, sess)  # 不应抛异常
            sess2 = await ChatRepository().get_session(db, "s3")
            return sess2.summary

    assert asyncio.run(_run()) is None  # 回退：摘要未写入，回答流程不受影响


def test_u14_priority_current_over_summary(session_factory):
    s = Settings(memory_window_messages=4)
    asyncio.run(_seed(session_factory, "s4", 3, "旧事实A"))
    svc = MemoryService(s)

    async def _check() -> None:
        async with session_factory() as db:
            await ChatRepository().update_summary(db, "s4", "[摘要] 旧事实A")
            await db.commit()
        async with session_factory() as db:
            sess = await ChatRepository().get_session(
                db, "s4"
            )  # 重新读取（避免陈旧实体）
            ctx = await svc.load(db, sess)
            # 最近 window 消息应完整保留（当前消息在 window 内），摘要仅作补充
            assert ctx.recent_messages[-1].content == "旧事实A"
            assert ctx.summary == "[摘要] 旧事实A"

    asyncio.run(_check())


def test_stub_summarizer_deterministic_variation() -> None:
    from oncall_agent.domain.chat import ChatMessageEntity

    h1 = [
        ChatMessageEntity(
            message_id=f"a{i}", session_id="s", role="user", content=f"问题一{i}"
        )
        for i in range(3)
    ]
    h2 = [
        ChatMessageEntity(
            message_id=f"b{i}", session_id="s", role="user", content=f"问题二{i}"
        )
        for i in range(3)
    ]
    sum1 = asyncio.run(StubSummarizer(Settings()).summarize(h1))
    sum2 = asyncio.run(StubSummarizer(Settings()).summarize(h2))
    assert sum1 != sum2  # 随输入变化，非硬编码
