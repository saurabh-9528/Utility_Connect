"""PostgreSQL 16 integration tests for notifications and WhatsApp reading/grievance flows."""

import re
import uuid
from decimal import Decimal

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_session_factory
from app.modules.auth.models import User, UserRole
from app.modules.consumers.models import Consumer
from app.modules.consumers.seed import SYNTHETIC_CONSUMERS, seed_synthetic_data
from app.modules.grievances.models import Grievance, GrievanceStatus
from app.modules.grievances.schemas import GrievanceStatusUpdateRequest
from app.modules.grievances.service import GrievanceService
from app.modules.notifications.models import Notification, NotificationStatus
from app.modules.readings.models import MeterReading, ReadingValidationStatus
from app.modules.readings.service import ReadingService
from app.modules.whatsapp.models import WhatsAppDirection, WhatsAppMessage, WhatsAppMessageStatus
from tests.test_whatsapp_integration import (
    _configure_whatsapp_secrets,
    _signed_headers,
    _webhook_payload,
)

_TICKET_EXTRACT_RE = re.compile(r"(UC-GRV-\d{8}-[0-9A-HJ-NP-Z]{4})")


async def test_integration_whatsapp_reading_grievance_tracking_and_notifications(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Consumer submits reading, files grievance, tracks ticket, and receives notifications."""
    await seed_synthetic_data(pg_session)
    admin = User(
        id=uuid.uuid4(),
        email="notif.admin@example.com",
        password_hash="not-used-for-jwt",
        full_name="Notif Admin",
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    pg_session.add(admin)
    await pg_session.commit()
    await pg_session.refresh(admin)

    secret = _configure_whatsapp_secrets(pg_app, pg_test_env)
    spec = SYNTHETIC_CONSUMERS[0]

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        steps = [
            ("wamid-p8-1", spec.consumer_number),
            ("wamid-p8-2", "SUBMIT_READING"),
            ("wamid-p8-3", "1680"),
            ("wamid-p8-4", "CONFIRM"),
            ("wamid-p8-5", "FILE_GRIEVANCE"),
            ("wamid-p8-6", "1"),
            ("wamid-p8-7", "November bill amount is higher than expected."),
        ]
        for wamid, text in steps:
            raw = _webhook_payload(wamid, spec.phone_number, text)
            resp = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw,
                headers=_signed_headers(raw, secret),
            )
            assert resp.status_code == 200
            assert resp.json()["processed"] == 1

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        consumer = (
            await verify_db.execute(
                select(Consumer).where(Consumer.consumer_number == spec.consumer_number)
            )
        ).scalar_one()

        reading = (
            await verify_db.execute(
                select(MeterReading).where(MeterReading.consumer_id == consumer.id)
            )
        ).scalar_one()
        assert reading.consumer_confirmed_value == Decimal("1680.00")
        assert reading.validation_status == ReadingValidationStatus.PENDING_REVIEW.value

        grievance = (
            await verify_db.execute(select(Grievance).where(Grievance.consumer_id == consumer.id))
        ).scalar_one()
        ticket_id = grievance.ticket_id

        # Track the newly created ticket via WhatsApp
        async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as c2:
            for wamid, text in (("wamid-p8-8", "TRACK_TICKET"), ("wamid-p8-9", ticket_id)):
                raw = _webhook_payload(wamid, spec.phone_number, text)
                r_trk = await c2.post(
                    "/api/v1/webhooks/whatsapp",
                    content=raw,
                    headers=_signed_headers(raw, secret),
                )
                assert r_trk.status_code == 200

        # Staff/Admin approves reading and resolves grievance -> triggers MOCKED notifications
        await ReadingService.approve_reading(
            verify_db,
            reading.id,
            actor_id=admin.id,
            actor_role=admin.role,
        )
        await GrievanceService.update_status(
            verify_db,
            grievance.id,
            GrievanceStatusUpdateRequest(
                status=GrievanceStatus.RESOLVED,
                note="Adjusted billing calculation.",
            ),
            current_user=admin,
        )

    async with session_factory() as check_db:
        notifs = (
            (
                await check_db.execute(
                    select(Notification)
                    .where(Notification.consumer_id == consumer.id)
                    .order_by(Notification.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        assert [n.event_type for n in notifs] == [
            "GRIEVANCE_CREATED",
            "READING_APPROVED",
            "GRIEVANCE_STATUS_CHANGED",
        ]
        assert all(n.status == NotificationStatus.MOCKED.value for n in notifs)

        outbound = (
            (
                await check_db.execute(
                    select(WhatsAppMessage)
                    .where(
                        WhatsAppMessage.phone_number == spec.phone_number,
                        WhatsAppMessage.direction == WhatsAppDirection.OUTBOUND.value,
                    )
                    .order_by(WhatsAppMessage.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        assert all(m.status == WhatsAppMessageStatus.MOCKED.value for m in outbound)
        summaries = "\n".join(m.content_summary for m in outbound)
        assert ticket_id in summaries
        assert "approved" in summaries.lower()
        assert "RESOLVED" in summaries
