"""FastAPI router for Staff/Admin meter reading inspection and review (`/api/v1/readings/*`)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.auth.dependencies import require_roles
from app.modules.auth.models import User, UserRole
from app.modules.readings.models import ReadingValidationStatus
from app.modules.readings.schemas import (
    MeterReadingApproveRequest,
    MeterReadingCorrectRequest,
    MeterReadingListResponse,
    MeterReadingRejectRequest,
    MeterReadingResponse,
)
from app.modules.readings.service import ReadingService

router = APIRouter(prefix="/readings", tags=["Readings"])

_ReviewerUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))]
_DbSession = Annotated[AsyncSession, Depends(get_db)]


def _extract_client_ip(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


def _extract_request_id(request: Request) -> str | None:
    return request.headers.get("x-request-id")


@router.get(
    "",
    response_model=MeterReadingListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))],
)
async def list_readings(
    db: _DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    validation_status: Annotated[ReadingValidationStatus | None, Query(alias="status")] = None,
    consumer_id: uuid.UUID | None = None,
) -> MeterReadingListResponse:
    """List meter readings with optional status and consumer filters (Admin/Staff)."""
    return await ReadingService.list_readings(
        db,
        page=page,
        page_size=page_size,
        status=validation_status,
        consumer_id=consumer_id,
    )


@router.get(
    "/{reading_id}",
    response_model=MeterReadingResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))],
)
async def get_reading(
    reading_id: uuid.UUID,
    db: _DbSession,
) -> MeterReadingResponse:
    """Retrieve a single meter reading by UUID (Admin/Staff)."""
    return await ReadingService.get_reading(db, reading_id)


@router.post(
    "/{reading_id}/approve",
    response_model=MeterReadingResponse,
    status_code=status.HTTP_200_OK,
)
async def approve_reading(
    reading_id: uuid.UUID,
    request: Request,
    reviewer: _ReviewerUser,
    db: _DbSession,
    payload: MeterReadingApproveRequest | None = None,
) -> MeterReadingResponse:
    """Approve a PENDING_REVIEW meter reading as-is (Admin/Staff)."""
    return await ReadingService.approve_reading(
        db,
        reading_id,
        actor_id=reviewer.id,
        actor_role=reviewer.role,
        note=payload.note if payload is not None else None,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.post(
    "/{reading_id}/correct",
    response_model=MeterReadingResponse,
    status_code=status.HTTP_200_OK,
)
async def correct_reading(
    reading_id: uuid.UUID,
    payload: MeterReadingCorrectRequest,
    request: Request,
    reviewer: _ReviewerUser,
    db: _DbSession,
) -> MeterReadingResponse:
    """Correct and approve a PENDING_REVIEW meter reading (Admin/Staff)."""
    return await ReadingService.correct_and_approve_reading(
        db,
        reading_id,
        payload,
        actor_id=reviewer.id,
        actor_role=reviewer.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.post(
    "/{reading_id}/reject",
    response_model=MeterReadingResponse,
    status_code=status.HTTP_200_OK,
)
async def reject_reading(
    reading_id: uuid.UUID,
    payload: MeterReadingRejectRequest,
    request: Request,
    reviewer: _ReviewerUser,
    db: _DbSession,
) -> MeterReadingResponse:
    """Reject a PENDING_REVIEW meter reading with a mandatory reason (Admin/Staff)."""
    return await ReadingService.reject_reading(
        db,
        reading_id,
        payload,
        actor_id=reviewer.id,
        actor_role=reviewer.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )
