"""Negative, database-free safety tests for integration fixtures and Alembic test mode."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from app.core.config import get_settings
from app.core.database import DatabaseConnectionError
from tests import conftest as integration_conftest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_ENV_PATH = BACKEND_ROOT / "alembic" / "env.py"

VALID_TEST_URL = "postgresql+asyncpg://postgres:supersecret@127.0.0.1:5433/utility_connect_test"
VALID_DATABASE_URL = "postgresql+asyncpg://postgres:mainsecret@127.0.0.1:5433/utility_connect"
QUERY_FRAGMENT_URLS = [
    VALID_TEST_URL + "?host=evil.example",
    VALID_TEST_URL + "?port=5432",
    VALID_TEST_URL + "?database=utility_connect",
    VALID_TEST_URL + "?user=other",
    VALID_TEST_URL + "?password=leaked",
    VALID_TEST_URL + "?ssl=true",
    VALID_TEST_URL + "?server_settings=search_path%3Dpublic",
    VALID_TEST_URL + "#fragment",
    VALID_TEST_URL + "?host=evil.example#fragment",
    VALID_TEST_URL + "?host=%65vil%2Eexample",
]
INVALID_TEST_URLS = [
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect"),
    VALID_TEST_URL.replace("/utility_connect_test", "/postgres"),
    VALID_TEST_URL.rsplit("/", 1)[0] + "/",
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect_other"),
    VALID_TEST_URL.replace("127.0.0.1", "localhost"),
    VALID_TEST_URL.replace(":5433", ":5432"),
    VALID_TEST_URL.replace("postgresql+asyncpg", "postgresql"),
    "postgresql+asyncpg://postgres:supersecret@127.0.0.1:notaport/utility_connect_test",
    VALID_TEST_URL.replace("utility_connect_test", "utility_connect%5Ftest"),
] + QUERY_FRAGMENT_URLS
EMPTY_DELIMITER_URLS = [
    VALID_TEST_URL + "#",
    VALID_TEST_URL + "?",
]
CONTROL_CHARACTER_URLS = [
    VALID_TEST_URL + "\r",
    VALID_TEST_URL + "\n",
    VALID_TEST_URL + "\t",
    VALID_TEST_URL + "\x00",
    VALID_TEST_URL + "\x1f",
    VALID_TEST_URL + "\x7f",
    VALID_TEST_URL.replace("127.0.0.1", "127.0.0.1\r"),
    VALID_TEST_URL.replace("127.0.0.1", "127.0.0.1\n"),
    VALID_TEST_URL.replace("127.0.0.1", "127.0.0.1\t"),
    VALID_TEST_URL.replace("127.0.0.1", "127.0.0.1\x00"),
    VALID_TEST_URL.replace("127.0.0.1", "127.0.0.1\x7f"),
]
MULTIPLE_AT_URLS = [
    "postgresql+asyncpg://postgres:supersecret@evil@127.0.0.1:5433/utility_connect_test",
    "postgresql+asyncpg://postgres:super@secret@127.0.0.1:5433/utility_connect_test",
]
PERCENT_ENCODED_PATH_URLS = [
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect_test%2Ffoo"),
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect_test%3Fhost%3Devil"),
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect_test%23fragment"),
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect_test%00"),
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect_test%40evil"),
    VALID_TEST_URL.replace("/utility_connect_test", "/utility_connect_test%3A5432"),
    VALID_TEST_URL.replace("127.0.0.1", "127.0.0.1%2E0.0.1"),
]
LEAK_CHECK_USERNAME = "leakcheck_user"
LEAK_CHECK_PASSWORD = "leakcheck_password"
LEAK_CHECK_QUERY_VALUE = "leakcheck_query_secret"
CREDENTIAL_LEAK_URLS = [
    f"postgresql+asyncpg://{LEAK_CHECK_USERNAME}:{LEAK_CHECK_PASSWORD}"
    "@evil@127.0.0.1:5433/utility_connect_test",
    f"postgresql+asyncpg://{LEAK_CHECK_USERNAME}:{LEAK_CHECK_PASSWORD}"
    f"@{LEAK_CHECK_PASSWORD}@127.0.0.1:5433/utility_connect_test",
    f"postgresql+asyncpg://{LEAK_CHECK_USERNAME}:{LEAK_CHECK_PASSWORD}"
    f"@127.0.0.1:5433/utility_connect_test?password={LEAK_CHECK_QUERY_VALUE}",
    f"postgresql+asyncpg://{LEAK_CHECK_USERNAME}:{LEAK_CHECK_PASSWORD}"
    "@127.0.0.1:5433/utility_connect_test#fragment",
    f"postgresql+asyncpg://{LEAK_CHECK_USERNAME}:{LEAK_CHECK_PASSWORD}"
    "@127.0.0.1:5433/utility_connect_test\n",
    f"postgresql+asyncpg://{LEAK_CHECK_USERNAME}:{LEAK_CHECK_PASSWORD}"
    "@127.0.0.1:notaport/utility_connect_test",
]
REJECTED_BEFORE_ENGINE_CASES = [
    (VALID_TEST_URL + "#", "fragment"),
    (VALID_TEST_URL + "?", "query"),
    (VALID_TEST_URL + "\n", "control"),
    (MULTIPLE_AT_URLS[0], "host"),
    (PERCENT_ENCODED_PATH_URLS[0], "path"),
]


def _load_alembic_env() -> Any:
    spec = importlib.util.spec_from_file_location(
        "utility_connect_alembic_env_safety_tests", ALEMBIC_ENV_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def alembic_env() -> Any:
    return _load_alembic_env()


class _FakeResult:
    def __init__(self, row: tuple[object, object, object]) -> None:
        self._row = row

    def one(self) -> tuple[object, object, object]:
        return self._row


class _FakeAsyncContext:
    def __init__(self, value: object) -> None:
        self._value = value

    async def __aenter__(self) -> object:
        return self._value

    async def __aexit__(self, *args: object) -> bool:
        return False


class _FakeParsedUrl:
    def __init__(
        self,
        drivername: str,
        host: str | None,
        port: int | None,
        database: str | None,
    ) -> None:
        self.drivername = drivername
        self.host = host
        self.port = port
        self.database = database


class _FakeConnectable:
    def __init__(self, connection: "_RecordingConnection") -> None:
        self._connection = connection
        self.disposed = False

    def connect(self) -> _FakeAsyncContext:
        return _FakeAsyncContext(self._connection)

    async def dispose(self) -> None:
        self.disposed = True


class _RecordingConnection:
    def __init__(
        self,
        row: tuple[object, object, object],
        calls: list[str],
    ) -> None:
        self._row = row
        self.calls = calls

    async def execute(self, _statement: object) -> _FakeResult:
        self.calls.append("execute")
        return _FakeResult(self._row)

    def in_transaction(self) -> bool:
        return True

    async def rollback(self) -> None:
        self.calls.append("rollback")

    async def run_sync(self, _fn: object) -> None:
        self.calls.append("run_sync")


class _Rows:
    def __init__(self, rows: list[tuple[object, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[object, ...]]:
        return self._rows


class _GuardConnection:
    def __init__(
        self,
        tables: frozenset[str] | set[str],
        revisions: list[str],
        fks: frozenset[tuple[str, str, str, str]] | set[tuple[str, str, str, str]],
        calls: list[str],
    ) -> None:
        self._tables = tables
        self._revisions = revisions
        self._fks = fks
        self.calls = calls

    async def execute(self, statement: object) -> _Rows:
        sql = str(statement)
        self.calls.append(sql)
        if "pg_tables" in sql:
            return _Rows([(name,) for name in self._tables])
        if "alembic_version" in sql:
            return _Rows([(revision,) for revision in self._revisions])
        if "pg_constraint" in sql:
            return _Rows(list(self._fks))
        if "TRUNCATE" in sql:
            return _Rows([])
        raise AssertionError(f"Unexpected SQL during guard test: {sql}")


class _GuardEngine:
    def __init__(self, connection: _GuardConnection) -> None:
        self._connection = connection

    def begin(self) -> _FakeAsyncContext:
        return _FakeAsyncContext(self._connection)


async def _run_guards_with_fake_engine(
    monkeypatch: pytest.MonkeyPatch,
    *,
    tables: frozenset[str] | set[str],
    revisions: list[str],
    fks: frozenset[tuple[str, str, str, str]] | set[tuple[str, str, str, str]],
    calls: list[str],
) -> None:
    async def _identity() -> tuple[str, str, int]:
        return (
            "PostgreSQL 16.4",
            integration_conftest.EXPECTED_DB_NAME,
            integration_conftest.EXPECTED_PORT,
        )

    connection = _GuardConnection(tables, revisions, fks, calls)
    monkeypatch.setattr(integration_conftest, "verify_database_connection", _identity)
    monkeypatch.setattr(integration_conftest, "get_engine", lambda: _GuardEngine(connection))
    await integration_conftest._assert_guards_and_truncate()


# ---------------------------------------------------------------------------
# Integration fixture URL validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw_url", INVALID_TEST_URLS)
def test_conftest_rejects_non_test_database_urls(raw_url: str) -> None:
    """The fixture accepts only the exact test target and never leaks passwords."""
    with pytest.raises(RuntimeError) as exc_info:
        integration_conftest._validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


def test_conftest_rejects_empty_path_and_empty_input() -> None:
    with pytest.raises(RuntimeError, match="path"):
        integration_conftest._validate_test_database_url(VALID_TEST_URL.rsplit("/", 1)[0] + "/")
    with pytest.raises(RuntimeError, match="not configured"):
        integration_conftest._validate_test_database_url("")


def test_conftest_accepts_only_exact_test_target() -> None:
    assert integration_conftest._validate_test_database_url(VALID_TEST_URL) == VALID_TEST_URL


@pytest.mark.parametrize("raw_url", QUERY_FRAGMENT_URLS)
def test_conftest_rejects_query_and_fragment_overrides(raw_url: str) -> None:
    with pytest.raises(RuntimeError) as exc_info:
        integration_conftest._validate_test_database_url(raw_url)
    message = str(exc_info.value)
    assert "supersecret" not in message
    assert "leaked" not in message
    assert "query" in message or "fragment" in message


def test_conftest_query_override_does_not_create_engine_or_connect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", QUERY_FRAGMENT_URLS[0])

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("engine creation or connection attempted for an overridden URL")

    monkeypatch.setattr(integration_conftest, "get_engine", _fail)
    monkeypatch.setattr(integration_conftest, "dispose_engine", _fail)
    with pytest.raises(RuntimeError, match="query"):
        integration_conftest._build_verified_test_database_url()


def test_conftest_requires_explicit_test_url_and_never_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid DATABASE_URL must not satisfy the missing TEST_DATABASE_URL requirement."""
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", VALID_TEST_URL)
    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL"):
        integration_conftest._build_verified_test_database_url()


