"""Pydantic schemas for `wa.me` deep-link and QR code generation."""

from enum import StrEnum

from pydantic import BaseModel


class QRIntent(StrEnum):
    """Supported WhatsApp entry intents per PRD FR-QR-02."""

    MENU = "MENU"
    SUBMIT_READING = "SUBMIT_READING"
    CHECK_BILL = "CHECK_BILL"
    FILE_GRIEVANCE = "FILE_GRIEVANCE"
    TRACK_TICKET = "TRACK_TICKET"
    CUSTOM = "CUSTOM"


class QRFormat(StrEnum):
    """Supported QR download formats."""

    SVG = "svg"
    PNG = "png"


class QRLinkPreviewResponse(BaseModel):
    """Response returned by `GET /api/v1/qr/preview`."""

    intent: QRIntent
    prefill_text: str
    wa_me_url: str
    svg_markup: str
