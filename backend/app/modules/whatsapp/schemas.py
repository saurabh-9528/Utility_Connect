"""Pydantic schemas for WhatsApp Cloud API webhooks and message normalization."""

from dataclasses import dataclass

from pydantic import BaseModel

from app.modules.whatsapp.models import WhatsAppMessageType


@dataclass(frozen=True, slots=True)
class InboundWhatsAppMessage:
    """Normalized inbound WhatsApp message extracted from a Meta webhook payload."""

    wamid: str
    phone_number: str
    message_type: WhatsAppMessageType
    text_body: str


class WebhookProcessResponse(BaseModel):
    """Response returned by `POST /api/v1/webhooks/whatsapp`."""

    status: str = "ok"
    processed: int
    duplicates_ignored: int
