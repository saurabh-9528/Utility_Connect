"""Tests for Alembic configuration, async env setup, and metadata discovery."""

import ast
import secrets
from pathlib import Path

import pytest

from alembic.config import Config
from alembic.script import ScriptDirectory
from app.core.config import get_settings
from app.core.database import NAMING_CONVENTION, Base

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_ROOT / "alembic.ini"
ALEMBIC_DIR = BACKEND_ROOT / "alembic"
ALEMBIC_ENV = ALEMBIC_DIR / "env.py"


def test_alembic_ini_and_script_directory() -> None:
    """Verify alembic.ini has no hardcoded URL and ScriptDirectory initializes cleanly."""
    assert ALEMBIC_INI.is_file()
    assert ALEMBIC_DIR.is_dir()
    assert ALEMBIC_ENV.is_file()

    cfg = Config(str(ALEMBIC_INI))
    assert not (cfg.get_main_option("sqlalchemy.url") or "").strip()

    script_dir = ScriptDirectory.from_config(cfg)
    assert Path(script_dir.dir).resolve() == ALEMBIC_DIR.resolve()
    assert script_dir.get_heads() == ["e44d0a68fd48"]

    revisions = list(script_dir.walk_revisions())
    assert [rev.revision for rev in revisions] == [
        "e44d0a68fd48",
        "7d767ef9380b",
        "d3928be83777",
        "140fce087205",
        "a3179ca42c00",
        "2514de9e0f68",
        "42fa4f402737",
    ]
    assert revisions[0].down_revision == "7d767ef9380b"
    assert revisions[1].down_revision == "d3928be83777"
    assert revisions[2].down_revision == "140fce087205"
    assert revisions[3].down_revision == "a3179ca42c00"
    assert revisions[4].down_revision == "2514de9e0f68"
    assert revisions[5].down_revision == "42fa4f402737"
    assert revisions[6].down_revision is None


def test_alembic_env_wires_base_metadata_and_compare_options() -> None:
    """Verify alembic/env.py binds Base.metadata and enables type/default diffing."""
    source = ALEMBIC_ENV.read_text(encoding="utf-8")
    tree = ast.parse(source)

    assert "target_metadata = Base.metadata" in source
    assert "compare_type=True" in source
    assert "compare_server_default=True" in source
    assert "create_db_engine" in source
    assert Base.metadata.naming_convention == NAMING_CONVENTION

    defined_funcs = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    assert {
        "get_database_url",
        "run_migrations_offline",
        "run_async_migrations",
        "run_migrations_online",
    }.issubset(defined_funcs)


def test_settings_provides_asyncpg_database_url_without_exposure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify configured DATABASE_URL uses postgresql+asyncpg:// and is wrapped in SecretStr."""
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    get_settings.cache_clear()
    try:
        secret = get_settings().database_url
        assert "SecretStr" in type(secret).__name__
        raw = secret.get_secret_value().strip()
        assert raw.startswith("postgresql+asyncpg://")
        assert "utility_connect" in raw
    finally:
        get_settings.cache_clear()


def test_phase3_migrations_are_separate_and_models_discovered() -> None:
    """Verify Consumer and BillingRecord migrations are separate and discoverable."""
    versions_dir = ALEMBIC_DIR / "versions"
    consumer_src = (versions_dir / "2514de9e0f68_create_consumers_table.py").read_text(
        encoding="utf-8"
    )
    billing_src = (
        versions_dir / "a3179ca42c00_create_billing_records_table.py"
    ).read_text(encoding="utf-8")

    assert 'op.create_table(\n        "consumers",' in consumer_src
    assert "billing_records" not in consumer_src
    assert 'op.create_table(\n        "billing_records",' in billing_src
    assert 'op.create_table(\n        "consumers",' not in billing_src
    assert 'ondelete="RESTRICT"' in billing_src
    assert 'name="consumer_period"' in billing_src

    import app.modules.audit.models  # noqa: F401
    import app.modules.auth.models  # noqa: F401
    import app.modules.consumers.models  # noqa: F401
    import app.modules.grievances.models  # noqa: F401
    import app.modules.notifications.models  # noqa: F401
    import app.modules.readings.models  # noqa: F401
    import app.modules.whatsapp.models  # noqa: F401

    assert {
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
    }.issubset(Base.metadata.tables.keys())
