"""Pydantic schemas for Admin operational analytics, WhatsApp logs, and Audit logs."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class OperationalKPIResponse(BaseModel):
    """Aggregated operational KPIs across consumers, readings, grievances, and messaging."""

    total_consumers: int
    active_consumers: int
    total_bills: int
    unpaid_or_overdue_bills: int
    total_readings: int
    auto_approved_readings: int
    pending_review_readings: int
    approved_readings: int
    rejected_readings: int
    avg_ocr_confidence: float | None
    total_grievances: int
    open_grievances: int
    resolved_or_closed_grievances: int
    avg_resolution_hours: float | None
    total_whatsapp_messages: int
    mocked_notifications: int


class WhatsAppLogItem(BaseModel):
    """Masked WhatsApp activity log item."""

    id: uuid.UUID
    wamid: str | None
    phone_number: str
    direction: str
    message_type: str
    content_summary: str
    status: str
    created_at: datetime


class WhatsAppLogListResponse(BaseModel):
    """Paginated list of masked WhatsApp activity logs."""

    items: list[WhatsAppLogItem]
    total: int
    page: int
    page_size: int


class AuditLogItem(BaseModel):
    """Immutable security/operational audit log item."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID | None
    actor_role: str
    action: str
    entity_type: str
    entity_id: str | None
    metadata_: dict[str, Any]
    ip_address: str | None
    created_at: datetime


class AuditLogListResponse(BaseModel):
    """Paginated list of immutable audit logs."""

    items: list[AuditLogItem]
    total: int
    page: int
    page_size: int