def test_conftest_validation_does_not_attempt_database_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_TEST_URL)

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("database connection attempted during URL validation")

    monkeypatch.setattr(integration_conftest, "get_engine", _fail)
    monkeypatch.setattr(integration_conftest, "dispose_engine", _fail)
    assert integration_conftest._build_verified_test_database_url() == VALID_TEST_URL


@pytest.mark.parametrize("raw_url", EMPTY_DELIMITER_URLS)
def test_conftest_rejects_empty_query_and_fragment_delimiters(raw_url: str) -> None:
    with pytest.raises(RuntimeError, match="query|fragment") as exc_info:
        integration_conftest._validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


@pytest.mark.parametrize("raw_url", CONTROL_CHARACTER_URLS)
def test_conftest_rejects_raw_control_characters(raw_url: str) -> None:
    with pytest.raises(RuntimeError, match="control") as exc_info:
        integration_conftest._validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


@pytest.mark.parametrize("raw_url", MULTIPLE_AT_URLS)
def test_conftest_rejects_multiple_at_authority(raw_url: str) -> None:
    with pytest.raises(RuntimeError, match="host") as exc_info:
        integration_conftest._validate_test_database_url(raw_url)
    message = str(exc_info.value)
    assert "supersecret" not in message
    assert "secret" not in message


