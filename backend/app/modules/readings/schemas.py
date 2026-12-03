"""Pydantic schemas for meter reading submission and Staff/Admin review."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.readings.models import ReadingValidationStatus


class MeterReadingSubmit(BaseModel):
    """Payload for submitting a meter reading for automated validation."""

    model_config = ConfigDict(extra="forbid")

    image_path: str = Field(min_length=1, max_length=255)
    consumer_confirmed_value: Decimal = Field(ge=0)
    ocr_extracted_value: Decimal | None = Field(default=None, ge=0)
    ocr_confidence: Decimal | None = Field(default=None, ge=0, le=1)


class MeterReadingApproveRequest(BaseModel):
    """Optional note when approving a pending reading as-is."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class MeterReadingCorrectRequest(BaseModel):
    """Payload for correcting and approving a pending meter reading."""

    model_config = ConfigDict(extra="forbid")

    final_verified_value: Decimal = Field(ge=0)
    note: str | None = Field(default=None, max_length=500)


class MeterReadingRejectRequest(BaseModel):
    """Payload for rejecting a pending meter reading with a mandatory reason."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def _strip_reason(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("reason must be a string.")
        stripped = value.strip()
        if len(stripped) < 3:
            raise ValueError("reason must be at least 3 non-whitespace characters.")
        return stripped


class MeterReadingResponse(BaseModel):
    """Serialized MeterReading record returned by `/api/v1/readings/*`."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    consumer_id: uuid.UUID
    image_path: str
    ocr_extracted_value: Decimal | None
    ocr_confidence: Decimal | None
    consumer_confirmed_value: Decimal | None
    final_verified_value: Decimal | None
    validation_status: ReadingValidationStatus
    flag_reason: str | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime


class MeterReadingListResponse(BaseModel):
    """Paginated list of MeterReading records."""

    items: list[MeterReadingResponse]
    total: int
    page: int
    page_size: int
