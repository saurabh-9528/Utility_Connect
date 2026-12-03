"""Pydantic schemas for billing grievances and timeline events."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.grievances.models import (
    GrievanceActorType,
    GrievanceCategory,
    GrievanceEventType,
    GrievancePriority,
    GrievanceStatus,
)


def _validate_non_empty_text(value: object, *, field_name: str, min_len: int, max_len: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    stripped = value.strip()
    if len(stripped) < min_len or len(stripped) > max_len:
        raise ValueError(f"{field_name} must be between {min_len} and {max_len} characters.")
    return stripped


class GrievanceCreate(BaseModel):
    """Payload for creating a new billing grievance ticket."""

    model_config = ConfigDict(extra="forbid")

    consumer_id: uuid.UUID
    category: GrievanceCategory
    description: str
    priority: GrievancePriority = GrievancePriority.MEDIUM
    related_reading_id: uuid.UUID | None = None
    attachment_path: str | None = Field(default=None, max_length=255)
    auto_assign: bool = True

    @field_validator("description", mode="before")
    @classmethod
    def _validate_description(cls, value: object) -> str:
        return _validate_non_empty_text(value, field_name="description", min_len=5, max_len=2000)


class GrievanceAssignRequest(BaseModel):
    """Payload for assigning a grievance to an active Staff/Admin user."""

    model_config = ConfigDict(extra="forbid")

    assigned_to: uuid.UUID
    note: str = "Assigned via operations queue."

    @field_validator("note", mode="before")
    @classmethod
    def _validate_note(cls, value: object) -> str:
        return _validate_non_empty_text(value, field_name="note", min_len=1, max_len=1000)


class GrievanceStatusUpdateRequest(BaseModel):
    """Payload for transitioning a grievance status."""

    model_config = ConfigDict(extra="forbid")

    status: GrievanceStatus
    note: str

    @field_validator("note", mode="before")
    @classmethod
    def _validate_note(cls, value: object) -> str:
        return _validate_non_empty_text(value, field_name="note", min_len=3, max_len=1000)


class GrievanceCommentRequest(BaseModel):
    """Payload for appending a comment event to a grievance."""

    model_config = ConfigDict(extra="forbid")

    note: str
    is_internal: bool = False

    @field_validator("note", mode="before")
    @classmethod
    def _validate_note(cls, value: object) -> str:
        return _validate_non_empty_text(value, field_name="note", min_len=1, max_len=2000)


class GrievanceEventResponse(BaseModel):
    """Serialized GrievanceEvent timeline entry."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    grievance_id: uuid.UUID
    actor_type: GrievanceActorType
    actor_id: uuid.UUID | None
    event_type: GrievanceEventType
    old_value: str | None
    new_value: str | None
    note: str
    is_internal: bool
    created_at: datetime


class GrievanceResponse(BaseModel):
    """Serialized Grievance ticket summary."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ticket_id: str
    consumer_id: uuid.UUID
    related_reading_id: uuid.UUID | None
    category: GrievanceCategory
    description: str
    attachment_path: str | None
    status: GrievanceStatus
    priority: GrievancePriority
    assigned_to: uuid.UUID | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class GrievanceDetailResponse(GrievanceResponse):
    """Grievance ticket including ordered timeline events."""

    events: list[GrievanceEventResponse]


class GrievanceListResponse(BaseModel):
    """Paginated list of Grievance tickets."""

    items: list[GrievanceResponse]
    total: int
    page: int
    page_size: int
