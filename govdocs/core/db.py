"""Database engines and session factories."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Generator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from govdocs.core.config import Settings, get_settings


def _sync_url(settings: Settings) -> str:
    return settings.direct_database_url


def _async_url(settings: Settings) -> str:
    return settings.database_url


@lru_cache
def get_sync_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        _sync_url(settings),
        pool_pre_ping=True,
        future=True,
    )


@lru_cache
def get_async_engine() -> AsyncEngine:
    settings = get_settings()
    connect_args: dict[str, object] = {}
    if "+asyncpg" in settings.database_url:
        connect_args["statement_cache_size"] = 0
    return create_async_engine(
        _async_url(settings),
        pool_pre_ping=True,
        future=True,
        connect_args=connect_args,
    )


def get_sync_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_sync_engine(), autoflush=False, autocommit=False)


def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=get_async_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


def get_sync_session() -> Generator[Session, None, None]:
    factory = get_sync_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_async_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
