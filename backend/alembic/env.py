"""Alembic async migration environment for Utility Connect.

Normal migration mode uses the repository's configured ``DATABASE_URL`` and is
not redirected. The approved PostgreSQL 16 test migration is an explicit,
fail-closed mode that never falls back to ``DATABASE_URL`` and verifies the
connected server identity before running migrations.

Required process environment for the approved test migration (do not modify
``.env``)::

    ALEMBIC_TEST_MODE=1
    TEST_DATABASE_URL=postgresql+asyncpg://...@127.0.0.1:5433/utility_connect_test
    alembic upgrade head

The URL must name ``127.0.0.1``, port ``5433`` and database
``utility_connect_test`` exactly, with no query string, fragment, or control
characters. Its effective SQLAlchemy components are also validated with
``make_url()``. The connected server must report PostgreSQL 16,
``current_database() == 'utility_connect_test'`` and
``inet_server_port() == 5433`` before any migration is executed. Unknown
non-empty ``ALEMBIC_TEST_MODE`` values are rejected instead of entering normal mode.
"""

import asyncio
import os
import sys
from logging.config import fileConfig
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from alembic import context
from alembic.config import Config

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import app.modules.audit.models  # noqa: E402, F401
import app.modules.auth.models  # noqa: E402, F401
import app.modules.consumers.models  # noqa: E402, F401
import app.modules.grievances.models  # noqa: E402, F401
import app.modules.notifications.models  # noqa: E402, F401
import app.modules.readings.models  # noqa: E402, F401
import app.modules.whatsapp.models  # noqa: E402, F401
from app.core.config import get_settings  # noqa: E402
from app.core.database import (  # noqa: E402
    DEFAULT_MAX_OVERFLOW,
    DEFAULT_POOL_RECYCLE,
    DEFAULT_POOL_SIZE,
    Base,
    DatabaseConnectionError,
    create_db_engine,
)

TEST_MODE_ENV = "ALEMBIC_TEST_MODE"
TEST_DATABASE_URL_ENV = "TEST_DATABASE_URL"
EXPECTED_TEST_SCHEME = "postgresql+asyncpg"
EXPECTED_TEST_HOST = "127.0.0.1"
EXPECTED_TEST_PORT = 5433
EXPECTED_TEST_DB_NAME = "utility_connect_test"
EXPECTED_PG_PREFIX = "PostgreSQL 16."
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"", "0", "false", "no", "off"})


def _get_alembic_config() -> Config | None:
    """Return the Alembic config when executed by Alembic, else None for safe imports."""
    try:
        return context.config
    except (AttributeError, NameError):
        return None


config = _get_alembic_config()

if config is not None and config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def is_test_migration_mode() -> bool:
    """Return True only for an explicit, recognized test migration opt-in."""
    raw_value = os.environ.get(TEST_MODE_ENV, "").strip().lower()
    if raw_value in _TRUE_VALUES:
        return True
    if raw_value in _FALSE_VALUES:
        return False
    raise DatabaseConnectionError(
        f"{TEST_MODE_ENV} has an unsupported value; use one of "
        f"{sorted(_TRUE_VALUES | _FALSE_VALUES)}."
    )


