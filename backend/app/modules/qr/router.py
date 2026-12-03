"""FastAPI router for Admin-only QR code generation (`/api/v1/qr/*`)."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.modules.audit.schemas import REQUEST_ID_RE
from app.modules.auth.dependencies import require_roles
from app.modules.auth.models import User, UserRole
from app.modules.qr.schemas import QRFormat, QRIntent, QRLinkPreviewResponse
from app.modules.qr.service import QRService

router = APIRouter(prefix="/qr", tags=["QR"])

_AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
_DbSession = Annotated[AsyncSession, Depends(get_db)]
_REQUEST_ID_PATTERN = re.compile(REQUEST_ID_RE)


def _extract_client_ip(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


def _extract_request_id(request: Request) -> str | None:
    raw = request.headers.get("x-request-id")
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped if stripped and _REQUEST_ID_PATTERN.fullmatch(stripped) else None


@router.get("/preview", response_model=QRLinkPreviewResponse)
async def preview_qr(
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    intent: Annotated[QRIntent, Query()] = QRIntent.MENU,
    custom_text: Annotated[str | None, Query(max_length=100)] = None,
) -> QRLinkPreviewResponse:
    """Return `wa.me` deep-link and inline SVG preview (Admin-only)."""
    return await QRService.generate_preview(
        db,
        intent=intent,
        custom_text=custom_text,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
        settings=settings,
    )


@router.get("/download")
async def download_qr(
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    intent: Annotated[QRIntent, Query()] = QRIntent.MENU,
    fmt: Annotated[QRFormat, Query(alias="format")] = QRFormat.SVG,
    custom_text: Annotated[str | None, Query(max_length=100)] = None,
) -> Response:
    """Download QR code as SVG or PNG (Admin-only)."""
    content, media_type, filename = await QRService.generate_download(
        db,
        intent=intent,
        fmt=fmt,
        custom_text=custom_text,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
        settings=settings,
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
