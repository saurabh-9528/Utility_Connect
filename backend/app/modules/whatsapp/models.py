"""SQLAlchemy ORM models for WhatsApp conversational sessions and message logs."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class WhatsAppSessionState(StrEnum):
    """Conversational state machine states for `whatsapp_sessions.current_state`."""

    IDLE = "IDLE"
    AWAITING_CONSUMER_NUMBER = "AWAITING_CONSUMER_NUMBER"
    AWAITING_PIN = "AWAITING_PIN"
    VERIFIED = "VERIFIED"
    AWAITING_READING_INPUT = "AWAITING_READING_INPUT"
    AWAITING_READING_CONFIRM = "AWAITING_READING_CONFIRM"
    AWAITING_GRIEVANCE_CATEGORY = "AWAITING_GRIEVANCE_CATEGORY"
    AWAITING_GRIEVANCE_DESCRIPTION = "AWAITING_GRIEVANCE_DESCRIPTION"
    AWAITING_TICKET_ID = "AWAITING_TICKET_ID"


class WhatsAppDirection(StrEnum):
    """Message direction for `whatsapp_messages.direction`."""

    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


class WhatsAppMessageType(StrEnum):
    """Supported WhatsApp message types."""

    TEXT = "TEXT"
    IMAGE = "IMAGE"
    INTERACTIVE = "INTERACTIVE"


class WhatsAppMessageStatus(StrEnum):
    """Delivery/processing status for `whatsapp_messages.status`."""

    RECEIVED = "RECEIVED"
    QUEUED = "QUEUED"
    SENT = "SENT"
    FAILED = "FAILED"
    MOCKED = "MOCKED"


class WhatsAppSession(Base):
    """Per-phone WhatsApp conversational state and consumer verification session."""

    __tablename__ = "whatsapp_sessions"
    __table_args__ = (CheckConstraint("failed_attempts >= 0", name="failed_attempts_non_negative"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    phone_number: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        unique=True,
    )
    consumer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("consumers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    current_state: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default=WhatsAppSessionState.IDLE.value,
        server_default=text("'IDLE'"),
    )
    state_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    is_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    failed_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class WhatsAppMessage(Base):
    """Inbound and outbound WhatsApp message log with `wamid` idempotency."""

    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        CheckConstraint(
            "direction IN ('INBOUND', 'OUTBOUND')",
            name="direction_valid",
        ),
        CheckConstraint(
            "message_type IN ('TEXT', 'IMAGE', 'INTERACTIVE')",
            name="message_type_valid",
        ),
        CheckConstraint(
            "status IN ('RECEIVED', 'QUEUED', 'SENT', 'FAILED', 'MOCKED')",
            name="status_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    wamid: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        unique=True,
    )
    phone_number: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
    )
    direction: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )
    message_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    content_summary: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
