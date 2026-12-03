"""Unit tests for the User SQLAlchemy model and Alembic metadata discovery."""

from pathlib import Path

from sqlalchemy import Boolean, CheckConstraint, DateTime, String
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base, TimestampMixin
from app.modules.auth.models import User, UserRole

ALEMBIC_ENV = Path(__file__).resolve().parents[1] / "alembic" / "env.py"


def test_user_table_name_and_inheritance() -> None:
    """Verify User uses existing Base and TimestampMixin and maps to 'users'."""
    assert issubclass(User, Base)
    assert issubclass(User, TimestampMixin)
    assert User.__tablename__ == "users"
    assert "users" in Base.metadata.tables


def test_user_columns_types_and_nullability() -> None:
    """Verify exact columns, SQLAlchemy types, and nullability on User."""
    table = User.__table__
    expected_columns = {
        "id",
        "email",
        "password_hash",
        "full_name",
        "role",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert set(table.columns.keys()) == expected_columns

    assert isinstance(table.c.id.type, UUID)
    assert table.c.id.primary_key is True
    assert table.c.id.nullable is False

    assert isinstance(table.c.email.type, String)
    assert table.c.email.type.length == 255
    assert table.c.email.nullable is False

    assert isinstance(table.c.password_hash.type, String)
    assert table.c.password_hash.type.length == 255
    assert table.c.password_hash.nullable is False

    assert isinstance(table.c.full_name.type, String)
    assert table.c.full_name.type.length == 150
    assert table.c.full_name.nullable is False

    assert isinstance(table.c.role.type, String)
    assert table.c.role.type.length == 20
    assert table.c.role.nullable is False

    assert isinstance(table.c.is_active.type, Boolean)
    assert table.c.is_active.nullable is False

    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is False

    assert isinstance(table.c.updated_at.type, DateTime)
    assert table.c.updated_at.type.timezone is True
    assert table.c.updated_at.nullable is False


def test_user_constraints_indexes_and_defaults() -> None:
    """Verify email uniqueness/index, role check constraint, and is_active default."""
    table = User.__table__

    assert any(
        idx.unique and [col.name for col in idx.columns] == ["email"]
        for idx in table.indexes
    )

    check_constraints = [c for c in table.constraints if isinstance(c, CheckConstraint)]
    assert any("ADMIN" in str(c.sqltext) and "STAFF" in str(c.sqltext) for c in check_constraints)

    assert set(UserRole) == {UserRole.ADMIN, UserRole.STAFF}
    assert table.c.is_active.default.arg is True
    assert table.c.is_active.server_default is not None


def test_alembic_env_imports_auth_models_for_discovery() -> None:
    """Verify alembic/env.py imports app.modules.auth.models for metadata discovery."""
    env_source = ALEMBIC_ENV.read_text(encoding="utf-8")
    assert "app.modules.auth.models" in env_source
    assert "users" in Base.metadata.tables
