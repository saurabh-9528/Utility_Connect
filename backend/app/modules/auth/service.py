"""Authentication service: login, refresh-token rotation/reuse revocation, and logout."""

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    RateLimitExceededError,
)
from app.core.rate_limit import (
    LOGIN_ACCOUNT_POLICY,
    LOGIN_COMBINED_POLICY,
    LOGIN_IP_POLICY,
    REFRESH_IP_POLICY,
    RateLimiter,
    account_key,
    combined_key,
    get_rate_limiter,
    ip_key,
)
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
    verify_dummy_password,
    verify_password,
)
from app.modules.audit.schemas import (
    REQUEST_ID_RE,
    AuditActorRole,
    AuthLoginFailedReason,
    normalize_ip_address,
)
from app.modules.audit.service import AuditService
from app.modules.auth.models import RefreshToken, User
from app.modules.auth.schemas import (
    AuthenticatedUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)

_REQUEST_ID_PATTERN = re.compile(REQUEST_ID_RE)


def _sanitize_request_id(raw_request_id: str | None) -> str | None:
    """Validate incoming request_id against REQUEST_ID_RE; return None if invalid."""
    if raw_request_id is None:
        return None
    stripped = raw_request_id.strip()
    if not stripped or not _REQUEST_ID_PATTERN.fullmatch(stripped):
        return None
    return stripped


