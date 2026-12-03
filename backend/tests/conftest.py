"""PostgreSQL 16 integration fixtures for `utility_connect_test` (127.0.0.1:5433).

Integration tests require an explicit `TEST_DATABASE_URL` process environment
variable naming `postgresql+asyncpg://...@127.0.0.1:5433/utility_connect_test`.
The fixture never falls back to `DATABASE_URL` and never rewrites a database
name. Raw control characters, query strings, and fragments are rejected, and
the effective SQLAlchemy URL target is verified with `make_url()`.
`DATABASE_URL` is bound to the already-validated test URL only for the duration
of a test.
"""

import os
import secrets
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import (
    dispose_engine,
    get_engine,
    get_session_factory,
    verify_database_connection,
)
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter

TEST_DATABASE_URL_ENV = "TEST_DATABASE_URL"
EXPECTED_SCHEME = "postgresql+asyncpg"
EXPECTED_HOST = "127.0.0.1"
EXPECTED_PORT = 5433
EXPECTED_DB_NAME = "utility_connect_test"
EXPECTED_PG_PREFIX = "PostgreSQL 16."
EXPECTED_ALEMBIC_REVISION = "e44d0a68fd48"
EXPECTED_PUBLIC_TABLES = frozenset(
    {
        "alembic_version",
        "users",
        "refresh_tokens",
        "audit_logs",
        "consumers",
        "billing_records",
        "whatsapp_sessions",
        "whatsapp_messages",
        "meter_readings",
        "system_settings",
        "grievances",
        "grievance_events",
        "notifications",
    }
)
EXPECTED_FOREIGN_KEYS = frozenset(
    {
        ("public", "refresh_tokens", "public", "users"),
        ("public", "billing_records", "public", "consumers"),
        ("public", "whatsapp_sessions", "public", "consumers"),
        ("public", "meter_readings", "public", "consumers"),
        ("public", "meter_readings", "public", "users"),
        ("public", "system_settings", "public", "users"),
        ("public", "grievances", "public", "consumers"),
        ("public", "grievances", "public", "meter_readings"),
        ("public", "grievances", "public", "users"),
        ("public", "grievance_events", "public", "grievances"),
        ("public", "notifications", "public", "consumers"),
    }
)


