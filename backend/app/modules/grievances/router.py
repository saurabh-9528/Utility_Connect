"""FastAPI router for billing grievances and timeline events (`/api/v1/grievances/*`)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.auth.dependencies import require_roles
from app.modules.auth.models import User, UserRole
from app.modules.grievances.models import GrievanceActorType, GrievanceCategory, GrievanceStatus
from app.modules.grievances.schemas import (
    GrievanceAssignRequest,
    GrievanceCommentRequest,
    GrievanceCreate,
    GrievanceDetailResponse,
    GrievanceListResponse,
    GrievanceStatusUpdateRequest,
)
from app.modules.grievances.service import GrievanceService

router = APIRouter(prefix="/grievances", tags=["Grievances"])

_AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
_OpsUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))]
_DbSession = Annotated[AsyncSession, Depends(get_db)]


def _extract_client_ip(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


def _extract_request_id(request: Request) -> str | None:
    return request.headers.get("x-request-id")


@router.post(
    "",
    response_model=GrievanceDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_grievance(
    payload: GrievanceCreate,
    request: Request,
    current_user: _OpsUser,
    db: _DbSession,
) -> GrievanceDetailResponse:
    """Register a new billing grievance ticket (Admin/Staff)."""
    actor_type = (
        GrievanceActorType.ADMIN
        if current_user.role == UserRole.ADMIN.value
        else GrievanceActorType.STAFF
    )
    return await GrievanceService.create_grievance(
        db,
        payload,
        actor_id=current_user.id,
        actor_role=current_user.role,
        actor_type=actor_type,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.get(
    "",
    response_model=GrievanceListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_grievances(
    current_user: _OpsUser,
    db: _DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    grievance_status: Annotated[GrievanceStatus | None, Query(alias="status")] = None,
    category: GrievanceCategory | None = None,
    assigned_to: uuid.UUID | None = None,
) -> GrievanceListResponse:
    """List grievances; Staff users see only tickets assigned to them."""
    return await GrievanceService.list_grievances(
        db,
        current_user=current_user,
        page=page,
        page_size=page_size,
        status=grievance_status,
        category=category,
        assigned_to=assigned_to,
    )


@router.get(
    "/{grievance_id}",
    response_model=GrievanceDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_grievance(
    grievance_id: uuid.UUID,
    current_user: _OpsUser,
    db: _DbSession,
) -> GrievanceDetailResponse:
    """Retrieve grievance details and ordered timeline events."""
    return await GrievanceService.get_grievance(db, grievance_id, current_user=current_user)


@router.post(
    "/{grievance_id}/assign",
    response_model=GrievanceDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def assign_grievance(
    grievance_id: uuid.UUID,
    payload: GrievanceAssignRequest,
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
) -> GrievanceDetailResponse:
    """Assign a non-terminal grievance to an active Staff/Admin user (Admin-only)."""
    return await GrievanceService.assign_grievance(
        db,
        grievance_id,
        payload,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.patch(
    "/{grievance_id}/status",
    response_model=GrievanceDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def update_grievance_status(
    grievance_id: uuid.UUID,
    payload: GrievanceStatusUpdateRequest,
    request: Request,
    current_user: _OpsUser,
    db: _DbSession,
) -> GrievanceDetailResponse:
    """Transition grievance status while enforcing BR-03 terminal immutability."""
    return await GrievanceService.update_status(
        db,
        grievance_id,
        payload,
        current_user=current_user,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.post(
    "/{grievance_id}/comments",
    response_model=GrievanceDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def add_grievance_comment(
    grievance_id: uuid.UUID,
    payload: GrievanceCommentRequest,
    request: Request,
    current_user: _OpsUser,
    db: _DbSession,
) -> GrievanceDetailResponse:
    """Append an internal or external comment event to a grievance timeline."""
    return await GrievanceService.add_comment(
        db,
        grievance_id,
        payload,
        current_user=current_user,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )
