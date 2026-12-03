"""WhatsApp transport abstraction and default MockWhatsAppTransport."""

from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.modules.whatsapp.models import (
    WhatsAppDirection,
    WhatsAppMessage,
    WhatsAppMessageStatus,
    WhatsAppMessageType,
)

_MAX_CONTENT_SUMMARY_LEN = 500


class WhatsAppTransport(Protocol):
    """Transport interface for outbound WhatsApp messages."""

    async def send_text(
        self,
        db: AsyncSession,
        *,
        phone_number: str,
        text: str,
    ) -> WhatsAppMessage:
        """Deliver (or mock-log) an outbound text message and flush to `db`."""
        ...


class MockWhatsAppTransport:
    """Default local transport that records outbound messages in PostgreSQL without network I/O."""

    async def send_text(
        self,
        db: AsyncSession,
        *,
        phone_number: str,
        text: str,
    ) -> WhatsAppMessage:
        """Persist an outbound MOCKED message row in the caller's AsyncSession."""
        entry = WhatsAppMessage(
            wamid=None,
            phone_number=phone_number,
            direction=WhatsAppDirection.OUTBOUND.value,
            message_type=WhatsAppMessageType.TEXT.value,
            content_summary=text[:_MAX_CONTENT_SUMMARY_LEN],
            status=WhatsAppMessageStatus.MOCKED.value,
        )
        db.add(entry)
        await db.flush()
        return entry


def get_whatsapp_transport(settings: Settings | None = None) -> WhatsAppTransport:
    """Return the configured WhatsAppTransport, defaulting strictly to MockWhatsAppTransport."""
    cfg = settings if settings is not None else get_settings()
    if cfg.whatsapp_transport == "mock":
        return MockWhatsAppTransport()
    raise RuntimeError(
        "Live Meta Cloud API transport is not enabled in Phase 4; use WHATSAPP_TRANSPORT=mock."
    )
