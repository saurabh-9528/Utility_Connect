"""Unit tests for the AuditLog SQLAlchemy model and Alembic metadata discovery."""

from pathlib import Path

from sqlalchemy import DateTime, String
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base
from app.modules.audit.models import AuditLog

ALEMBIC_ENV = Path(__file__).resolve().parents[1] / "alembic" / "env.py"


def test_audit_log_table_name_and_immutability_shape() -> None:
    """Verify AuditLog uses Base, maps to 'audit_logs', and omits updated_at."""
    assert issubclass(AuditLog, Base)
    assert AuditLog.__tablename__ == "audit_logs"
    assert "audit_logs" in Base.metadata.tables
    assert "updated_at" not in AuditLog.__table__.columns


def test_audit_log_columns_types_and_nullability() -> None:
    """Verify exact columns, SQLAlchemy types, and nullability on AuditLog."""
    table = AuditLog.__table__
    expected_columns = {
        "id",
        "actor_id",
        "actor_role",
        "action",
        "entity_type",
        "entity_id",
        "metadata",
        "ip_address",
        "created_at",
    }
    assert set(table.columns.keys()) == expected_columns

    assert isinstance(table.c.id.type, UUID)
    assert table.c.id.primary_key is True
    assert table.c.id.nullable is False

    assert isinstance(table.c.actor_id.type, UUID)
    assert table.c.actor_id.nullable is True

    assert isinstance(table.c.actor_role.type, String)
    assert table.c.actor_role.type.length == 32
    assert table.c.actor_role.nullable is False

    assert isinstance(table.c.action.type, String)
    assert table.c.action.type.length == 100
    assert table.c.action.nullable is False

    assert isinstance(table.c.entity_type.type, String)
    assert table.c.entity_type.type.length == 64
    assert table.c.entity_type.nullable is False

    assert isinstance(table.c.entity_id.type, String)
    assert table.c.entity_id.type.length == 64
    assert table.c.entity_id.nullable is True

    assert isinstance(table.c.metadata.type, JSONB)
    assert table.c.metadata.nullable is False
    assert table.c.metadata.server_default is not None

    assert isinstance(table.c.ip_address.type, String)
    assert table.c.ip_address.type.length == 45
    assert table.c.ip_address.nullable is True

    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is False
    assert table.c.created_at.server_default is not None


def test_audit_log_indexes_and_no_destructive_fk() -> None:
    """Verify indexes on actor_id, action, created_at and no cascading user FK."""
    table = AuditLog.__table__
    assert list(table.foreign_keys) == []

    indexed_cols = {tuple(col.name for col in idx.columns) for idx in table.indexes}
    assert ("actor_id",) in indexed_cols
    assert ("action",) in indexed_cols
    assert ("created_at",) in indexed_cols


def test_alembic_discovers_all_three_phase2_models() -> None:
    """Verify alembic/env.py imports both auth and audit models for metadata discovery."""
    env_source = ALEMBIC_ENV.read_text(encoding="utf-8")
    assert "app.modules.auth.models" in env_source
    assert "app.modules.audit.models" in env_source
    assert {"users", "refresh_tokens", "audit_logs"}.issubset(
        Base.metadata.tables.keys()
    )
