"""Unit tests for the Consumer SQLAlchemy model and Alembic metadata discovery."""

from pathlib import Path

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base, TimestampMixin
from app.modules.consumers.models import Consumer

ALEMBIC_ENV = Path(__file__).resolve().parents[1] / "alembic" / "env.py"


def test_consumer_table_name_inheritance_and_no_email() -> None:
    """Verify Consumer inherits Base/TimestampMixin, maps to 'consumers', and omits email."""
    assert issubclass(Consumer, Base)
    assert issubclass(Consumer, TimestampMixin)
    assert Consumer.__tablename__ == "consumers"
    assert "consumers" in Base.metadata.tables
    assert "email" not in Consumer.__table__.columns


def test_consumer_columns_types_and_nullability() -> None:
    """Verify exact columns, SQLAlchemy types, lengths, and nullability on Consumer."""
    table = Consumer.__table__
    expected_columns = {
        "id",
        "consumer_number",
        "full_name",
        "phone_number",
        "demo_pin_hash",
        "expected_digit_count",
        "address",
        "meter_serial",
        "tariff_category",
        "is_active",
        "is_sample_data",
        "created_at",
        "updated_at",
    }
    assert set(table.columns.keys()) == expected_columns

    assert isinstance(table.c.id.type, UUID)
    assert table.c.id.primary_key is True
    assert table.c.id.nullable is False

    assert isinstance(table.c.consumer_number.type, String)
    assert table.c.consumer_number.type.length == 32
    assert table.c.consumer_number.nullable is False

    assert isinstance(table.c.full_name.type, String)
    assert table.c.full_name.type.length == 150
    assert table.c.full_name.nullable is False

    assert isinstance(table.c.phone_number.type, String)
    assert table.c.phone_number.type.length == 20
    assert table.c.phone_number.nullable is False

    assert isinstance(table.c.demo_pin_hash.type, String)
    assert table.c.demo_pin_hash.type.length == 255
    assert table.c.demo_pin_hash.nullable is True

    assert isinstance(table.c.expected_digit_count.type, Integer)
    assert table.c.expected_digit_count.nullable is True

    assert isinstance(table.c.address.type, String)
    assert table.c.address.type.length == 500
    assert table.c.address.nullable is False

    assert isinstance(table.c.meter_serial.type, String)
    assert table.c.meter_serial.type.length == 64
    assert table.c.meter_serial.nullable is False

    assert isinstance(table.c.tariff_category.type, String)
    assert table.c.tariff_category.type.length == 50
    assert table.c.tariff_category.nullable is False

    assert isinstance(table.c.is_active.type, Boolean)
    assert table.c.is_active.nullable is False

    assert isinstance(table.c.is_sample_data.type, Boolean)
    assert table.c.is_sample_data.nullable is False

    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is False

    assert isinstance(table.c.updated_at.type, DateTime)
    assert table.c.updated_at.type.timezone is True
    assert table.c.updated_at.nullable is False


def test_consumer_constraints_defaults_and_minimal_indexes() -> None:
    """Verify unique constraints, expected_digit_count check, defaults, and no extra indexes."""
    table = Consumer.__table__

    unique_cols = {
        tuple(c.name for c in con.columns)
        for con in table.constraints
        if isinstance(con, UniqueConstraint)
    }
    assert ("consumer_number",) in unique_cols
    assert ("phone_number",) in unique_cols

    # Only meter_serial has an explicit non-unique index; no duplicate indexes on unique columns
    indexed_cols = {tuple(col.name for col in idx.columns) for idx in table.indexes}
    assert indexed_cols == {("meter_serial",)}

    check_sql = [
        str(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
    ]
    assert any(
        "expected_digit_count" in sql and "1" in sql and "12" in sql for sql in check_sql
    )

    assert table.c.is_active.default.arg is True
    assert table.c.is_active.server_default is not None
    assert table.c.is_sample_data.default.arg is False
    assert table.c.is_sample_data.server_default is not None


def test_alembic_env_discovers_consumers_model() -> None:
    """Verify alembic/env.py imports app.modules.consumers.models for metadata discovery."""
    env_source = ALEMBIC_ENV.read_text(encoding="utf-8")
    assert "app.modules.consumers.models" in env_source
    assert "consumers" in Base.metadata.tables
