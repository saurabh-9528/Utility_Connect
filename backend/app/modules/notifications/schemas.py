"""Pydantic schemas for outbound consumer notifications."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.modules.notifications.models import NotificationStatus


class NotificationResponse(BaseModel):
    """Serialized Notification record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    consumer_id: uuid.UUID
    event_type: str
    payload: dict[str, Any]
    status: NotificationStatus
    attempts: int
    last_error: str | None
    created_at: datetime
    sent_at: datetime | None
