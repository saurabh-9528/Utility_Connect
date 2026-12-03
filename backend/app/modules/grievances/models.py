"""SQLAlchemy ORM models for billing grievances and immutable grievance timeline events."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, TimestampMixin


class GrievanceCategory(StrEnum):
    """Supported grievance categories per PRD FR-GRV-01."""

    HIGH_BILL = "HIGH_BILL"
    WRONG_READING = "WRONG_READING"
    ESTIMATED_BILL = "ESTIMATED_BILL"
    PAYMENT_NOT_REFLECTED = "PAYMENT_NOT_REFLECTED"
    OTHER = "OTHER"


class GrievanceStatus(StrEnum):
    """Grievance lifecycle statuses per PRD FR-TRK-02."""

    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    PENDING_CONSUMER = "PENDING_CONSUMER"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"
    REJECTED = "REJECTED"


class GrievancePriority(StrEnum):
    """Grievance priority levels."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class GrievanceActorType(StrEnum):
    """Actor types for `grievance_events.actor_type`."""

    CONSUMER = "CONSUMER"
    STAFF = "STAFF"
    ADMIN = "ADMIN"
    SYSTEM = "SYSTEM"


class GrievanceEventType(StrEnum):
    """Event types for `grievance_events.event_type`."""

    STATUS_CHANGE = "STATUS_CHANGE"
    COMMENT = "COMMENT"
    ASSIGNMENT = "ASSIGNMENT"


class Grievance(TimestampMixin, Base):
    """Billing grievance ticket linked to a Consumer and optional MeterReading."""

    __tablename__ = "grievances"
    __table_args__ = (
        CheckConstraint(
            "category IN ('HIGH_BILL', 'WRONG_READING', 'ESTIMATED_BILL', "
            "'PAYMENT_NOT_REFLECTED', 'OTHER')",
            name="category_valid",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'IN_PROGRESS', 'PENDING_CONSUMER', "
            "'RESOLVED', 'CLOSED', 'REJECTED')",
            name="status_valid",
        ),
        CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH')",
            name="priority_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    ticket_id: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        unique=True,
    )
    consumer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("consumers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    related_reading_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("meter_readings.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    category: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    attachment_path: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=GrievanceStatus.OPEN.value,
        server_default=text("'OPEN'"),
        index=True,
    )
    priority: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=GrievancePriority.MEDIUM.value,
        server_default=text("'MEDIUM'"),
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    events: Mapped[list["GrievanceEvent"]] = relationship(
        "GrievanceEvent",
        back_populates="grievance",
        cascade="all, delete-orphan",
        order_by="GrievanceEvent.created_at.asc()",
        lazy="select",
    )


class GrievanceEvent(Base):
    """Append-only timeline event for a Grievance ticket."""

    __tablename__ = "grievance_events"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('CONSUMER', 'STAFF', 'ADMIN', 'SYSTEM')",
            name="actor_type_valid",
        ),
        CheckConstraint(
            "event_type IN ('STATUS_CHANGE', 'COMMENT', 'ASSIGNMENT')",
            name="event_type_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    grievance_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("grievances.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
    )
    old_value: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    new_value: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    note: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    is_internal: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    grievance: Mapped[Grievance] = relationship(
        "Grievance",
        back_populates="events",
        lazy="select",
    )
