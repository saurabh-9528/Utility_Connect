"""Unit tests for pure-Python QR encoder and `wa.me` URL builder."""

import secrets

import pytest

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.qr.encoder import encode_qr_matrix, render_qr_png, render_qr_svg
from app.modules.qr.schemas import QRIntent
from app.modules.qr.service import DEFAULT_DEMO_WA_DIGITS, QRService


def _make_settings(phone_id: str = "CHANGE_ME_PHONE_NUMBER_ID") -> Settings:
    return Settings(
        APP_ENV="test",
        DATABASE_URL="postgresql+asyncpg://postgres:pass@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secrets.token_urlsafe(32),
        WHATSAPP_PHONE_NUMBER_ID=phone_id,
    )


def test_qr_encoder_renders_valid_svg_and_png() -> None:
    url = "https://wa.me/15550001234?text=SUBMIT_READING"
    matrix = encode_qr_matrix(url)
    assert len(matrix) == len(matrix[0])
    assert len(matrix) >= 21

    svg = render_qr_svg(url)
    assert svg.startswith("<svg ")
    assert "<rect " in svg

    png = render_qr_png(url)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"IHDR" in png and b"IDAT" in png and b"IEND" in png


def test_build_wa_me_url_presets_custom_encoding_and_unsafe_rejection() -> None:
    settings_default = _make_settings()
    prefill, url = QRService.build_wa_me_url(
        intent=QRIntent.CHECK_BILL,
        settings=settings_default,
    )
    assert prefill == "CHECK_BILL"
    assert url == f"https://wa.me/{DEFAULT_DEMO_WA_DIGITS}?text=CHECK_BILL"

    settings_num = _make_settings("+919876543210")
    _, custom_url = QRService.build_wa_me_url(
        intent=QRIntent.CUSTOM,
        custom_text="CHECK BILL 100",
        settings=settings_num,
    )
    assert custom_url == "https://wa.me/919876543210?text=CHECK%20BILL%20100"

    for bad_text in (
        "",
        "   ",
        "hello\nworld",
        "javascript:alert(1)",
        "https://evil.example/phish",
        "data:text/html,<script>",
    ):
        with pytest.raises(AppError):
            QRService.build_wa_me_url(
                intent=QRIntent.CUSTOM,
                custom_text=bad_text,
                settings=settings_num,
            )
