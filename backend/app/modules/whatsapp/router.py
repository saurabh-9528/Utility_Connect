"""FastAPI router for Meta WhatsApp Cloud API webhooks (`/api/v1/webhooks/whatsapp`)."""

import hmac
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import AppError, AuthorizationError
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.modules.whatsapp.schemas import WebhookProcessResponse
from app.modules.whatsapp.service import WhatsAppService
from app.modules.whatsapp.transport import get_whatsapp_transport

router = APIRouter(prefix="/webhooks", tags=["WhatsApp"])


@router.get("/whatsapp", response_class=PlainTextResponse)
async def verify_whatsapp_webhook(
    settings: Annotated[Settings, Depends(get_settings)],
    hub_mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    hub_verify_token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    hub_challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> PlainTextResponse:
    """Verify Meta webhook subscription challenge using constant-time token comparison."""
    expected_token = settings.whatsapp_verify_token.get_secret_value()
    if (
        hub_mode != "subscribe"
        or not expected_token
        or not hub_verify_token
        or hub_challenge is None
        or not hmac.compare_digest(hub_verify_token, expected_token)
    ):
        raise AuthorizationError(
            "Webhook verification failed.",
            error_code="WHATSAPP_WEBHOOK_VERIFY_FAILED",
        )
    return PlainTextResponse(content=hub_challenge, status_code=200)


@router.post("/whatsapp", response_model=WebhookProcessResponse)
async def receive_whatsapp_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> WebhookProcessResponse:
    """Validate HMAC-SHA256 signature and process inbound WhatsApp webhook events."""
    raw_body = await request.body()
    signature = request.headers.get("x-hub-signature-256")
    app_secret = settings.whatsapp_app_secret.get_secret_value()

    if not WhatsAppService.verify_webhook_signature(raw_body, signature, app_secret):
        raise AuthorizationError(
            "Invalid webhook signature.",
            error_code="WHATSAPP_INVALID_SIGNATURE",
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AppError(
            "Malformed JSON webhook payload.",
            error_code="WHATSAPP_INVALID_PAYLOAD",
        ) from None

    if not isinstance(payload, dict):
        raise AppError(
            "Webhook payload must be a JSON object.",
            error_code="WHATSAPP_INVALID_PAYLOAD",
        )

    transport = get_whatsapp_transport(settings)
    return await WhatsAppService.handle_webhook_payload(
        db,
        payload,
        transport=transport,
        rate_limiter=rate_limiter,
        settings=settings,
    )