def _reject_raw_control_characters(raw_url: str) -> None:
    """Reject C0 controls and DEL before any URL parser can normalize them."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in raw_url):
        raise RuntimeError("Refusing test database URL containing control characters.")


def _validate_test_database_url(raw_url: str) -> str:
    """Validate an explicit test URL without rewriting it or exposing credentials."""
    _reject_raw_control_characters(raw_url)
    url = raw_url.strip()
    if not url:
        raise RuntimeError(f"{TEST_DATABASE_URL_ENV} is not configured.")

    # Reject literal delimiters even when empty: SQLAlchemy and urllib can
    # disagree on how an empty query/fragment affects the effective database.
    if "?" in url:
        raise RuntimeError("Refusing test database URL with query parameters.")
    if "#" in url:
        raise RuntimeError("Refusing test database URL with fragment.")

    try:
        parts = urlsplit(url)
        scheme = parts.scheme
        hostname = parts.hostname
        port = parts.port
        path = parts.path
    except ValueError:
        raise RuntimeError(f"{TEST_DATABASE_URL_ENV} is malformed.") from None

    if scheme != EXPECTED_SCHEME:
        raise RuntimeError(f"Refusing non-{EXPECTED_SCHEME} test database URL scheme.")
    if hostname != EXPECTED_HOST:
        raise RuntimeError(f"Refusing non-{EXPECTED_HOST} test database host.")
    if port != EXPECTED_PORT:
        raise RuntimeError(f"Refusing non-{EXPECTED_PORT} test database port.")
    if path != f"/{EXPECTED_DB_NAME}":
        raise RuntimeError("Refusing unexpected test database path.")

    # Validate the effective target exactly as SQLAlchemy will parse it. This
    # catches ambiguities such as multiple "@" characters in the authority.
    try:
        effective_url = make_url(url)
    except (ArgumentError, ValueError):
        raise RuntimeError(f"{TEST_DATABASE_URL_ENV} is malformed.") from None

    if effective_url.drivername != EXPECTED_SCHEME:
        raise RuntimeError(f"Refusing non-{EXPECTED_SCHEME} test database URL scheme.")
    if effective_url.host != EXPECTED_HOST:
        raise RuntimeError(f"Refusing non-{EXPECTED_HOST} test database host.")
    if effective_url.port != EXPECTED_PORT:
        raise RuntimeError(f"Refusing non-{EXPECTED_PORT} test database port.")
    if effective_url.database != EXPECTED_DB_NAME:
        raise RuntimeError("Refusing unexpected test database path.")
    return url


def _build_verified_test_database_url() -> str:
    """Return the explicit test URL; never fall back to `DATABASE_URL` or rewrite a name."""
    raw_url = os.environ.get(TEST_DATABASE_URL_ENV, "")
    if not raw_url.strip():
        raise RuntimeError(
            f"{TEST_DATABASE_URL_ENV} must be set explicitly to "
            f"postgresql+asyncpg://...@127.0.0.1:5433/{EXPECTED_DB_NAME}; "
            "DATABASE_URL is never used as a fallback."
        )
    return _validate_test_database_url(raw_url)


async def _assert_guards_and_truncate() -> tuple[str, str, int]:
    """Verify server identity, Alembic revision, tables, and FKs before truncating."""
    version_str, db_name, server_port = await verify_database_connection()
    if not version_str.startswith(EXPECTED_PG_PREFIX):
        raise RuntimeError(f"Refusing non-PostgreSQL 16 server: {version_str!r}.")
    if db_name != EXPECTED_DB_NAME:
        raise RuntimeError(f"Refusing unexpected database: {db_name!r}.")
    if server_port != EXPECTED_PORT:
        raise RuntimeError(f"Refusing unexpected server port: {server_port!r}.")

    engine = get_engine()
    async with engine.begin() as conn:
        tables = {
            row[0]
            for row in (
                await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public';")
                )
            ).all()
        }
        if tables != EXPECTED_PUBLIC_TABLES:
            raise RuntimeError(f"Unexpected public tables: {sorted(tables)!r}.")

        revisions = [
            row[0]
            for row in (await conn.execute(text("SELECT version_num FROM alembic_version;"))).all()
        ]
        if revisions != [EXPECTED_ALEMBIC_REVISION]:
            raise RuntimeError(f"Unexpected alembic_version: {revisions!r}.")

        # Inspect every FK that touches the public schema, including dependencies
        # from other schemas, so cleanup aborts instead of truncating unverified tables.
        fk_rows = {
            (str(row[0]), str(row[1]), str(row[2]), str(row[3]))
            for row in (
                await conn.execute(
                    text(
                        "SELECT src_ns.nspname, src.relname, tgt_ns.nspname, tgt.relname "
                        "FROM pg_constraint con "
                        "JOIN pg_class src ON src.oid = con.conrelid "
                        "JOIN pg_namespace src_ns ON src_ns.oid = src.relnamespace "
                        "JOIN pg_class tgt ON tgt.oid = con.confrelid "
                        "JOIN pg_namespace tgt_ns ON tgt_ns.oid = tgt.relnamespace "
                        "WHERE con.contype = 'f' "
                        "AND (src_ns.nspname = 'public' OR tgt_ns.nspname = 'public');"
                    )
                )
            ).all()
        }
        if fk_rows != EXPECTED_FOREIGN_KEYS:
            raise RuntimeError(f"Unexpected public foreign keys: {sorted(fk_rows)!r}.")

        # Explicit FK-safe order without CASCADE: any unverified dependency causes
        # PostgreSQL to abort the TRUNCATE instead of recursively truncating it.
        await conn.execute(
            text(
                "TRUNCATE TABLE notifications, grievance_events, grievances, system_settings, "
                "meter_readings, whatsapp_messages, whatsapp_sessions, billing_records, "
                "consumers, audit_logs, refresh_tokens, users RESTART IDENTITY;"
            )
        )

    return version_str, db_name, server_port


@pytest.fixture
async def pg_test_env() -> AsyncIterator[Settings]:
    """Bind Settings/engine strictly to the explicit `utility_connect_test` target."""
    test_db_url = _build_verified_test_database_url()
    prev_jwt = os.environ.get("JWT_SECRET")
    prev_db = os.environ.get("DATABASE_URL")

    # Bind the application to the already-validated URL; no database name is rewritten.
    os.environ["JWT_SECRET"] = secrets.token_urlsafe(32)
    os.environ["DATABASE_URL"] = test_db_url
    get_settings.cache_clear()
    await dispose_engine()

    try:
        await _assert_guards_and_truncate()
        yield get_settings()
    finally:
        try:
            await _assert_guards_and_truncate()
        finally:
            await dispose_engine()
            if prev_jwt is None:
                os.environ.pop("JWT_SECRET", None)
            else:
                os.environ["JWT_SECRET"] = prev_jwt
            if prev_db is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_db
            get_settings.cache_clear()


@pytest.fixture
async def pg_app(pg_test_env: Settings) -> AsyncIterator[FastAPI]:
    """Real FastAPI app wired to PostgreSQL 16 `utility_connect_test` and isolated limiter."""
    from app.main import create_app

    application = create_app(pg_test_env)
    isolated_limiter = InMemoryRateLimiter()
    application.dependency_overrides[get_rate_limiter] = lambda: isolated_limiter
    try:
        yield application
    finally:
        application.dependency_overrides.clear()


@pytest.fixture
async def pg_session(pg_test_env: Settings) -> AsyncIterator[AsyncSession]:
    """Independent AsyncSession for seeding test data and verifying committed DB state."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session
