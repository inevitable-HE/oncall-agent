"""会话记忆（FR-CHAT-02/03，Spec 002 §4 + 冻结要求 3）。

- 上下文优先级：当前用户消息 > 最近 window 消息 > summary
- 摘要生成后置（save_memory 阶段）+ asyncio.wait_for 超时 + 失败回退 window，
  **不阻塞也不影响主回答**（实现约束 2）
- chat_messages 为业务事实源；摘要只做上下文压缩，不是可信事实库（ADR-004）
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from oncall_agent.config import Settings
from oncall_agent.domain.chat import ChatMessageEntity, ChatSessionEntity
from oncall_agent.infrastructure.db.repository import ChatRepository
from oncall_agent.rag.splitters import TokenCounter

logger = logging.getLogger("oncall_agent.memory")

SUMMARY_TIMEOUT_SECONDS = 10.0


@dataclass
class ChatMemoryContext:
    """load_memory 注入的上下文（只读，Spec 002 状态职责表）。"""

    session_id: str
    memory_mode: str
    summary: str | None
    recent_messages: list[ChatMessageEntity] = field(default_factory=list)


class WindowMemory:
    """最近 N 条或 token 上限裁剪（FR-CHAT-02）。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._counter = TokenCounter(settings.split_chars_per_token)

    async def load(
        self, db: AsyncSession, session: ChatSessionEntity
    ) -> ChatMemoryContext:
        repo = ChatRepository()
        recent = await repo.list_recent(
            db, session.session_id, self._settings.memory_window_messages
        )
        # token 上限二次裁剪：超限丢弃最旧
        max_tokens = self._settings.memory_window_tokens
        kept: list[ChatMessageEntity] = []
        total = 0
        for msg in reversed(recent):
            total += self._counter.count(msg.content)
            if total > max_tokens:
                break
            kept.append(msg)
        return ChatMemoryContext(
            session_id=session.session_id,
            memory_mode=session.memory_mode,
            summary=session.summary,
            recent_messages=list(reversed(kept)),
        )


class SummaryMemory:
    """摘要 + 最近消息（FR-CHAT-03）。摘要生成后置且带超时，失败回退 window。"""

    def __init__(self, settings: Settings, summarizer=None) -> None:  # type: ignore[no-untyped-def]
        self._settings = settings
        self._counter = TokenCounter(settings.split_chars_per_token)
        self._summarizer = summarizer or StubSummarizer(settings)
        self._window = WindowMemory(settings)

    async def load(
        self, db: AsyncSession, session: ChatSessionEntity
    ) -> ChatMemoryContext:
        return await self._window.load(db, session)

    async def maybe_summarize(
        self, db: AsyncSession, session: ChatSessionEntity
    ) -> None:
        """save_memory 后置调用：历史超阈值 → 摘要较早消息。

        超时/失败只记日志并跳过，绝不阻塞或影响主回答（实现约束 2）。
        """
        repo = ChatRepository()
        history = await repo.list_recent(db, session.session_id, 500)
        if len(history) < 2:
            return
        total_tokens = sum(self._counter.count(m.content) for m in history)
        if total_tokens <= self._settings.memory_summary_trigger_tokens:
            return
        try:
            summary = await asyncio.wait_for(
                self._summarizer.summarize(history), timeout=SUMMARY_TIMEOUT_SECONDS
            )
        except (TimeoutError, Exception) as e:  # noqa: BLE001 — 摘要失败不影响回答
            logger.warning("摘要生成失败，回退 window: %s", e)
            return
        await repo.update_summary(db, session.session_id, summary)


class StubSummarizer:
    """确定性摘要替身（测试/CI，明示）：提取前段消息并标注，随输入变化。"""

    def __init__(self, settings: Settings) -> None:
        self._counter = TokenCounter(settings.split_chars_per_token)

    async def summarize(self, history: list[ChatMessageEntity]) -> str:
        older = history[:-2]  # 最近两条保留在 window
        lines = [f"{m.role}: {m.content[:80]}" for m in older[:10]]
        return (
            "[Stub摘要] 已确认事实：" + "；".join(lines) + "（Stub 摘要，供无模型环境）"
        )


class MemoryService:
    """按 memory_mode 分发；组装优先级：当前用户消息 > window > summary。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._summary = SummaryMemory(settings)
        self._window = WindowMemory(settings)

    async def load(
        self, db: AsyncSession, session: ChatSessionEntity
    ) -> ChatMemoryContext:
        if session.memory_mode == "summary":
            return await self._summary.load(db, session)
        return await self._window.load(db, session)

    async def maybe_summarize(
        self, db: AsyncSession, session: ChatSessionEntity
    ) -> None:
        if session.memory_mode == "summary":
            await self._summary.maybe_summarize(db, session)
