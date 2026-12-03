"""Async PostgreSQL database engine, Declarative Base, and session lifecycle."""

from collections.abc import AsyncGenerator
from datetime import datetime

from sqlalchemy import DateTime, MetaData, func, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import get_settings

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

DEFAULT_POOL_SIZE = 5
DEFAULT_MAX_OVERFLOW = 10
DEFAULT_POOL_RECYCLE = 1800


class Base(AsyncAttrs, DeclarativeBase):
    """Base class for all SQLAlchemy ORM models with deterministic constraint naming."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """Reusable UTC timezone-aware `created_at` and `updated_at` columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class DatabaseConnectionError(RuntimeError):
    """Raised when the database connection fails without exposing credentials."""


def create_db_engine() -> AsyncEngine:
    """Create a SQLAlchemy async engine from configured `DATABASE_URL`."""
    raw_url = get_settings().database_url.get_secret_value().strip()
    if not raw_url:
        raise DatabaseConnectionError(
            "DATABASE_URL is not configured. Set it in the local .env file."
        )
    if not raw_url.startswith("postgresql+asyncpg://"):
        raise DatabaseConnectionError(
            "DATABASE_URL must use the 'postgresql+asyncpg://' driver scheme."
        )
    return create_async_engine(
        raw_url,
        pool_pre_ping=True,
        pool_size=DEFAULT_POOL_SIZE,
        max_overflow=DEFAULT_MAX_OVERFLOW,
        pool_recycle=DEFAULT_POOL_RECYCLE,
        echo=False,
    )


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Return the singleton async SQLAlchemy engine."""
    global _engine
    if _engine is None:
        _engine = create_db_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the singleton async session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    """Dispose the singleton engine and reset cached engine/session factory state."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
    _session_factory = None


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session with rollback-on-error and guaranteed cleanup."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def verify_database_connection() -> tuple[str, str, int]:
    """Execute a read-only SQL probe and return `(version, current_database, inet_server_port)`."""
    try:
        engine = get_engine()
        async with engine.connect() as conn:
            result = await conn.execute(
                text("SELECT version(), current_database(), inet_server_port();")
            )
            row = result.one()
            return str(row[0]), str(row[1]), int(row[2])
    except DatabaseConnectionError:
        raise
    except (SQLAlchemyError, OSError) as exc:
        raise DatabaseConnectionError(
            f"Database connection failed ({type(exc).__name__})."
        ) from None
