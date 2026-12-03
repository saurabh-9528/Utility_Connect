"""OWASP security, RBAC, conflict-guard, and edge-case regression tests."""

import hashlib
import hmac
import json
import uuid
from datetime import date

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.modules.auth.models import User, UserRole
from app.modules.consumers.models import Consumer
from app.modules.consumers.seed import seed_synthetic_data
from app.modules.grievances.models import GrievanceCategory
from app.modules.grievances.schemas import GrievanceCreate
from app.modules.grievances.service import GrievanceService
from app.modules.notifications.models import NotificationStatus
from app.modules.notifications.service import NotificationEventType, NotificationService
from app.modules.readings.models import MeterReading, ReadingValidationStatus
from app.modules.readings.service import ReadingService
from app.modules.whatsapp.models import WhatsAppMessageType
from app.modules.whatsapp.service import WhatsAppService


async def _seed_admin_and_staff(session: AsyncSession) -> tuple[User, User]:
    admin = User(
        id=uuid.uuid4(),
        email="sec.admin@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Security Admin",
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    staff = User(
        id=uuid.uuid4(),
        email="sec.staff@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Security Staff",
        role=UserRole.STAFF.value,
        is_active=True,
    )
    session.add_all([admin, staff])
    await session.commit()
    await session.refresh(admin)
    await session.refresh(staff)
    return admin, staff


def test_whatsapp_signature_and_payload_extraction_edge_cases() -> None:
    secret = "whsec-test"
    body = b'{"test":1}'
    good_sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert WhatsAppService.verify_webhook_signature(body, good_sig, secret) is True
    assert WhatsAppService.verify_webhook_signature(body, good_sig, "") is False
    assert WhatsAppService.verify_webhook_signature(body, "md5=1234", secret) is False
    assert WhatsAppService.verify_webhook_signature(body, "sha256=short", secret) is False
    assert WhatsAppService.verify_webhook_signature(b'{"test":2}', good_sig, secret) is False

    msgs = WhatsAppService.extract_inbound_messages(
        {
            "entry": [
                "bad-entry",
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "w1",
                                        "from": "919000010001",
                                        "type": "image",
                                        "image": {"caption": "1680"},
                                    },
                                    {
                                        "id": "w2",
                                        "from": "919000010001",
                                        "type": "interactive",
                                        "interactive": {
                                            "button_reply": {"id": "CHECK_BILL", "title": "Bill"}
                                        },
                                    },
                                ]
                            }
                        }
                    ]
                },
            ]
        }
    )
    assert len(msgs) == 2
    assert msgs[0].message_type == WhatsAppMessageType.IMAGE
    assert msgs[0].text_body == "1680"
    assert msgs[1].message_type == WhatsAppMessageType.INTERACTIVE
    assert msgs[1].text_body == "CHECK_BILL"