def _ensure_utc(dt: datetime) -> datetime:
    """Ensure a datetime is timezone-aware in UTC before comparisons."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class AuthService:
    """Business logic for dashboard authentication and refresh-token lifecycle."""

    @staticmethod
    async def authenticate_user(
        db: AsyncSession,
        credentials: LoginRequest,
        *,
        ip_address: str | None = None,
        request_id: str | None = None,
        rate_limiter: RateLimiter | None = None,
        settings: Settings | None = None,
    ) -> tuple[LoginResponse, str]:
        """Authenticate an Admin/Staff user and issue access + opaque refresh tokens."""
        cfg = settings or get_settings()
        limiter = rate_limiter or get_rate_limiter()
        normalized_email = credentials.email.strip().lower()
        safe_request_id = _sanitize_request_id(request_id)
        client_ip = normalize_ip_address(ip_address) or "unknown"

        for key, policy in (
            (combined_key("login", client_ip, normalized_email), LOGIN_COMBINED_POLICY),
            (account_key("login", normalized_email), LOGIN_ACCOUNT_POLICY),
            (ip_key("login", client_ip), LOGIN_IP_POLICY),
        ):
            rate_result = await limiter.check(key, policy)
            if not rate_result.allowed:
                await AuditService.record_event(
                    db,
                    action="AUTH_LOGIN_FAILED",
                    entity_type="auth",
                    actor_id=None,
                    actor_role=AuditActorRole.ANONYMOUS,
                    metadata={"reason": AuthLoginFailedReason.RATE_LIMITED},
                    ip_address=ip_address,
                    request_id=safe_request_id,
                )
                await db.commit()
                raise RateLimitExceededError(
                    retry_after_seconds=rate_result.retry_after_seconds
                )

        user_result = await db.execute(select(User).where(User.email == normalized_email))
        user = user_result.scalar_one_or_none()

        if user is None:
            verify_dummy_password(credentials.password)
            await AuditService.record_event(
                db,
                action="AUTH_LOGIN_FAILED",
                entity_type="auth",
                actor_id=None,
                actor_role=AuditActorRole.ANONYMOUS,
                metadata={"reason": AuthLoginFailedReason.INVALID_CREDENTIALS},
                ip_address=ip_address,
                request_id=safe_request_id,
            )
            await db.commit()
            raise AuthenticationError(
                "Invalid email or password.",
                "AUTH_INVALID_CREDENTIALS",
            )

        if not verify_password(credentials.password, user.password_hash):
            await AuditService.record_event(
                db,
                action="AUTH_LOGIN_FAILED",
                entity_type="user",
                actor_id=user.id,
                actor_role=user.role,
                entity_id=user.id,
                metadata={"reason": AuthLoginFailedReason.INVALID_CREDENTIALS},
                ip_address=ip_address,
                request_id=safe_request_id,
            )
            await db.commit()
            raise AuthenticationError(
                "Invalid email or password.",
                "AUTH_INVALID_CREDENTIALS",
            )

        if not user.is_active:
            await AuditService.record_event(
                db,
                action="AUTH_LOGIN_FAILED",
                entity_type="user",
                actor_id=user.id,
                actor_role=user.role,
                entity_id=user.id,
                metadata={"reason": AuthLoginFailedReason.ACCOUNT_INACTIVE},
                ip_address=ip_address,
                request_id=safe_request_id,
            )
            await db.commit()
            raise AuthorizationError(
                "Account is inactive.",
                "AUTH_ACCOUNT_INACTIVE",
            )

        now = datetime.now(UTC)
        family_id = uuid.uuid4()
        raw_refresh = generate_refresh_token()
        token_hash = hash_refresh_token(raw_refresh)
        expires_at = now + timedelta(days=cfg.refresh_token_expire_days)

        db.add(
            RefreshToken(
                user_id=user.id,
                token_hash=token_hash,
                family_id=family_id,
                expires_at=expires_at,
            )
        )
        access_token = create_access_token(user.id, user.role, settings=cfg)

        await AuditService.record_event(
            db,
            action="AUTH_LOGIN_SUCCESS",
            entity_type="user",
            actor_id=user.id,
            actor_role=user.role,
            entity_id=user.id,
            ip_address=ip_address,
            request_id=safe_request_id,
        )
        await db.commit()

        response = LoginResponse(
            access_token=access_token,
            expires_in=cfg.access_token_expire_minutes * 60,
            user=AuthenticatedUserResponse.model_validate(user),
        )
        return response, raw_refresh

    @staticmethod
    async def refresh_session(
        db: AsyncSession,
        raw_refresh_token: str | None,
        *,
        ip_address: str | None = None,
        request_id: str | None = None,
        rate_limiter: RateLimiter | None = None,
        settings: Settings | None = None,
    ) -> tuple[RefreshResponse, str]:
        """Rotate a valid refresh token or revoke the token family on reuse."""
        cfg = settings or get_settings()
        limiter = rate_limiter or get_rate_limiter()
        safe_request_id = _sanitize_request_id(request_id)
        normalized_ip = normalize_ip_address(ip_address)
        client_ip = normalized_ip or "unknown"

        rate_result = await limiter.check(ip_key("refresh", client_ip), REFRESH_IP_POLICY)
        if not rate_result.allowed:
            retry_after = max(1, int(rate_result.retry_after_seconds))
            await AuditService.record_event(
                db,
                action="AUTH_REFRESH_RATE_LIMITED",
                entity_type="auth",
                actor_id=None,
                actor_role=AuditActorRole.SYSTEM,
                metadata={"retry_after_seconds": retry_after},
                ip_address=normalized_ip,
                request_id=safe_request_id,
            )
            await db.commit()
            raise RateLimitExceededError(retry_after_seconds=retry_after)

        if not raw_refresh_token or not raw_refresh_token.strip():
            raise AuthenticationError(
                "Missing refresh token.",
                "AUTH_MISSING_REFRESH_TOKEN",
            )

        token_hash = hash_refresh_token(raw_refresh_token)
        token_result = await db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        )
        token_row = token_result.scalar_one_or_none()
        if token_row is None:
            raise AuthenticationError(
                "Invalid refresh token.",
                "AUTH_INVALID_REFRESH_TOKEN",
            )

        now = datetime.now(UTC)

        if token_row.revoked_at is not None:
            await db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.family_id == token_row.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            user = (
                await db.execute(select(User).where(User.id == token_row.user_id))
            ).scalar_one_or_none()
            actor_role: str = user.role if user is not None else AuditActorRole.SYSTEM
            actor_id = user.id if user is not None else None

            await AuditService.record_event(
                db,
                action="AUTH_REFRESH_REUSE_DETECTED",
                entity_type="refresh_token_family",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=token_row.family_id,
                metadata={"family_id": token_row.family_id},
                ip_address=ip_address,
                request_id=safe_request_id,
            )
            await db.commit()
            raise AuthenticationError(
                "Refresh token reuse detected.",
                "AUTH_TOKEN_REUSED",
            )

        if _ensure_utc(token_row.expires_at) <= now:
            token_row.revoked_at = now
            await db.commit()
            raise AuthenticationError(
                "Refresh token has expired.",
                "AUTH_REFRESH_EXPIRED",
            )

        user = (
            await db.execute(select(User).where(User.id == token_row.user_id))
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            await db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.family_id == token_row.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            await db.commit()
            raise AuthorizationError(
                "Account is inactive.",
                "AUTH_ACCOUNT_INACTIVE",
            )

        token_row.revoked_at = now
        new_raw_refresh = generate_refresh_token()
        new_token_hash = hash_refresh_token(new_raw_refresh)
        new_expires_at = now + timedelta(days=cfg.refresh_token_expire_days)

        db.add(
            RefreshToken(
                user_id=user.id,
                token_hash=new_token_hash,
                family_id=token_row.family_id,
                expires_at=new_expires_at,
            )
        )
        access_token = create_access_token(user.id, user.role, settings=cfg)

        await AuditService.record_event(
            db,
            action="AUTH_TOKEN_REFRESHED",
            entity_type="refresh_token_family",
            actor_id=user.id,
            actor_role=user.role,
            entity_id=token_row.family_id,
            metadata={"family_id": token_row.family_id},
            ip_address=ip_address,
            request_id=safe_request_id,
        )
        await db.commit()

        return (
            RefreshResponse(
                access_token=access_token,
                expires_in=cfg.access_token_expire_minutes * 60,
            ),
            new_raw_refresh,
        )

    @staticmethod
    async def logout_session(
        db: AsyncSession,
        raw_refresh_token: str | None,
        *,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> LogoutResponse:
        """Idempotently revoke the presented refresh token's family and record AUTH_LOGOUT."""
        if not raw_refresh_token or not raw_refresh_token.strip():
            return LogoutResponse()

        token_hash = hash_refresh_token(raw_refresh_token)
        token_row = (
            await db.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
        ).scalar_one_or_none()
        if token_row is None:
            return LogoutResponse()

        now = datetime.now(UTC)
        await db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

        user = (
            await db.execute(select(User).where(User.id == token_row.user_id))
        ).scalar_one_or_none()
        actor_role: str = user.role if user is not None else AuditActorRole.SYSTEM
        actor_id = user.id if user is not None else None

        await AuditService.record_event(
            db,
            action="AUTH_LOGOUT",
            entity_type="refresh_token_family",
            actor_id=actor_id,
            actor_role=actor_role,
            entity_id=token_row.family_id,
            ip_address=ip_address,
            request_id=_sanitize_request_id(request_id),
        )
        await db.commit()
        return LogoutResponse()