@pytest.mark.parametrize("raw_url", PERCENT_ENCODED_PATH_URLS)
def test_conftest_rejects_percent_encoded_path_variants(raw_url: str) -> None:
    with pytest.raises(RuntimeError, match="path|host") as exc_info:
        integration_conftest._validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("drivername", "host", "port", "database", "expected"),
    [
        ("postgresql", "127.0.0.1", 5433, "utility_connect_test", "scheme"),
        ("postgresql+asyncpg", "localhost", 5433, "utility_connect_test", "host"),
        ("postgresql+asyncpg", "127.0.0.1", 5432, "utility_connect_test", "port"),
        ("postgresql+asyncpg", "127.0.0.1", 5433, "utility_connect", "path"),
    ],
)
def test_conftest_rejects_effective_sqlalchemy_component_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    drivername: str,
    host: str,
    port: int,
    database: str,
    expected: str,
) -> None:
    monkeypatch.setattr(
        integration_conftest,
        "make_url",
        lambda _url: _FakeParsedUrl(drivername, host, port, database),
    )
    with pytest.raises(RuntimeError, match=expected):
        integration_conftest._validate_test_database_url(VALID_TEST_URL)


def test_conftest_accepts_percent_encoded_credentials() -> None:
    url = "postgresql+asyncpg://postgres:super%40secret@127.0.0.1:5433/utility_connect_test"
    assert integration_conftest._validate_test_database_url(url) == url


