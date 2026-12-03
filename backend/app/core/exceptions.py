"""Structured application exceptions and FastAPI exception handlers."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("utility_connect.exceptions")

_SENSITIVE_LOC_PARTS = frozenset(
    {
        "password",
        "new_password",
        "current_password",
        "demo_pin",
        "demo_pin_hash",
        "pin",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "authorization",
        "cookie",
    }
)


class AppError(Exception):
    """Base structured application error rendered as `{"detail": ..., "error_code": ...}`."""

    def __init__(
        self,
        detail: str,
        error_code: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.error_code = error_code
        self.status_code = status_code
        self.headers = headers


class AuthenticationError(AppError):
    """Raised when authentication credentials or tokens are missing, invalid, or expired."""

    def __init__(
        self,
        detail: str = "Authentication failed.",
        error_code: str = "AUTH_INVALID_CREDENTIALS",
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            detail=detail,
            error_code=error_code,
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers=headers or {"WWW-Authenticate": "Bearer"},
        )


class AuthorizationError(AppError):
    """Raised when an authenticated principal lacks required role, status, or CSRF origin."""

    def __init__(
        self,
        detail: str = "Insufficient permissions.",
        error_code: str = "AUTH_INSUFFICIENT_ROLE",
    ) -> None:
        super().__init__(
            detail=detail,
            error_code=error_code,
            status_code=status.HTTP_403_FORBIDDEN,
        )


class RateLimitExceededError(AppError):
    """Raised when a rate-limit policy is exceeded."""

    def __init__(
        self,
        retry_after_seconds: int,
        detail: str = "Too many requests. Please try again later.",
        error_code: str = "RATE_LIMIT_EXCEEDED",
    ) -> None:
        retry_after = max(1, int(retry_after_seconds))
        super().__init__(
            detail=detail,
            error_code=error_code,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(retry_after)},
        )


class NotFoundError(AppError):
    """Raised when a requested resource cannot be found."""

    def __init__(
        self,
        detail: str = "Resource not found.",
        error_code: str = "RESOURCE_NOT_FOUND",
    ) -> None:
        super().__init__(
            detail=detail,
            error_code=error_code,
            status_code=status.HTTP_404_NOT_FOUND,
        )


class ConflictError(AppError):
    """Raised when an operation conflicts with existing resource state."""

    def __init__(
        self,
        detail: str = "Resource conflict.",
        error_code: str = "RESOURCE_CONFLICT",
    ) -> None:
        super().__init__(
            detail=detail,
            error_code=error_code,
            status_code=status.HTTP_409_CONFLICT,
        )


def _sanitize_validation_errors(errors: list[Any]) -> list[dict[str, Any]]:
    """Strip `input` and sensitive context values from Pydantic validation errors."""
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        if not isinstance(err, dict):
            continue
        loc = list(err.get("loc", ()))
        loc_lower = {str(part).lower() for part in loc}
        msg = str(err.get("msg", "Invalid value"))
        if loc_lower & _SENSITIVE_LOC_PARTS:
            msg = "Invalid sensitive field value"
        sanitized.append(
            {
                "loc": loc,
                "msg": msg,
                "type": str(err.get("type", "value_error")),
            }
        )
    return sanitized


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    """Render AppError in the standard error envelope."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "error_code": exc.error_code},
        headers=exc.headers,
    )


async def validation_error_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Render HTTP 422 validation errors without echoing raw sensitive inputs."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "detail": "Request validation failed",
            "error_code": "VALIDATION_ERROR",
            "errors": _sanitize_validation_errors(list(exc.errors())),
        },
    )


async def http_exception_handler(
    _request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    """Render Starlette/FastAPI HTTPException in the standard error envelope."""
    detail = str(exc.detail) if exc.detail else "HTTP error"
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail, "error_code": f"HTTP_{exc.status_code}"},
        headers=getattr(exc, "headers", None),
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render a safe HTTP 500 envelope without leaking stack traces, SQL, or paths."""
    logger.error(
        "Unhandled server exception on %s %s (%s)",
        request.method,
        request.url.path,
        type(exc).__name__,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "An unexpected internal error occurred",
            "error_code": "INTERNAL_SERVER_ERROR",
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all structured exception handlers on a FastAPI application."""
    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_exception_handler)
