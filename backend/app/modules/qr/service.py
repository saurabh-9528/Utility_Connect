"""QR code and `wa.me` deep-link generation service."""

import re
import uuid
from urllib.parse import quote

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.modules.audit.schemas import AuditActorRole
from app.modules.audit.service import AuditService
from app.modules.qr.encoder import render_qr_png, render_qr_svg
from app.modules.qr.schemas import QRFormat, QRIntent, QRLinkPreviewResponse

DEFAULT_DEMO_WA_DIGITS = "15550001234"
_MAX_PREFILL_LEN = 100
_UNSAFE_TEXT_RE = re.compile(r"(?:https?://|javascript:|data:|vbscript:)", re.IGNORECASE)


def _resolve_whatsapp_digits(settings: Settings) -> str:
    digits = re.sub(r"\D", "", settings.whatsapp_phone_number_id or "")
    if 7 <= len(digits) <= 15:
        return digits
    return DEFAULT_DEMO_WA_DIGITS


def validate_prefill_text(intent: QRIntent, custom_text: str | None) -> str:
    """Resolve and sanitize the WhatsApp prefill command/text."""
    if intent != QRIntent.CUSTOM:
        return intent.value

    if custom_text is None:
        raise AppError(
            "custom_text is required when intent is CUSTOM.",
            error_code="QR_INVALID_PREFILL",
        )
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in custom_text):
        raise AppError(
            "Prefill text must not contain control characters.",
            error_code="QR_INVALID_PREFILL",
        )
    stripped = custom_text.strip()
    if not stripped or len(stripped) > _MAX_PREFILL_LEN:
        raise AppError(
            f"Prefill text must be between 1 and {_MAX_PREFILL_LEN} characters.",
            error_code="QR_INVALID_PREFILL",
        )
    if _UNSAFE_TEXT_RE.search(stripped):
        raise AppError(
            "Prefill text must not contain embedded URLs or script schemes.",
            error_code="QR_UNSAFE_PREFILL",
        )
    return stripped


class QRService:
    """Service for building validated `wa.me` URLs and rendering SVG/PNG QR codes."""

    @staticmethod
    def build_wa_me_url(
        *,
        intent: QRIntent,
        custom_text: str | None = None,
        settings: Settings | None = None,
    ) -> tuple[str, str]:
        """Return `(prefill_text, wa_me_url)` using safe URL encoding."""
        cfg = settings if settings is not None else get_settings()
        prefill = validate_prefill_text(intent, custom_text)
        digits = _resolve_whatsapp_digits(cfg)
        encoded = quote(prefill, safe="")
        return prefill, f"https://wa.me/{digits}?text={encoded}"

    @staticmethod
    async def generate_preview(
        db: AsyncSession,
        *,
        intent: QRIntent,
        custom_text: str | None,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        ip_address: str | None = None,
        request_id: str | None = None,
        settings: Settings | None = None,
    ) -> QRLinkPreviewResponse:
        """Build `wa.me` URL, render SVG preview, and record `QR_GENERATED` audit log."""
        prefill, url = QRService.build_wa_me_url(
            intent=intent,
            custom_text=custom_text,
            settings=settings,
        )
        svg = render_qr_svg(url)
        await AuditService.record_event(
            db,
            action="QR_GENERATED",
            entity_type="qr_code",
            actor_id=actor_id,
            actor_role=actor_role,
            entity_id=intent.value,
            ip_address=ip_address,
            request_id=request_id,
        )
        await db.commit()
        return QRLinkPreviewResponse(
            intent=intent,
            prefill_text=prefill,
            wa_me_url=url,
            svg_markup=svg,
        )

    @staticmethod
    async def generate_download(
        db: AsyncSession,
        *,
        intent: QRIntent,
        fmt: QRFormat,
        custom_text: str | None,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        ip_address: str | None = None,
        request_id: str | None = None,
        settings: Settings | None = None,
    ) -> tuple[bytes, str, str]:
        """Render downloadable SVG or PNG QR code and record `QR_GENERATED` audit log."""
        _, url = QRService.build_wa_me_url(
            intent=intent,
            custom_text=custom_text,
            settings=settings,
        )
        if fmt == QRFormat.PNG:
            content = render_qr_png(url)
            media_type = "image/png"
            ext = "png"
        else:
            content = render_qr_svg(url).encode("utf-8")
            media_type = "image/svg+xml"
            ext = "svg"

        await AuditService.record_event(
            db,
            action="QR_GENERATED",
            entity_type="qr_code",
            actor_id=actor_id,
            actor_role=actor_role,
            entity_id=f"{intent.value}:{ext}",
            ip_address=ip_address,
            request_id=request_id,
        )
        await db.commit()
        filename = f"utility-connect-{intent.value.lower()}.{ext}"
        return content, media_type, filename
