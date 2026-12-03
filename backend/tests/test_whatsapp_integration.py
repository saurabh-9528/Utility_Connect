"""Real PostgreSQL 16 integration tests for WhatsApp webhook, idempotency, and state machine."""

import hashlib
import hmac
import json

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.modules.consumers.seed import SYNTHETIC_CONSUMERS, seed_synthetic_data
from app.modules.whatsapp.models import (
    WhatsAppDirection,
    WhatsAppMessage,
    WhatsAppMessageStatus,
    WhatsAppSession,
    WhatsAppSessionState,
)


def _configure_whatsapp_secrets(pg_app: FastAPI, pg_test_env: Settings) -> str:
    app_secret = "integration-wa-app-secret"
    test_settings = pg_test_env.model_copy(
        update={
            "whatsapp_transport": "mock",
            "allow_live_whatsapp": False,
            "whatsapp_verify_token": SecretStr("integration-verify-token"),
            "whatsapp_app_secret": SecretStr(app_secret),
        }
    )
    pg_app.dependency_overrides[get_settings] = lambda: test_settings
    return app_secret


def _webhook_payload(wamid: str, phone: str, text_body: str) -> bytes:
    body = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messages": [
                                {
                                    "id": wamid,
                                    "from": phone.lstrip("+"),
                                    "type": "text",
                                    "text": {"body": text_body},
                                }
                            ]
                        },
                    }
                ],
            }
        ],
    }
    return json.dumps(body).encode("utf-8")


def _signed_headers(raw_body: bytes, secret: str) -> dict[str, str]:
    sig = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Hub-Signature-256": f"sha256={sig}",
    }


async def test_integration_whatsapp_phone_match_bill_lookup_and_idempotency(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Exact phone match verifies consumer, serves sample bill, and deduplicates wamid."""
    await seed_synthetic_data(pg_session)
    secret = _configure_whatsapp_secrets(pg_app, pg_test_env)
    spec = SYNTHETIC_CONSUMERS[0]

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        # 1. Consumer sends their consumer number from matching phone
        raw_1 = _webhook_payload("wamid-int-1", spec.phone_number, spec.consumer_number)
        r1 = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=raw_1,
            headers=_signed_headers(raw_1, secret),
        )
        assert r1.status_code == 200
        assert r1.json() == {"status": "ok", "processed": 1, "duplicates_ignored": 0}

        # 2. Duplicate delivery of wamid-int-1 is ignored idempotently
        r_dup = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=raw_1,
            headers=_signed_headers(raw_1, secret),
        )
        assert r_dup.status_code == 200
        assert r_dup.json() == {"status": "ok", "processed": 0, "duplicates_ignored": 1}

        # 3. Verified consumer requests CHECK_BILL
        raw_2 = _webhook_payload("wamid-int-2", spec.phone_number, "CHECK_BILL")
        r2 = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=raw_2,
            headers=_signed_headers(raw_2, secret),
        )
        assert r2.status_code == 200
        assert r2.json() == {"status": "ok", "processed": 1, "duplicates_ignored": 0}

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        session = (
            await verify_db.execute(
                select(WhatsAppSession).where(WhatsAppSession.phone_number == spec.phone_number)
            )
        ).scalar_one()
        assert session.is_verified is True
        assert session.current_state == WhatsAppSessionState.VERIFIED.value

        outbound = (
            (
                await verify_db.execute(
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
        assert len(outbound) == 2
        assert all(m.status == WhatsAppMessageStatus.MOCKED.value for m in outbound)
        assert "BILL-100001-202611" in outbound[1].content_summary
        assert "[Sample/Demo Data]" in outbound[1].content_summary

        inbound_count = (
            await verify_db.execute(
                select(func.count(WhatsAppMessage.id)).where(WhatsAppMessage.wamid == "wamid-int-1")
            )
        ).scalar_one()
        assert inbound_count == 1


async def test_integration_whatsapp_pin_verification_lockout_and_logout(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Alternate phone verifies with demo_pin, supports LOGOUT, and locks after 5 bad PINs."""
    await seed_synthetic_data(pg_session)
    secret = _configure_whatsapp_secrets(pg_app, pg_test_env)
    spec = SYNTHETIC_CONSUMERS[0]
    alt_phone = "+919999900001"
    lock_phone = "+919999900002"

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        # Alternate phone flow: CHECK_BILL -> consumer_number -> wrong PIN -> right PIN -> LOGOUT
        for idx, text in enumerate(
            ["CHECK_BILL", spec.consumer_number, "000000", spec.demo_pin, "LOGOUT"], start=1
        ):
            raw = _webhook_payload(f"wamid-pin-{idx}", alt_phone, text)
            resp = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw,
                headers=_signed_headers(raw, secret),
            )
            assert resp.status_code == 200

        # Lockout after 5 wrong PIN attempts on lock_phone
        raw_num = _webhook_payload("wamid-lock-0", lock_phone, spec.consumer_number)
        assert (
            await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw_num,
                headers=_signed_headers(raw_num, secret),
            )
        ).status_code == 200
        for attempt in range(1, 6):
            raw_bad = _webhook_payload(f"wamid-lock-{attempt}", lock_phone, "999999")
            assert (
                await client.post(
                    "/api/v1/webhooks/whatsapp",
                    content=raw_bad,
                    headers=_signed_headers(raw_bad, secret),
                )
            ).status_code == 200

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        alt_session = (
            await verify_db.execute(
                select(WhatsAppSession).where(WhatsAppSession.phone_number == alt_phone)
            )
        ).scalar_one()
        assert alt_session.is_verified is False
        assert alt_session.current_state == WhatsAppSessionState.IDLE.value

        alt_outbound = (
            (
                await verify_db.execute(
                    select(WhatsAppMessage)
                    .where(
                        WhatsAppMessage.phone_number == alt_phone,
                        WhatsAppMessage.direction == WhatsAppDirection.OUTBOUND.value,
                    )
                    .order_by(WhatsAppMessage.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        assert "BILL-100001-202611" in alt_outbound[3].content_summary
        assert "logged out" in alt_outbound[4].content_summary.lower()

        locked_session = (
            await verify_db.execute(
                select(WhatsAppSession).where(WhatsAppSession.phone_number == lock_phone)
            )
        ).scalar_one()
        assert locked_session.locked_until is not None


async def test_integration_whatsapp_webhook_rate_limit(
    pg_app: FastAPI,
    pg_test_env: Settings,
) -> None:
    """31st inbound message from same phone within 60s returns 429."""
    secret = _configure_whatsapp_secrets(pg_app, pg_test_env)
    flood_phone = "+919999900099"

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        for i in range(30):
            raw = _webhook_payload(f"wamid-flood-{i}", flood_phone, "MENU")
            resp = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw,
                headers=_signed_headers(raw, secret),
            )
            assert resp.status_code == 200

        raw_31 = _webhook_payload("wamid-flood-31", flood_phone, "MENU")
        r_blocked = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=raw_31,
            headers=_signed_headers(raw_31, secret),
        )
        assert r_blocked.status_code == 429
        assert r_blocked.json()["error_code"] == "WHATSAPP_WEBHOOK_RATE_LIMITED"
