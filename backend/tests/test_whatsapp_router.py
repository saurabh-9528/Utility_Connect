"""Unit tests for WhatsApp webhook router, HMAC verification, and config guards."""

import hashlib
import hmac
import json
import secrets
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.main import create_app
from app.modules.whatsapp.schemas import WebhookProcessResponse


def _make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "APP_ENV": "test",
        "DATABASE_URL": "postgresql+asyncpg://postgres:pass@127.0.0.1:5433/utility_connect_test",
        "JWT_SECRET": secrets.token_urlsafe(32),
        "WHATSAPP_TRANSPORT": "mock",
        "ALLOW_LIVE_WHATSAPP": False,
        "WHATSAPP_VERIFY_TOKEN": "test-verify-token",
        "WHATSAPP_APP_SECRET": "test-app-secret",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _sign_body(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_settings_rejects_cloud_transport_without_allow_live_flag() -> None:
    with pytest.raises(ValidationError, match="ALLOW_LIVE_WHATSAPP"):
        _make_settings(WHATSAPP_TRANSPORT="cloud", ALLOW_LIVE_WHATSAPP=False)


async def test_webhook_get_challenge_verification() -> None:
    settings = _make_settings()
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        ok = await client.get(
            "/api/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "test-verify-token",
                "hub.challenge": "123456789",
            },
        )
        assert ok.status_code == 200
        assert ok.text == "123456789"

        bad_token = await client.get(
            "/api/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong-token",
                "hub.challenge": "123456789",
            },
        )
        assert bad_token.status_code == 403
        assert bad_token.json()["error_code"] == "WHATSAPP_WEBHOOK_VERIFY_FAILED"


async def test_webhook_post_hmac_signature_and_dispatch() -> None:
    settings = _make_settings()
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: AsyncMock()
    app.dependency_overrides[get_rate_limiter] = lambda: InMemoryRateLimiter()

    payload = {"object": "whatsapp_business_account", "entry": []}
    raw_body = json.dumps(payload).encode("utf-8")
    valid_sig = _sign_body(raw_body, "test-app-secret")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        no_sig = await client.post("/api/v1/webhooks/whatsapp", content=raw_body)
        assert no_sig.status_code == 403
        assert no_sig.json()["error_code"] == "WHATSAPP_INVALID_SIGNATURE"

        bad_sig = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=raw_body,
            headers={"X-Hub-Signature-256": "sha256=" + "0" * 64},
        )
        assert bad_sig.status_code == 403

        bad_json_raw = b"{not-json"
        bad_json = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=bad_json_raw,
            headers={"X-Hub-Signature-256": _sign_body(bad_json_raw, "test-app-secret")},
        )
        assert bad_json.status_code == 400
        assert bad_json.json()["error_code"] == "WHATSAPP_INVALID_PAYLOAD"

        with patch(
            "app.modules.whatsapp.router.WhatsAppService.handle_webhook_payload",
            new=AsyncMock(return_value=WebhookProcessResponse(processed=1, duplicates_ignored=0)),
        ):
            ok = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw_body,
                headers={"X-Hub-Signature-256": valid_sig},
            )
        assert ok.status_code == 200
        assert ok.json() == {"status": "ok", "processed": 1, "duplicates_ignored": 0}
