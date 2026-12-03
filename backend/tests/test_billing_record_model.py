"""Unit tests for the BillingRecord SQLAlchemy model and Alembic metadata discovery."""

from pathlib import Path

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base
from app.modules.consumers.models import BillingRecord, BillingStatus, Consumer

ALEMBIC_ENV = Path(__file__).resolve().parents[1] / "alembic" / "env.py"


def test_billing_record_table_name_and_no_unapproved_or_float_columns() -> None:
    """Verify BillingRecord maps to 'billing_records' with exact approved columns and no Float."""
    assert issubclass(BillingRecord, Base)
    assert BillingRecord.__tablename__ == "billing_records"
    assert "billing_records" in Base.metadata.tables

    table = BillingRecord.__table__
    expected_columns = {
        "id",
        "consumer_id",
        "bill_number",
        "billing_period",
        "previous_reading",
        "current_reading",
        "units_consumed",
        "amount_due",
        "due_date",
        "status",
        "is_sample_data",
        "created_at",
    }
    assert set(table.columns.keys()) == expected_columns

    for forbidden in ("currency", "billing_date", "meter_reading_id", "updated_at"):
        assert forbidden not in table.columns

    for col in table.columns:
        assert not isinstance(col.type, Float)


def test_billing_record_column_types_precision_and_nullability() -> None:
    """Verify Numeric(12, 2), DATE due_date, defaults, and nullability on BillingRecord."""
    table = BillingRecord.__table__

    assert isinstance(table.c.id.type, UUID)
    assert table.c.id.primary_key is True
    assert table.c.id.nullable is False

    assert isinstance(table.c.consumer_id.type, UUID)
    assert table.c.consumer_id.nullable is False

    assert isinstance(table.c.bill_number.type, String)
    assert table.c.bill_number.type.length == 64
    assert table.c.bill_number.nullable is False

    assert isinstance(table.c.billing_period.type, String)
    assert table.c.billing_period.type.length == 32
    assert table.c.billing_period.nullable is False

    for col_name in ("previous_reading", "current_reading", "units_consumed", "amount_due"):
        col = table.c[col_name]
        assert isinstance(col.type, Numeric)
        assert col.type.precision == 12
        assert col.type.scale == 2
        assert col.nullable is False

    assert isinstance(table.c.due_date.type, Date)
    assert table.c.due_date.nullable is False

    assert isinstance(table.c.status.type, String)
    assert table.c.status.type.length == 20
    assert table.c.status.nullable is False

    assert isinstance(table.c.is_sample_data.type, Boolean)
    assert table.c.is_sample_data.nullable is False
    assert table.c.is_sample_data.default.arg is False
    assert table.c.is_sample_data.server_default is not None

    assert isinstance(table.c.created_at.type, DateTime)
    assert table.c.created_at.type.timezone is True
    assert table.c.created_at.nullable is False
    assert table.c.created_at.server_default is not None


def test_billing_record_constraints_fk_and_relationships() -> None:
    """Verify unique, FK ON DELETE RESTRICT, CHECK constraints, BillingStatus, and relationships."""
    table = BillingRecord.__table__

    unique_cols = {
        tuple(c.name for c in con.columns)
        for con in table.constraints
        if isinstance(con, UniqueConstraint)
    }
    assert ("bill_number",) in unique_cols
    assert ("consumer_id", "billing_period") in unique_cols

    indexed_cols = {tuple(col.name for col in idx.columns) for idx in table.indexes}
    assert ("consumer_id",) in indexed_cols

    fks = list(table.foreign_keys)
    assert len(fks) == 1
    assert fks[0].target_fullname == "consumers.id"
    assert fks[0].ondelete == "RESTRICT"

    check_sql = [
        str(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
    ]
    assert any("previous_reading >= 0" in sql for sql in check_sql)
    assert any("current_reading >= previous_reading" in sql for sql in check_sql)
    assert any("units_consumed >= 0" in sql for sql in check_sql)
    assert any("amount_due >= 0" in sql for sql in check_sql)
    assert any(
        "PAID" in sql and "UNPAID" in sql and "OVERDUE" in sql for sql in check_sql
    )

    assert set(BillingStatus) == {
        BillingStatus.PAID,
        BillingStatus.UNPAID,
        BillingStatus.OVERDUE,
    }

    # Bidirectional relationships without cascade deletion or eager loading
    c_rel = Consumer.billing_records.property
    b_rel = BillingRecord.consumer.property
    assert c_rel.back_populates == "consumer"
    assert b_rel.back_populates == "billing_records"
    assert c_rel.lazy == "select"
    assert b_rel.lazy == "select"
    assert c_rel.passive_deletes is True
    assert "delete" not in c_rel.cascade


def test_alembic_env_discovers_billing_records_model() -> None:
    """Verify alembic/env.py discovers billing_records in Base.metadata."""
    env_source = ALEMBIC_ENV.read_text(encoding="utf-8")
    assert "app.modules.consumers.models" in env_source
    assert "billing_records" in Base.metadata.tables
