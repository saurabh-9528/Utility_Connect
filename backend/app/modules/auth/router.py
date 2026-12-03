"""FastAPI router for dashboard authentication (`/api/v1/auth/*`)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.modules.auth.dependencies import get_current_user, verify_csrf_origin
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    AuthenticatedUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)
from app.modules.auth.service import AuthService

REFRESH_COOKIE_NAME = "uc_refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _extract_client_ip(request: Request) -> str | None:
    """Return the direct peer IP address without trusting forwarded headers."""
    return request.client.host if request.client is not None else None


def _extract_request_id(request: Request) -> str | None:
    """Extract raw X-Request-ID header for downstream service sanitization."""
    return request.headers.get("x-request-id")


def _set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    """Attach the HttpOnly refresh-token cookie using configured security attributes."""
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_token,
        max_age=settings.refresh_token_expire_days * 86_400,
        path=REFRESH_COOKIE_PATH,
        secure=bool(settings.cookie_secure),
        httponly=True,
        samesite=settings.cookie_samesite,
    )


def _delete_refresh_cookie(response: Response, settings: Settings) -> None:
    """Clear the refresh-token cookie with attributes matching cookie creation."""
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        secure=bool(settings.cookie_secure),
        httponly=True,
        samesite=settings.cookie_samesite,
    )


@router.post("/login", response_model=LoginResponse)
async def login(
    credentials: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> LoginResponse:
    """Authenticate an Admin/Staff user and issue access token + HttpOnly refresh cookie."""
    login_response, raw_refresh = await AuthService.authenticate_user(
        db,
        credentials,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
        rate_limiter=rate_limiter,
        settings=settings,
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return login_response


@router.post(
    "/refresh",
    response_model=RefreshResponse,
    dependencies=[Depends(verify_csrf_origin)],
)
async def refresh(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    rate_limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RefreshResponse | JSONResponse:
    """Rotate the HttpOnly refresh cookie and return a fresh access token."""
    raw_refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    try:
        refresh_response, new_raw_refresh = await AuthService.refresh_session(
            db,
            raw_refresh_token,
            ip_address=_extract_client_ip(request),
            request_id=_extract_request_id(request),
            rate_limiter=rate_limiter,
            settings=settings,
        )
    except (AuthenticationError, AuthorizationError) as exc:
        err_response = JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "error_code": exc.error_code},
            headers=exc.headers,
        )
        _delete_refresh_cookie(err_response, settings)
        return err_response

    _set_refresh_cookie(response, new_raw_refresh, settings)
    return refresh_response


@router.post(
    "/logout",
    response_model=LogoutResponse,
    dependencies=[Depends(verify_csrf_origin)],
)
async def logout(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> LogoutResponse:
    """Idempotently revoke the refresh token family and clear the refresh cookie."""
    raw_refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    logout_response = await AuthService.logout_session(
        db,
        raw_refresh_token,
        ip_address=_extract_client_ip(request),
        request_id=_extract_request_id(request),
    )
    _delete_refresh_cookie(response, settings)
    return logout_response


@router.get("/me", response_model=AuthenticatedUserResponse)
async def get_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> AuthenticatedUserResponse:
    """Return the authenticated user's profile from the database."""
    return AuthenticatedUserResponse.model_validate(current_user)