@pytest.mark.parametrize("raw_url", CREDENTIAL_LEAK_URLS)
def test_conftest_errors_do_not_reveal_credentials(raw_url: str) -> None:
    with pytest.raises(RuntimeError) as exc_info:
        integration_conftest._validate_test_database_url(raw_url)
    message = str(exc_info.value)
    assert LEAK_CHECK_USERNAME not in message
    assert LEAK_CHECK_PASSWORD not in message
    assert LEAK_CHECK_QUERY_VALUE not in message


@pytest.mark.parametrize(("raw_url", "expected"), REJECTED_BEFORE_ENGINE_CASES)
def test_conftest_rejects_before_engine_creation(
    monkeypatch: pytest.MonkeyPatch, raw_url: str, expected: str
) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", raw_url)

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("engine creation or connection attempted for an invalid URL")

    monkeypatch.setattr(integration_conftest, "get_engine", _fail)
    monkeypatch.setattr(integration_conftest, "dispose_engine", _fail)
    with pytest.raises(RuntimeError, match=expected):
        integration_conftest._build_verified_test_database_url()


# ---------------------------------------------------------------------------
# Integration fixture cleanup guards
# ---------------------------------------------------------------------------


async def test_conftest_unexpected_table_inventory_aborts_before_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    tables = set(integration_conftest.EXPECTED_PUBLIC_TABLES)
    tables.remove("users")
    tables.add("unexpected_table")

    with pytest.raises(RuntimeError, match="Unexpected public tables"):
        await _run_guards_with_fake_engine(
            monkeypatch,
            tables=tables,
            revisions=[integration_conftest.EXPECTED_ALEMBIC_REVISION],
            fks=set(integration_conftest.EXPECTED_FOREIGN_KEYS),
            calls=calls,
        )
    assert not any("TRUNCATE" in call for call in calls)


async def test_conftest_unexpected_fk_dependency_aborts_before_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    fks = set(integration_conftest.EXPECTED_FOREIGN_KEYS)
    fks.add(("public", "audit_logs", "public", "users"))

    with pytest.raises(RuntimeError, match="Unexpected public foreign keys"):
        await _run_guards_with_fake_engine(
            monkeypatch,
            tables=set(integration_conftest.EXPECTED_PUBLIC_TABLES),
            revisions=[integration_conftest.EXPECTED_ALEMBIC_REVISION],
            fks=fks,
            calls=calls,
        )
    assert not any("TRUNCATE" in call for call in calls)


