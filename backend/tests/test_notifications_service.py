"""Unit tests for NotificationService templates and dispatch behavior."""

import secrets
import uuid
from unittest.mock import AsyncMock, MagicMock

from app.core.config import Settings
from app.modules.notifications.models import NotificationStatus
from app.modules.notifications.service import (
    NotificationEventType,
    NotificationService,
    render_notification_message,
)
from app.modules.whatsapp.transport import MockWhatsAppTransport


def _make_mock_settings() -> Settings:
    return Settings(
        APP_ENV="test",
        DATABASE_URL="postgresql+asyncpg://postgres:pass@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secrets.token_urlsafe(32),
        WHATSAPP_TRANSPORT="mock",
        ALLOW_LIVE_WHATSAPP=False,
    )


def test_render_notification_messages() -> None:
    assert "approved" in render_notification_message(
        NotificationEventType.READING_APPROVED.value,
        {"final_verified_value": "1680.00"},
    )
    assert "1690.00" in render_notification_message(
        NotificationEventType.READING_CORRECTED.value,
        {"final_verified_value": "1690.00"},
    )
    assert "Blurry" in render_notification_message(
        NotificationEventType.READING_REJECTED.value,
        {"reason": "Blurry"},
    )
    assert "UC-GRV-20261203-1234" in render_notification_message(
        NotificationEventType.GRIEVANCE_CREATED.value,
        {"ticket_id": "UC-GRV-20261203-1234"},
    )
    assert "RESOLVED" in render_notification_message(
        NotificationEventType.GRIEVANCE_STATUS_CHANGED.value,
        {"ticket_id": "UC-GRV-20261203-1234", "status": "RESOLVED"},
    )


async def test_enqueue_and_dispatch_mocked_and_failure_paths() -> None:
    res_phone = MagicMock()
    res_phone.scalar_one_or_none.return_value = "+919000010001"
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(return_value=res_phone)

    settings = _make_mock_settings()
    notif = await NotificationService.enqueue_and_dispatch(
        db,
        consumer_id=uuid.uuid4(),
        event_type=NotificationEventType.GRIEVANCE_CREATED,
        payload={"ticket_id": "UC-GRV-20261203-ABCD"},
        transport=MockWhatsAppTransport(),
        settings=settings,
    )
    assert notif.status == NotificationStatus.MOCKED.value
    assert notif.attempts == 1
    assert notif.sent_at is not None

    # Transport error marks FAILED without leaking raw exception details
    failing_transport = MagicMock()
    failing_transport.send_text = AsyncMock(side_effect=RuntimeError("network timeout"))
    failed = await NotificationService.enqueue_and_dispatch(
        db,
        consumer_id=uuid.uuid4(),
        event_type=NotificationEventType.READING_REJECTED,
        payload={"reason": "Invalid"},
        transport=failing_transport,
        settings=settings,
    )
    assert failed.status == NotificationStatus.FAILED.value
    assert failed.attempts == 1
    assert failed.last_error == "Dispatch failed (RuntimeError)."