def _reject_raw_control_characters(raw_url: str) -> None:
    """Reject C0 controls and DEL before any URL parser can normalize them."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in raw_url):
        raise DatabaseConnectionError("Refusing test database URL containing control characters.")


def validate_test_database_url(raw_url: str) -> str:
    """Validate an explicit test URL, rejecting everything except the approved target."""
    _reject_raw_control_characters(raw_url)
    url = raw_url.strip()
    if not url:
        raise DatabaseConnectionError(f"{TEST_DATABASE_URL_ENV} is not configured.")

    # Reject literal delimiters even when empty: SQLAlchemy and urllib can
    # disagree on how an empty query/fragment affects the effective database.
    if "?" in url:
        raise DatabaseConnectionError("Refusing test database URL with query parameters.")
    if "#" in url:
        raise DatabaseConnectionError("Refusing test database URL with fragment.")

    try:
        parts = urlsplit(url)
        scheme = parts.scheme
        hostname = parts.hostname
        port = parts.port
        path = parts.path
    except ValueError:
        raise DatabaseConnectionError(f"{TEST_DATABASE_URL_ENV} is malformed.") from None

    if scheme != EXPECTED_TEST_SCHEME:
        raise DatabaseConnectionError(
            f"Refusing non-{EXPECTED_TEST_SCHEME} test database URL scheme."
        )
    if hostname != EXPECTED_TEST_HOST:
        raise DatabaseConnectionError(f"Refusing non-{EXPECTED_TEST_HOST} test database host.")
    if port != EXPECTED_TEST_PORT:
        raise DatabaseConnectionError(f"Refusing non-{EXPECTED_TEST_PORT} test database port.")
    if path != f"/{EXPECTED_TEST_DB_NAME}":
        raise DatabaseConnectionError("Refusing unexpected test database path.")

    # Validate the effective target exactly as SQLAlchemy will parse it. This
    # catches ambiguities such as multiple "@" characters in the authority.
    try:
        effective_url = make_url(url)
    except (ArgumentError, ValueError):
        raise DatabaseConnectionError(f"{TEST_DATABASE_URL_ENV} is malformed.") from None

    if effective_url.drivername != EXPECTED_TEST_SCHEME:
        raise DatabaseConnectionError(
            f"Refusing non-{EXPECTED_TEST_SCHEME} test database URL scheme."
        )
    if effective_url.host != EXPECTED_TEST_HOST:
        raise DatabaseConnectionError(f"Refusing non-{EXPECTED_TEST_HOST} test database host.")
    if effective_url.port != EXPECTED_TEST_PORT:
        raise DatabaseConnectionError(f"Refusing non-{EXPECTED_TEST_PORT} test database port.")
    if effective_url.database != EXPECTED_TEST_DB_NAME:
        raise DatabaseConnectionError("Refusing unexpected test database path.")
    return url


def get_test_database_url() -> str:
    """Return the explicit test URL; never fall back to `DATABASE_URL`."""
    raw_url = os.environ.get(TEST_DATABASE_URL_ENV, "")
    if not raw_url.strip():
        raise DatabaseConnectionError(
            f"{TEST_DATABASE_URL_ENV} must be set explicitly for test migration mode; "
            "DATABASE_URL is never used as a fallback."
        )
    return validate_test_database_url(raw_url)


def get_database_url() -> str:
    """Return the migration URL for the active mode without logging credentials."""
    if is_test_migration_mode():
        return get_test_database_url()

    raw_url = get_settings().database_url.get_secret_value().strip()
    if not raw_url:
        raise DatabaseConnectionError(
            "DATABASE_URL is not configured. Set it in the local .env file."
        )
    if not raw_url.startswith("postgresql+asyncpg://"):
        raise DatabaseConnectionError(
            "DATABASE_URL must use the 'postgresql+asyncpg://' driver scheme."
        )
    return raw_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode to emit SQL without a live DB connection."""
    if is_test_migration_mode():
        raise DatabaseConnectionError(
            "Test migration mode requires online mode so server identity can be verified."
        )
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Configure migration context and execute migrations on a sync connection."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def verify_test_server_identity(connection: AsyncConnection) -> None:
    """Abort unless the connected server is the approved PostgreSQL 16 test target."""
    result = await connection.execute(
        text("SELECT version(), current_database(), inet_server_port();")
    )
    version_value, db_name_value, server_port_value = result.one()
    version_str = str(version_value)
    db_name = str(db_name_value)
    server_port = int(server_port_value)
    if not version_str.startswith(EXPECTED_PG_PREFIX):
        raise DatabaseConnectionError(f"Refusing non-PostgreSQL 16 test server: {version_str!r}.")
    if db_name != EXPECTED_TEST_DB_NAME:
        raise DatabaseConnectionError(f"Refusing unexpected test database: {db_name!r}.")
    if server_port != EXPECTED_TEST_PORT:
        raise DatabaseConnectionError(f"Refusing unexpected test server port: {server_port!r}.")


def _create_test_engine(url: str) -> AsyncEngine:
    """Create an async engine for the validated test URL with the production pool settings."""
    return create_async_engine(
        url,
        pool_pre_ping=True,
        pool_size=DEFAULT_POOL_SIZE,
        max_overflow=DEFAULT_MAX_OVERFLOW,
        pool_recycle=DEFAULT_POOL_RECYCLE,
        echo=False,
    )


async def run_async_migrations() -> None:
    """Run online migrations, enforcing test-target identity before migrations in test mode."""
    test_mode = is_test_migration_mode()
    if test_mode:
        connectable = _create_test_engine(get_test_database_url())
    else:
        connectable = create_db_engine()
    try:
        async with connectable.connect() as connection:
            if test_mode:
                await verify_test_server_identity(connection)
                if connection.in_transaction():
                    await connection.rollback()
            await connection.run_sync(do_run_migrations)
    except DatabaseConnectionError:
        raise
    except (SQLAlchemyError, OSError) as exc:
        raise DatabaseConnectionError(
            f"Alembic database connection failed ({type(exc).__name__})."
        ) from None
    finally:
        await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if config is not None:
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
