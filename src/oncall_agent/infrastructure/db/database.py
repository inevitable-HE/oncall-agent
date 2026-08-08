"""SQLAlchemy 2.x async 引擎与会话（ADR-015：Repository 权威业务库）。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> AsyncEngine:
    return create_async_engine(url)


def make_session_factory(url: str) -> async_sessionmaker[AsyncSession]:
    engine = make_engine(url)
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_db(url: str) -> None:
    """测试/开发用：create_all。生产迁移走 Alembic。"""
    engine = make_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