async def test_conftest_wrong_alembic_revision_aborts_before_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    with pytest.raises(RuntimeError, match="Unexpected alembic_version"):
        await _run_guards_with_fake_engine(
            monkeypatch,
            tables=set(integration_conftest.EXPECTED_PUBLIC_TABLES),
            revisions=["wrong_revision"],
            fks=set(integration_conftest.EXPECTED_FOREIGN_KEYS),
            calls=calls,
        )
    assert not any("TRUNCATE" in call for call in calls)


async def test_conftest_cleanup_sql_is_dependency_safe_without_cascade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    await _run_guards_with_fake_engine(
        monkeypatch,
        tables=set(integration_conftest.EXPECTED_PUBLIC_TABLES),
        revisions=[integration_conftest.EXPECTED_ALEMBIC_REVISION],
        fks=set(integration_conftest.EXPECTED_FOREIGN_KEYS),
        calls=calls,
    )

    truncate_calls = [call for call in calls if "TRUNCATE" in call]
    assert len(truncate_calls) == 1
    assert truncate_calls[0] == calls[-1]
    sql = truncate_calls[0].upper()
    assert "CASCADE" not in sql
    assert (
        "NOTIFICATIONS, GRIEVANCE_EVENTS, GRIEVANCES, SYSTEM_SETTINGS, METER_READINGS, "
        "WHATSAPP_MESSAGES, WHATSAPP_SESSIONS, BILLING_RECORDS, CONSUMERS, AUDIT_LOGS, "
        "REFRESH_TOKENS, USERS RESTART IDENTITY"
    ) in sql


# ---------------------------------------------------------------------------
# Alembic test-mode selection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_alembic_test_mode_opt_in(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", value)
    assert alembic_env.is_test_migration_mode() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
