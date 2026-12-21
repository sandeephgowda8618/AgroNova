"""Async SQLAlchemy engine and session helpers. One database per service (AP-01)."""
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from agn_common.errors import CommittingError


def make_engine(url: str, **kw) -> AsyncEngine:
    return create_async_engine(url, pool_pre_ping=True, pool_size=kw.pop("pool_size", 10), **kw)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request; the handler commits explicitly via session.begin()."""
    maker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with maker() as session:
        yield session


async def run_tx[T](session: AsyncSession, fn: Callable[[], Awaitable[T]]) -> T:
    """Run fn in one transaction. CommittingError keeps its side effects; any other error rolls back."""
    try:
        result = await fn()
        await session.commit()
        return result
    except CommittingError:
        await session.commit()
        raise
    except BaseException:
        await session.rollback()
        raise