async def test_integration_owasp_rbac_csrf_and_media_traversal(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Verify RBAC boundaries, CSRF origin check, JWT tampering, and media path safety."""
    admin, staff = await _seed_admin_and_staff(pg_session)
    staff_headers = {
        "Authorization": f"Bearer {create_access_token(staff.id, staff.role, settings=pg_test_env)}"
    }
    admin_headers = {
        "Authorization": f"Bearer {create_access_token(admin.id, admin.role, settings=pg_test_env)}"
    }

    wa_settings = pg_test_env.model_copy(
        update={
            "whatsapp_app_secret": SecretStr("reg-secret"),
            "whatsapp_verify_token": SecretStr("reg-verify"),
        }
    )
    pg_app.dependency_overrides[get_settings] = lambda: wa_settings

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        # 1. Tampered JWT rejected
        assert (
            await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer eyJhbGciOiJub25lIn0.eyJzdWIiOiIxIn0."},
            )
        ).status_code == 401

        # 2. Missing Origin/Referer on /auth/refresh rejected (CSRF)
        assert (await client.post("/api/v1/auth/refresh")).status_code == 403

        # 3. STAFF denied ADMIN-only endpoints
        for admin_path in (
            "/api/v1/consumers",
            "/api/v1/qr/preview",
            "/api/v1/analytics/kpis",
            "/api/v1/analytics/exports/readings.csv",
            "/api/v1/analytics/exports/grievances.csv",
            "/api/v1/logs/whatsapp",
            "/api/v1/logs/audit",
        ):
            assert (await client.get(admin_path, headers=staff_headers)).status_code == 403

        # 4. Media path traversal / non-UUID rejected without leaking paths
        for bad_media in ("..%2F.env", "not-a-uuid.jpg"):
            r_med = await client.get(f"/api/v1/media/{bad_media}", headers=admin_headers)
            assert r_med.status_code == 404

        # 5. Non-dict JSON webhook payload rejected with 400
        raw_list = json.dumps([1, 2, 3]).encode("utf-8")
        sig = "sha256=" + hmac.new(b"reg-secret", raw_list, hashlib.sha256).hexdigest()
        r_wa = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=raw_list,
            headers={"X-Hub-Signature-256": sig},
        )
        assert r_wa.status_code == 400
        assert r_wa.json()["error_code"] == "WHATSAPP_INVALID_PAYLOAD"


async def test_integration_state_machine_guards_auto_assign_and_pending_notifications(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Verify least-loaded auto_assign, same-status 409, CSV date filters, and recovery."""
    await seed_synthetic_data(pg_session)
    admin, staff = await _seed_admin_and_staff(pg_session)
    consumer = (
        await pg_session.execute(select(Consumer).where(Consumer.consumer_number == "UC-100001"))
    ).scalar_one()

    # Auto-assign grievance to least-loaded STAFF
    grv = await GrievanceService.create_grievance(
        pg_session,
        GrievanceCreate(
            consumer_id=consumer.id,
            category=GrievanceCategory.OTHER,
            description="Auto-assign test grievance description.",
            auto_assign=True,
        ),
        actor_id=admin.id,
        actor_role=admin.role,
    )
    assert grv.assigned_to == staff.id

    # Same-status transition raises 409 GRIEVANCE_INVALID_TRANSITION
    admin_headers = {
        "Authorization": f"Bearer {create_access_token(admin.id, admin.role, settings=pg_test_env)}"
    }
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        r_same = await client.patch(
            f"/api/v1/grievances/{grv.id}/status",
            json={"status": "OPEN", "note": "No-op transition"},
            headers=admin_headers,
        )
        assert r_same.status_code == 409
        assert r_same.json()["error_code"] == "GRIEVANCE_INVALID_TRANSITION"

        # CSV export with date_from / date_to filters
        today_str = date.today().isoformat()
        r_csv = await client.get(
            "/api/v1/analytics/exports/grievances.csv",
            params={"status": "OPEN", "date_from": today_str, "date_to": today_str},
            headers=admin_headers,
        )
        assert r_csv.status_code == 200

    # Pending reading with None numeric value cannot be approved as-is
    pending_none = MeterReading(
        id=uuid.uuid4(),
        consumer_id=consumer.id,
        image_path=f"{uuid.uuid4()}.jpg",
        ocr_extracted_value=None,
        ocr_confidence=None,
        consumer_confirmed_value=None,
        validation_status=ReadingValidationStatus.PENDING_REVIEW.value,
    )
    pg_session.add(pending_none)
    await pg_session.commit()

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        r_val = await client.post(
            f"/api/v1/readings/{pending_none.id}/approve",
            headers=admin_headers,
        )
        assert r_val.status_code == 409
        assert r_val.json()["error_code"] == "READING_VALUE_REQUIRED"

    # Pending notification recovery
    await NotificationService.enqueue_notification(
        pg_session,
        consumer_id=consumer.id,
        event_type=NotificationEventType.READING_APPROVED,
        payload={"final_verified_value": "1650"},
    )
    await pg_session.commit()
    dispatched = await NotificationService.dispatch_pending_notifications(
        pg_session, settings=pg_test_env
    )
    assert len(dispatched) == 1
    assert dispatched[0].status == NotificationStatus.MOCKED.value

    # Bounds checks on list services
    with pytest.raises(ValueError, match="page"):
        await ReadingService.list_readings(pg_session, page=0)