def test_alembic_test_mode_disabled(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", value)
    assert alembic_env.is_test_migration_mode() is False


@pytest.mark.parametrize("value", ["maybe", "2", "TRUE-ish", "yes please"])
def test_alembic_test_mode_rejects_unknown_values(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", value)
    with pytest.raises(DatabaseConnectionError, match="ALEMBIC_TEST_MODE"):
        alembic_env.is_test_migration_mode()


@pytest.mark.parametrize("raw_url", INVALID_TEST_URLS)
def test_alembic_rejects_non_test_urls(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch, raw_url: str
) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", raw_url)
    with pytest.raises(DatabaseConnectionError) as exc_info:
        alembic_env.validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


@pytest.mark.parametrize("raw_url", QUERY_FRAGMENT_URLS)
def test_alembic_rejects_query_and_fragment_overrides(alembic_env: Any, raw_url: str) -> None:
    with pytest.raises(DatabaseConnectionError) as exc_info:
        alembic_env.validate_test_database_url(raw_url)
    message = str(exc_info.value)
    assert "supersecret" not in message
    assert "leaked" not in message
    assert "query" in message or "fragment" in message


@pytest.mark.parametrize("raw_url", EMPTY_DELIMITER_URLS)
def test_alembic_rejects_empty_query_and_fragment_delimiters(
    alembic_env: Any, raw_url: str
) -> None:
    with pytest.raises(DatabaseConnectionError, match="query|fragment") as exc_info:
        alembic_env.validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


@pytest.mark.parametrize("raw_url", CONTROL_CHARACTER_URLS)
def test_alembic_rejects_raw_control_characters(alembic_env: Any, raw_url: str) -> None:
    with pytest.raises(DatabaseConnectionError, match="control") as exc_info:
        alembic_env.validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


@pytest.mark.parametrize("raw_url", MULTIPLE_AT_URLS)
def test_alembic_rejects_multiple_at_authority(alembic_env: Any, raw_url: str) -> None:
    with pytest.raises(DatabaseConnectionError, match="host") as exc_info:
        alembic_env.validate_test_database_url(raw_url)
    message = str(exc_info.value)
    assert "supersecret" not in message
    assert "secret" not in message


@pytest.mark.parametrize("raw_url", PERCENT_ENCODED_PATH_URLS)
def test_alembic_rejects_percent_encoded_path_variants(alembic_env: Any, raw_url: str) -> None:
    with pytest.raises(DatabaseConnectionError, match="path|host") as exc_info:
        alembic_env.validate_test_database_url(raw_url)
    assert "supersecret" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("drivername", "host", "port", "database", "expected"),
    [
        ("postgresql", "127.0.0.1", 5433, "utility_connect_test", "scheme"),
        ("postgresql+asyncpg", "localhost", 5433, "utility_connect_test", "host"),
        ("postgresql+asyncpg", "127.0.0.1", 5432, "utility_connect_test", "port"),
        ("postgresql+asyncpg", "127.0.0.1", 5433, "utility_connect", "path"),
    ],
)
def test_alembic_rejects_effective_sqlalchemy_component_mismatch(
    alembic_env: Any,
    monkeypatch: pytest.MonkeyPatch,
    drivername: str,
    host: str,
    port: int,
    database: str,
    expected: str,
) -> None:
    monkeypatch.setattr(
        alembic_env,
        "make_url",
        lambda _url: _FakeParsedUrl(drivername, host, port, database),
    )
    with pytest.raises(DatabaseConnectionError, match=expected):
        alembic_env.validate_test_database_url(VALID_TEST_URL)


def test_alembic_accepts_percent_encoded_credentials(alembic_env: Any) -> None:
    url = "postgresql+asyncpg://postgres:super%40secret@127.0.0.1:5433/utility_connect_test"
    assert alembic_env.validate_test_database_url(url) == url


@pytest.mark.parametrize("raw_url", CREDENTIAL_LEAK_URLS)
def test_alembic_errors_do_not_reveal_credentials(alembic_env: Any, raw_url: str) -> None:
    with pytest.raises(DatabaseConnectionError) as exc_info:
        alembic_env.validate_test_database_url(raw_url)
    message = str(exc_info.value)
    assert LEAK_CHECK_USERNAME not in message
    assert LEAK_CHECK_PASSWORD not in message
    assert LEAK_CHECK_QUERY_VALUE not in message


@pytest.mark.parametrize(("raw_url", "expected"), REJECTED_BEFORE_ENGINE_CASES)
async def test_alembic_rejects_before_engine_creation(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch, raw_url: str, expected: str
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", raw_url)

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("engine creation attempted for an invalid URL")

    monkeypatch.setattr(alembic_env, "create_async_engine", _fail)
    monkeypatch.setattr(alembic_env, "create_db_engine", _fail)
    with pytest.raises(DatabaseConnectionError, match=expected):
        await alembic_env.run_async_migrations()


def test_alembic_test_mode_never_falls_back_to_database_url(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", VALID_TEST_URL)
    with pytest.raises(DatabaseConnectionError, match="TEST_DATABASE_URL"):
        alembic_env.get_database_url()
    with pytest.raises(DatabaseConnectionError, match="TEST_DATABASE_URL"):
        alembic_env.get_test_database_url()


def test_alembic_test_mode_rejects_invalid_test_url_without_fallback(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_DATABASE_URL)
    monkeypatch.setenv("DATABASE_URL", VALID_TEST_URL)
    with pytest.raises(DatabaseConnectionError, match="path"):
        alembic_env.get_database_url()


def test_alembic_test_mode_selects_only_explicit_test_url(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_TEST_URL)
    monkeypatch.setenv("DATABASE_URL", VALID_DATABASE_URL)
    assert alembic_env.get_database_url() == VALID_TEST_URL


def test_alembic_normal_mode_does_not_redirect_to_test_url(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ALEMBIC_TEST_MODE", raising=False)
    monkeypatch.setenv("DATABASE_URL", VALID_DATABASE_URL)
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_TEST_URL)
    monkeypatch.setenv("JWT_SECRET", "0123456789abcdef" * 4)
    get_settings.cache_clear()
    try:
        assert alembic_env.get_database_url() == VALID_DATABASE_URL
    finally:
        get_settings.cache_clear()


def test_alembic_test_mode_rejects_offline_migrations(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_TEST_URL)
    with pytest.raises(DatabaseConnectionError, match="online"):
        alembic_env.run_migrations_offline()


async def test_alembic_unknown_test_mode_value_does_not_create_engine(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "maybe")
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_TEST_URL)
    monkeypatch.setenv("DATABASE_URL", VALID_DATABASE_URL)

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("engine creation attempted for an unknown test mode")

    monkeypatch.setattr(alembic_env, "create_async_engine", _fail)
    monkeypatch.setattr(alembic_env, "create_db_engine", _fail)
    with pytest.raises(DatabaseConnectionError, match="ALEMBIC_TEST_MODE"):
        await alembic_env.run_async_migrations()


async def test_alembic_invalid_url_does_not_create_engine(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_DATABASE_URL)

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("engine creation attempted for an invalid URL")

    monkeypatch.setattr(alembic_env, "create_async_engine", _fail)
    monkeypatch.setattr(alembic_env, "create_db_engine", _fail)
    with pytest.raises(DatabaseConnectionError, match="path"):
        await alembic_env.run_async_migrations()


async def test_alembic_query_override_does_not_create_engine(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", QUERY_FRAGMENT_URLS[0])

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("engine creation attempted for a query-overridden URL")

    monkeypatch.setattr(alembic_env, "create_async_engine", _fail)
    monkeypatch.setattr(alembic_env, "create_db_engine", _fail)
    with pytest.raises(DatabaseConnectionError, match="query"):
        await alembic_env.run_async_migrations()


# ---------------------------------------------------------------------------
# Alembic server identity verification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "row",
    [
        ("PostgreSQL 15.6", "utility_connect_test", 5433),
        ("PostgreSQL 16.4", "utility_connect", 5433),
        ("PostgreSQL 16.4", "utility_connect_test", 5432),
    ],
)
async def test_alembic_identity_verification_rejects_mismatch(
    alembic_env: Any, row: tuple[str, str, int]
) -> None:
    calls: list[str] = []
    connection = _RecordingConnection(row, calls)
    with pytest.raises(DatabaseConnectionError):
        await alembic_env.verify_test_server_identity(connection)


async def test_alembic_identity_verification_accepts_exact_target(
    alembic_env: Any,
) -> None:
    calls: list[str] = []
    connection = _RecordingConnection(("PostgreSQL 16.4", "utility_connect_test", 5433), calls)
    await alembic_env.verify_test_server_identity(connection)
    assert calls == ["execute"]


async def test_alembic_verifies_identity_before_migrations(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_TEST_URL)
    calls: list[str] = []
    connection = _RecordingConnection(("PostgreSQL 16.4", "utility_connect_test", 5433), calls)
    connectable = _FakeConnectable(connection)
    monkeypatch.setattr(alembic_env, "create_async_engine", lambda *_args, **_kwargs: connectable)

    await alembic_env.run_async_migrations()
    assert calls == ["execute", "rollback", "run_sync"]
    assert connectable.disposed is True


async def test_alembic_aborts_before_migrations_on_identity_mismatch(
    alembic_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
    monkeypatch.setenv("TEST_DATABASE_URL", VALID_TEST_URL)
    calls: list[str] = []
    connection = _RecordingConnection(("PostgreSQL 16.4", "utility_connect", 5433), calls)
    connectable = _FakeConnectable(connection)
    monkeypatch.setattr(alembic_env, "create_async_engine", lambda *_args, **_kwargs: connectable)

    with pytest.raises(DatabaseConnectionError, match="utility_connect"):
        await alembic_env.run_async_migrations()
    assert calls == ["execute"]
    assert connectable.disposed is True
