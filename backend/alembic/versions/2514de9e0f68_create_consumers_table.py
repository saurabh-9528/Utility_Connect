"""create_consumers_table

Revision ID: 2514de9e0f68
Revises: 42fa4f402737
Create Date: 2026-12-02 16:39:36.638538

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2514de9e0f68"
down_revision: str | Sequence[str] | None = "42fa4f402737"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "consumers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("consumer_number", sa.String(length=32), nullable=False),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("phone_number", sa.String(length=20), nullable=False),
        sa.Column("demo_pin_hash", sa.String(length=255), nullable=True),
        sa.Column("expected_digit_count", sa.Integer(), nullable=True),
        sa.Column("address", sa.String(length=500), nullable=False),
        sa.Column("meter_serial", sa.String(length=64), nullable=False),
        sa.Column("tariff_category", sa.String(length=50), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "is_sample_data", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "expected_digit_count IS NULL OR "
            "(expected_digit_count >= 1 AND expected_digit_count <= 12)",
            name=op.f("ck_consumers_expected_digit_count_range"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_consumers")),
        sa.UniqueConstraint("consumer_number", name=op.f("uq_consumers_consumer_number")),
        sa.UniqueConstraint("phone_number", name=op.f("uq_consumers_phone_number")),
    )
    op.create_index(
        op.f("ix_consumers_meter_serial"), "consumers", ["meter_serial"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_consumers_meter_serial"), table_name="consumers")
    op.drop_table("consumers")
