"""SQLAlchemy ORM models for consumers and sample/demo billing records."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin


class BillingStatus(StrEnum):
    """Authorized payment/billing status values for BillingRecord."""

    PAID = "PAID"
    UNPAID = "UNPAID"
    OVERDUE = "OVERDUE"


class Consumer(TimestampMixin, Base):
    """Utility consumer profile (deactivated via `is_active`, never deleted)."""

    __tablename__ = "consumers"
    __table_args__ = (
        CheckConstraint(
            "expected_digit_count IS NULL OR "
            "(expected_digit_count >= 1 AND expected_digit_count <= 12)",
            name="expected_digit_count_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    consumer_number: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        unique=True,
    )
    full_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )
    phone_number: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        unique=True,
    )
    demo_pin_hash: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    expected_digit_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    address: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )
    meter_serial: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    tariff_category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    is_sample_data: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    billing_records: Mapped[list["BillingRecord"]] = relationship(
        "BillingRecord",
        back_populates="consumer",
        passive_deletes=True,
        lazy="select",
    )


class BillingRecord(Base):
    """Historical utility billing statement linked to a Consumer."""

    __tablename__ = "billing_records"
    __table_args__ = (
        UniqueConstraint("consumer_id", "billing_period", name="consumer_period"),
        CheckConstraint("previous_reading >= 0", name="previous_reading_non_negative"),
        CheckConstraint(
            "current_reading >= previous_reading",
            name="current_reading_ge_previous",
        ),
        CheckConstraint("units_consumed >= 0", name="units_consumed_non_negative"),
        CheckConstraint("amount_due >= 0", name="amount_due_non_negative"),
        CheckConstraint(
            "status IN ('PAID', 'UNPAID', 'OVERDUE')",
            name="status_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    consumer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("consumers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    bill_number: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
    )
    billing_period: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )
    previous_reading: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )
    current_reading: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )
    units_consumed: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )
    amount_due: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )
    due_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    is_sample_data: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    consumer: Mapped[Consumer] = relationship(
        "Consumer",
        back_populates="billing_records",
        lazy="select",
    )
