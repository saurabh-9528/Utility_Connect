"""Unit tests for the RefreshToken SQLAlchemy model and Alembic metadata discovery."""

from sqlalchemy import DateTime, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base
from app.modules.auth.models import RefreshToken


def test_refresh_token_table_name_and_inheritance() -> None:
    """Verify RefreshToken uses existing Base and maps to 'refresh_tokens'."""
    assert issubclass(RefreshToken, Base)
    assert RefreshToken.__tablename__ == "refresh_tokens"
    assert "refresh_tokens" in Base.metadata.tables


def test_refresh_token_columns_types_and_nullability() -> None:
    """Verify exact columns, SQLAlchemy types, and nullability on RefreshToken."""
    table = RefreshToken.__table__
    expected_columns = {
        "id",
        "user_id",
        "token_hash",
        "family_id",
        "expires_at",
        "revoked_at",
        "created_at",
    }
    assert set(table.columns.keys()) == expected_columns

    assert isinstance(table.c.id.type, UUID)
    assert table.c.id.primary_key is True
    assert table.c.id.nullable is False

    assert isinstance(table.c.user_id.type, UUID)
    assert table.c.user_id.nullable is False

    assert isinstance(table.c.token_hash.type, String)
    assert table.c.token_hash.type.length == 64
    assert table.c.token_hash.nullable is False

    assert isinstance(table.c.family_id.type, UUID)
    assert table.c.family_id.nullable is False

    assert isinstance(table.c.expires_at.type, DateTime)
    assert table.c.expires_at.type.timezone is True
    assert table.c.expires_at.nullable is False

    assert isinstance(table.c.revoked_at.type, DateTime)
    assert table.c.revoked_at.type.timezone is True
    assert table.c.revoked_at.nullable is True

    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is False
    assert table.c.created_at.server_default is not None


def test_refresh_token_foreign_key_constraints_and_indexes() -> None:
    """Verify user_id FK (CASCADE), token_hash uniqueness, and required indexes."""
    table = RefreshToken.__table__

    fks = list(table.foreign_keys)
    assert len(fks) == 1
    assert fks[0].column.table.name == "users"
    assert fks[0].column.name == "id"
    assert fks[0].ondelete == "CASCADE"

    assert any(
        isinstance(c, UniqueConstraint) and [col.name for col in c.columns] == ["token_hash"]
        for c in table.constraints
    )

    indexed_cols = {
        tuple(col.name for col in idx.columns) for idx in table.indexes
    }
    assert ("user_id",) in indexed_cols
    assert ("family_id",) in indexed_cols
    assert ("expires_at",) in indexed_cols


def test_alembic_discovers_refresh_tokens_metadata() -> None:
    """Verify Base.metadata exposes both users and refresh_tokens for Alembic."""
    assert {"users", "refresh_tokens"}.issubset(Base.metadata.tables.keys())
