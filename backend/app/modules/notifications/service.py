"""Outbound notification queueing, template rendering, and WhatsApp dispatch service."""

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.modules.consumers.models import Consumer
from app.modules.notifications.models import Notification, NotificationStatus
from app.modules.whatsapp.transport import WhatsAppTransport, get_whatsapp_transport


class NotificationEventType(StrEnum):
    """Supported outbound notification event types."""

    READING_APPROVED = "READING_APPROVED"
    READING_CORRECTED = "READING_CORRECTED"
    READING_REJECTED = "READING_REJECTED"
    GRIEVANCE_CREATED = "GRIEVANCE_CREATED"
    GRIEVANCE_STATUS_CHANGED = "GRIEVANCE_STATUS_CHANGED"


def render_notification_message(event_type: str, payload: dict[str, Any]) -> str:
    """Render a consumer-facing WhatsApp notification message from event metadata."""
    if event_type == NotificationEventType.READING_APPROVED.value:
        val = payload.get("final_verified_value", "")
        return f"Your meter reading ({val}) has been approved."
    if event_type == NotificationEventType.READING_CORRECTED.value:
        val = payload.get("final_verified_value", "")
        return f"Your meter reading has been verified and updated to {val}."
    if event_type == NotificationEventType.READING_REJECTED.value:
        reason = payload.get("reason", "Please re-submit a clearer meter photo.")
        return f"Your meter reading was rejected: {reason}"
    if event_type == NotificationEventType.GRIEVANCE_CREATED.value:
        ticket_id = payload.get("ticket_id", "")
        return f"Grievance registered. Your Ticket ID is {ticket_id}."
    if event_type == NotificationEventType.GRIEVANCE_STATUS_CHANGED.value:
        ticket_id = payload.get("ticket_id", "")
        new_status = payload.get("status", "")
        return f"Grievance {ticket_id} status updated to {new_status}."
    return f"Utility Connect update: {event_type}"


class NotificationService:
    """Service for queueing and dispatching consumer WhatsApp notifications."""

    @staticmethod
    async def enqueue_notification(
        db: AsyncSession,
        *,
        consumer_id: uuid.UUID,
        event_type: NotificationEventType | str,
        payload: dict[str, Any],
    ) -> Notification:
        """Create a PENDING Notification row in the caller's AsyncSession."""
        evt = event_type.value if isinstance(event_type, NotificationEventType) else str(event_type)
        entry = Notification(
            consumer_id=consumer_id,
            event_type=evt,
            payload=dict(payload),
            status=NotificationStatus.PENDING.value,
            attempts=0,
        )
        db.add(entry)
        await db.flush()
        return entry

    @staticmethod
    async def dispatch_notification(
        db: AsyncSession,
        notification: Notification,
        *,
        transport: WhatsAppTransport | None = None,
        settings: Settings | None = None,
    ) -> Notification:
        """Deliver a Notification via the configured WhatsAppTransport and update status."""
        cfg = settings if settings is not None else get_settings()
        active_transport = transport if transport is not None else get_whatsapp_transport(cfg)

        phone_number = (
            await db.execute(
                select(Consumer.phone_number).where(Consumer.id == notification.consumer_id)
            )
        ).scalar_one_or_none()
        if not phone_number:
            notification.attempts += 1
            notification.status = NotificationStatus.FAILED.value
            notification.last_error = "Consumer phone number not found."
            await db.flush()
            return notification

        message_text = render_notification_message(notification.event_type, notification.payload)
        notification.attempts += 1
        try:
            await active_transport.send_text(
                db,
                phone_number=phone_number,
                text=message_text,
            )
            notification.status = (
                NotificationStatus.MOCKED.value
                if cfg.whatsapp_transport == "mock"
                else NotificationStatus.SENT.value
            )
            notification.sent_at = datetime.now(UTC)
            notification.last_error = None
        except Exception as exc:
            notification.status = NotificationStatus.FAILED.value
            notification.last_error = f"Dispatch failed ({type(exc).__name__})."

        await db.flush()
        return notification

    @staticmethod
    async def enqueue_and_dispatch(
        db: AsyncSession,
        *,
        consumer_id: uuid.UUID,
        event_type: NotificationEventType | str,
        payload: dict[str, Any],
        transport: WhatsAppTransport | None = None,
        settings: Settings | None = None,
    ) -> Notification:
        """Enqueue and immediately dispatch a notification within the caller's transaction."""
        entry = await NotificationService.enqueue_notification(
            db,
            consumer_id=consumer_id,
            event_type=event_type,
            payload=payload,
        )
        return await NotificationService.dispatch_notification(
            db,
            entry,
            transport=transport,
            settings=settings,
        )

    @staticmethod
    async def dispatch_pending_notifications(
        db: AsyncSession,
        *,
        transport: WhatsAppTransport | None = None,
        settings: Settings | None = None,
        limit: int = 50,
    ) -> list[Notification]:
        """Dispatch PENDING notifications (for startup recovery or batch flush)."""
        pending = (
            (
                await db.execute(
                    select(Notification)
                    .where(Notification.status == NotificationStatus.PENDING.value)
                    .order_by(Notification.created_at.asc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        results: list[Notification] = []
        for item in pending:
            results.append(
                await NotificationService.dispatch_notification(
                    db, item, transport=transport, settings=settings
                )
            )
        await db.commit()
        return results
