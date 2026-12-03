"""FastAPI routers for Admin operational analytics, CSV exports, and log viewers."""

import re
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.analytics.schemas import (
    AuditLogListResponse,
    OperationalKPIResponse,
    WhatsAppLogListResponse,
)
from app.modules.analytics.service import AnalyticsService
from app.modules.audit.schemas import REQUEST_ID_RE
from app.modules.auth.dependencies import require_roles
from app.modules.auth.models import User, UserRole
from app.modules.grievances.models import GrievanceStatus
from app.modules.readings.models import ReadingValidationStatus
from app.modules.whatsapp.models import WhatsAppDirection, WhatsAppMessageStatus

analytics_router = APIRouter(prefix="/analytics", tags=["Analytics"])
logs_router = APIRouter(prefix="/logs", tags=["Logs"])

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


@analytics_router.get(
    "/kpis",
    response_model=OperationalKPIResponse,
    dependencies=[Depends(require_roles(UserRole.ADMIN))],
)
async def get_kpis(db: _DbSession) -> OperationalKPIResponse:
    """Return aggregated operational KPIs (Admin-only)."""
    return await AnalyticsService.get_kpis(db)


@analytics_router.get("/exports/readings.csv")
async def export_readings_csv(
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
    reading_status: Annotated[ReadingValidationStatus | None, Query(alias="status")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    """Export meter readings as formula-safe CSV (Admin-only)."""
    csv_body = await AnalyticsService.export_readings_csv(
        db,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        status=reading_status,
        date_from=date_from,
        date_to=date_to,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )
    return Response(
        content=csv_body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="meter-readings.csv"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@analytics_router.get("/exports/grievances.csv")
async def export_grievances_csv(
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
    grievance_status: Annotated[GrievanceStatus | None, Query(alias="status")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    """Export grievances as formula-safe CSV (Admin-only)."""
    csv_body = await AnalyticsService.export_grievances_csv(
        db,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        status=grievance_status,
        date_from=date_from,
        date_to=date_to,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )
    return Response(
        content=csv_body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="grievances.csv"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@logs_router.get(
    "/whatsapp",
    response_model=WhatsAppLogListResponse,
    dependencies=[Depends(require_roles(UserRole.ADMIN))],
)
async def list_whatsapp_logs(
    db: _DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    direction: WhatsAppDirection | None = None,
    msg_status: Annotated[WhatsAppMessageStatus | None, Query(alias="status")] = None,
) -> WhatsAppLogListResponse:
    """List masked WhatsApp activity logs (Admin-only)."""
    return await AnalyticsService.list_whatsapp_logs(
        db,
        page=page,
        page_size=page_size,
        direction=direction,
        status=msg_status,
    )


@logs_router.get(
    "/audit",
    response_model=AuditLogListResponse,
    dependencies=[Depends(require_roles(UserRole.ADMIN))],
)
async def list_audit_logs(
    db: _DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    action: Annotated[str | None, Query(max_length=100)] = None,
    entity_type: Annotated[str | None, Query(max_length=64)] = None,
) -> AuditLogListResponse:
    """List immutable security audit logs (Admin-only)."""
    return await AnalyticsService.list_audit_logs(
        db,
        page=page,
        page_size=page_size,
        action=action,
        entity_type=entity_type,
    )
