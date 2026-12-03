"""FastAPI authentication, RBAC, and CSRF origin-validation dependencies."""

import ipaddress
import uuid
from collections.abc import Callable, Coroutine
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.security import TokenValidationError, verify_access_token
from app.modules.auth.models import User, UserRole

_bearer_scheme = HTTPBearer(auto_error=False)
_SUPPORTED_ORIGIN_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS = {"http": 80, "https": 443}


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """Authenticate a Bearer access JWT and return the active database-backed User."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials.strip()
    ):
        raise AuthenticationError(
            "Missing or invalid authentication credentials.",
            "AUTH_MISSING_TOKEN",
        )

    try:
        claims = verify_access_token(credentials.credentials, settings=settings)
    except TokenValidationError as exc:
        raise AuthenticationError(exc.detail, exc.error_code) from None

    try:
        user_id = uuid.UUID(claims.sub)
        UserRole(claims.role)
    except ValueError:
        raise AuthenticationError("Invalid access token claims.", "AUTH_INVALID_TOKEN") from None

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise AuthenticationError("User not found.", "AUTH_INVALID_TOKEN")

    if not user.is_active:
        raise AuthorizationError("Account is inactive.", "AUTH_ACCOUNT_INACTIVE")

    return user


def require_roles(*allowed_roles: UserRole) -> Callable[..., Coroutine[Any, Any, User]]:
    """Build a FastAPI dependency enforcing that the DB-backed user holds an allowed role."""
    if not allowed_roles:
        raise ValueError("require_roles() requires at least one allowed UserRole.")

    allowed_values = frozenset(UserRole(role).value for role in allowed_roles)

    async def _role_dependency(
        current_user: Annotated[User, Depends(get_current_user)],
    ) -> User:
        try:
            authoritative_role = UserRole(current_user.role).value
        except ValueError:
            raise AuthorizationError(
                "Insufficient permissions.",
                "AUTH_INSUFFICIENT_ROLE",
            ) from None

        if authoritative_role not in allowed_values:
            raise AuthorizationError(
                "Insufficient permissions.",
                "AUTH_INSUFFICIENT_ROLE",
            )
        return current_user

    return _role_dependency


def _parse_normalized_origin(
    raw_url: str,
    *,
    require_origin_only: bool,
) -> tuple[str, str, int] | None:
    """Parse and normalize a URL/Origin into `(scheme, hostname, effective_port)` or None."""
    stripped = raw_url.strip()
    if not stripped or stripped == "*":
        return None

    try:
        parsed = urlsplit(stripped)
    except ValueError:
        return None

    scheme = parsed.scheme.lower()
    if scheme not in _SUPPORTED_ORIGIN_SCHEMES:
        return None

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None

    if require_origin_only and (parsed.path or parsed.query or parsed.fragment):
        return None

    hostname = parsed.hostname
    if not hostname:
        return None

    normalized_host = hostname.lower()
    if ":" in normalized_host:
        try:
            normalized_host = str(ipaddress.ip_address(normalized_host))
        except ValueError:
            return None

    try:
        port = parsed.port
    except ValueError:
        return None

    if port is None:
        effective_port = _DEFAULT_PORTS[scheme]
    elif 1 <= port <= 65535:
        effective_port = port
    else:
        return None

    return (scheme, normalized_host, effective_port)


async def verify_csrf_origin(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Enforce exact-tuple Origin/Referer CSRF validation for cookie-authenticated routes."""
    raw_origin = request.headers.get("origin")
    if raw_origin is not None:
        candidate = _parse_normalized_origin(raw_origin, require_origin_only=True)
    else:
        raw_referer = request.headers.get("referer")
        if raw_referer is None:
            raise AuthorizationError(
                "Missing Origin or Referer header.",
                "AUTH_CSRF_ORIGIN_MISSING",
            )
        candidate = _parse_normalized_origin(raw_referer, require_origin_only=False)

    if candidate is None:
        raise AuthorizationError(
            "Invalid or untrusted request origin.",
            "AUTH_CSRF_ORIGIN_INVALID",
        )

    trusted_origins = {
        normalized
        for origin in settings.cors_origins
        if (normalized := _parse_normalized_origin(origin, require_origin_only=True)) is not None
    }
    if candidate not in trusted_origins:
        raise AuthorizationError(
            "Request origin is not permitted.",
            "AUTH_CSRF_ORIGIN_UNTRUSTED",
        )
