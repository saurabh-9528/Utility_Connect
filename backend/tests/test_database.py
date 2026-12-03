"""Tests for SQLAlchemy Base, engine configuration, session lifecycle, and read-only DB probe."""

import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncAttrs, AsyncSession
from sqlalchemy.orm import DeclarativeBase

from app.core import database
from app.core.config import get_settings
from app.core.database import (
    DEFAULT_MAX_OVERFLOW,
    DEFAULT_POOL_RECYCLE,
    DEFAULT_POOL_SIZE,
    NAMING_CONVENTION,
    Base,
    DatabaseConnectionError,
    TimestampMixin,
    create_db_engine,
    dispose_engine,
    get_db,
    get_session_factory,
    verify_database_connection,
)


def test_declarative_base_and_naming_convention() -> None:
    """Verify Base inherits AsyncAttrs/DeclarativeBase and enforces PostgreSQL naming rules."""
    assert issubclass(Base, AsyncAttrs)
    assert issubclass(Base, DeclarativeBase)
    assert Base.metadata.naming_convention == NAMING_CONVENTION
    assert set(NAMING_CONVENTION.keys()) == {"ix", "uq", "ck", "fk", "pk"}


def test_timestamp_mixin_columns() -> None:
    """Verify TimestampMixin provides timezone-aware UTC created_at and updated_at."""
    assert TimestampMixin.created_at.column.type.timezone is True
    assert TimestampMixin.updated_at.column.type.timezone is True
    assert TimestampMixin.created_at.column.nullable is False
    assert TimestampMixin.updated_at.column.nullable is False


def test_create_db_engine_rejects_missing_or_invalid_url() -> None:
    """Verify missing or non-asyncpg DATABASE_URL raises sanitized DatabaseConnectionError."""
    with patch.object(
        database,
        "get_settings",
        return_value=SimpleNamespace(database_url=SecretStr("")),
    ):
        with pytest.raises(DatabaseConnectionError, match="not configured"):
            create_db_engine()

    secret_url = "postgresql://user:supersecret@127.0.0.1:5433/utility_connect"
    with patch.object(
        database,
        "get_settings",
        return_value=SimpleNamespace(database_url=SecretStr(secret_url)),
    ):
        with pytest.raises(DatabaseConnectionError) as exc_info:
            create_db_engine()
        assert "postgresql+asyncpg://" in str(exc_info.value)
        assert "supersecret" not in str(exc_info.value)


async def test_engine_pool_and_session_factory_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify engine pooling parameters and session factory configuration."""
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
    )
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    get_settings.cache_clear()
    await dispose_engine()
    try:
        factory = get_session_factory()
        engine = factory.kw["bind"]

        assert factory.class_ is AsyncSession
        assert factory.kw["expire_on_commit"] is False
        assert factory.kw["autoflush"] is False
        assert engine.pool._pre_ping is True
        assert engine.pool.size() == DEFAULT_POOL_SIZE
        assert engine.pool._max_overflow == DEFAULT_MAX_OVERFLOW
        assert engine.pool._recycle == DEFAULT_POOL_RECYCLE
    finally:
        await dispose_engine()
        get_settings.cache_clear()


async def test_get_db_closes_session_on_success() -> None:
    """Verify get_db yields a session and closes it on normal completion."""
    mock_session = AsyncMock(spec=AsyncSession)
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_session
    mock_cm.__aexit__.return_value = False
    mock_factory = MagicMock(return_value=mock_cm)

    with patch.object(database, "get_session_factory", return_value=mock_factory):
        gen = get_db()
        yielded = await anext(gen)
        assert yielded is mock_session
        with pytest.raises(StopAsyncIteration):
            await anext(gen)

    mock_session.rollback.assert_not_awaited()
    mock_session.close.assert_awaited_once()


async def test_get_db_rolls_back_and_closes_on_exception() -> None:
    """Verify get_db rolls back and closes the session when an exception occurs."""
    mock_session = AsyncMock(spec=AsyncSession)
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_session
    mock_cm.__aexit__.return_value = False
    mock_factory = MagicMock(return_value=mock_cm)

    with patch.object(database, "get_session_factory", return_value=mock_factory):
        gen = get_db()
        await anext(gen)
        with pytest.raises(ValueError, match="boom"):
            await gen.athrow(ValueError("boom"))

    mock_session.rollback.assert_awaited_once()
    mock_session.close.assert_awaited_once()


async def test_verify_database_connection_live_readonly() -> None:
    """Verify read-only connection probe executes expected SQL and unpacks metadata."""
    mock_row = ("PostgreSQL 16.16", "utility_connect", 5433)
    mock_result = MagicMock()
    mock_result.one.return_value = mock_row

    mock_conn = AsyncMock()
    mock_conn.execute.return_value = mock_result

    mock_connect_cm = AsyncMock()
    mock_connect_cm.__aenter__.return_value = mock_conn
    mock_connect_cm.__aexit__.return_value = False

    mock_engine = MagicMock()
    mock_engine.connect.return_value = mock_connect_cm

    with patch.object(database, "get_engine", return_value=mock_engine):
        version, db_name, port = await verify_database_connection()

    assert "PostgreSQL 16.16" in version
    assert db_name == "utility_connect"
    assert port == 5433
    mock_conn.execute.assert_awaited_once()
