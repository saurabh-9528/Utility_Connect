"""FastAPI router for Admin-only Consumer management (`/api/v1/consumers/*`)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.modules.auth.dependencies import require_roles
from app.modules.auth.models import User, UserRole
from app.modules.consumers.schemas import (
    ConsumerCreate,
    ConsumerListResponse,
    ConsumerPhoneRevealResponse,
    ConsumerResponse,
    ConsumerUpdate,
)
from app.modules.consumers.service import ConsumerService

router = APIRouter(prefix="/consumers", tags=["Consumers"])

_AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
_DbSession = Annotated[AsyncSession, Depends(get_db)]


def _extract_client_ip(request: Request) -> str | None:
    """Return the direct peer IP address without trusting forwarded headers."""
    return request.client.host if request.client is not None else None


def _extract_request_id(request: Request) -> str | None:
    """Extract raw X-Request-ID header for downstream service sanitization."""
    return request.headers.get("x-request-id")


@router.post(
    "",
    response_model=ConsumerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_consumer(
    payload: ConsumerCreate,
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
) -> ConsumerResponse:
    """Create a new utility Consumer (Admin-only)."""
    return await ConsumerService.create_consumer(
        db,
        payload,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.get(
    "",
    response_model=ConsumerListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles(UserRole.ADMIN))],
)
async def list_consumers(
    db: _DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    search: Annotated[str | None, Query(max_length=100)] = None,
    is_active: bool | None = None,
) -> ConsumerListResponse:
    """Return a paginated, deterministically ordered list of masked Consumers (Admin-only)."""
    return await ConsumerService.list_consumers(
        db,
        page=page,
        page_size=page_size,
        search=search,
        is_active=is_active,
    )


@router.get(
    "/{consumer_id}",
    response_model=ConsumerResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles(UserRole.ADMIN))],
)
async def get_consumer(
    consumer_id: uuid.UUID,
    db: _DbSession,
) -> ConsumerResponse:
    """Retrieve a single Consumer by UUID with masked phone number (Admin-only)."""
    return await ConsumerService.get_consumer(db, consumer_id)


@router.patch(
    "/{consumer_id}",
    response_model=ConsumerResponse,
    status_code=status.HTTP_200_OK,
)
async def update_consumer(
    consumer_id: uuid.UUID,
    payload: ConsumerUpdate,
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
) -> ConsumerResponse:
    """Apply a partial Consumer update (Admin-only)."""
    return await ConsumerService.update_consumer(
        db,
        consumer_id,
        payload,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.post(
    "/{consumer_id}/activate",
    response_model=ConsumerResponse,
    status_code=status.HTTP_200_OK,
)
async def activate_consumer(
    consumer_id: uuid.UUID,
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
) -> ConsumerResponse:
    """Idempotently activate a Consumer (Admin-only)."""
    return await ConsumerService.activate_consumer(
        db,
        consumer_id,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.post(
    "/{consumer_id}/deactivate",
    response_model=ConsumerResponse,
    status_code=status.HTTP_200_OK,
)
async def deactivate_consumer(
    consumer_id: uuid.UUID,
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
) -> ConsumerResponse:
    """Idempotently deactivate a Consumer (Admin-only)."""
    return await ConsumerService.deactivate_consumer(
        db,
        consumer_id,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )


@router.post(
    "/{consumer_id}/phone-reveal",
    response_model=ConsumerPhoneRevealResponse,
    status_code=status.HTTP_200_OK,
)
async def reveal_consumer_phone(
    consumer_id: uuid.UUID,
    request: Request,
    current_admin: _AdminUser,
    db: _DbSession,
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> ConsumerPhoneRevealResponse:
    """Rate-limited, audited Admin-only reveal of a Consumer's unmasked phone number."""
    return await ConsumerService.reveal_consumer_phone(
        db,
        consumer_id,
        actor_id=current_admin.id,
        actor_role=current_admin.role,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
        rate_limiter=rate_limiter,
    )
