"""create_billing_records_table

Revision ID: a3179ca42c00
Revises: 2514de9e0f68
Create Date: 2026-12-02 16:40:31.939182

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3179ca42c00"
down_revision: str | Sequence[str] | None = "2514de9e0f68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "billing_records",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("consumer_id", sa.UUID(), nullable=False),
        sa.Column("bill_number", sa.String(length=64), nullable=False),
        sa.Column("billing_period", sa.String(length=32), nullable=False),
        sa.Column("previous_reading", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("current_reading", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("units_consumed", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("amount_due", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "is_sample_data", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('PAID', 'UNPAID', 'OVERDUE')",
            name=op.f("ck_billing_records_status_valid"),
        ),
        sa.CheckConstraint(
            "amount_due >= 0",
            name=op.f("ck_billing_records_amount_due_non_negative"),
        ),
        sa.CheckConstraint(
            "current_reading >= previous_reading",
            name=op.f("ck_billing_records_current_reading_ge_previous"),
        ),
        sa.CheckConstraint(
            "previous_reading >= 0",
            name=op.f("ck_billing_records_previous_reading_non_negative"),
        ),
        sa.CheckConstraint(
            "units_consumed >= 0",
            name=op.f("ck_billing_records_units_consumed_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["consumer_id"],
            ["consumers.id"],
            name=op.f("fk_billing_records_consumer_id_consumers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_records")),
        sa.UniqueConstraint("bill_number", name=op.f("uq_billing_records_bill_number")),
        sa.UniqueConstraint("consumer_id", "billing_period", name="consumer_period"),
    )
    op.create_index(
        op.f("ix_billing_records_consumer_id"),
        "billing_records",
        ["consumer_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_billing_records_consumer_id"), table_name="billing_records")
    op.drop_table("billing_records")
