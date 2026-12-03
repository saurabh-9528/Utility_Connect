"""SQLAlchemy ORM models for meter readings and configurable system settings."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ReadingValidationStatus(StrEnum):
    """Allowed validation and review statuses for `meter_readings.validation_status`."""

    AUTO_APPROVED = "AUTO_APPROVED"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class MeterReading(Base):
    """Consumer-submitted meter reading with OCR metadata and Staff/Admin review outcome."""

    __tablename__ = "meter_readings"
    __table_args__ = (
        CheckConstraint(
            "validation_status IN ('AUTO_APPROVED', 'PENDING_REVIEW', 'APPROVED', 'REJECTED')",
            name="validation_status_valid",
        ),
        CheckConstraint(
            "ocr_confidence IS NULL OR (ocr_confidence >= 0 AND ocr_confidence <= 1)",
            name="ocr_confidence_range",
        ),
        CheckConstraint(
            "ocr_extracted_value IS NULL OR ocr_extracted_value >= 0",
            name="ocr_extracted_value_non_negative",
        ),
        CheckConstraint(
            "consumer_confirmed_value IS NULL OR consumer_confirmed_value >= 0",
            name="consumer_confirmed_value_non_negative",
        ),
        CheckConstraint(
            "final_verified_value IS NULL OR final_verified_value >= 0",
            name="final_verified_value_non_negative",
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
    image_path: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    ocr_extracted_value: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    ocr_confidence: Mapped[Decimal | None] = mapped_column(
        Numeric(4, 2),
        nullable=True,
    )
    consumer_confirmed_value: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    final_verified_value: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    validation_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
    )
    flag_reason: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )


class SystemSetting(Base):
    """Configurable system threshold / operational setting stored as JSONB."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(
        String(100),
        primary_key=True,
    )
    value: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )
    description: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
