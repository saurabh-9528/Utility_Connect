"""Unit tests for AuthService (strictly mocked AsyncSession, no live DB)."""

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    RateLimitExceededError,
)
from app.core.rate_limit import (
    REFRESH_IP_POLICY,
    InMemoryRateLimiter,
    RateLimitResult,
    ip_key,
)
from app.core.security import hash_password, hash_refresh_token
from app.modules.audit.models import AuditLog
from app.modules.audit.schemas import AuditActorRole, AuthLoginFailedReason
from app.modules.auth.models import RefreshToken, User, UserRole
from app.modules.auth.schemas import LoginRequest
from app.modules.auth.service import AuthService


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secrets.token_urlsafe(32),
        ACCESS_TOKEN_EXPIRE_MINUTES=15,
        REFRESH_TOKEN_EXPIRE_DAYS=7,
    )


def _make_user(
    *,
    email: str = "admin@example.com",
    password: str = "ValidPassword!23",
    role: UserRole = UserRole.ADMIN,
    is_active: bool = True,
) -> User:
    now = datetime.now(UTC)
    return User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(password),
        full_name="Test User",
        role=role.value,
        is_active=is_active,
        created_at=now,
        updated_at=now,
    )


def _scalar_result(value: object) -> MagicMock:
    res = MagicMock()
    res.scalar_one_or_none.return_value = value
    return res


def _make_mock_db(execute_results: list[object] | None = None) -> AsyncMock:
    db = AsyncMock(spec=AsyncSession)
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    if execute_results is not None:
        db.execute = AsyncMock(side_effect=execute_results)
    else:
        db.execute = AsyncMock(return_value=_scalar_result(None))
    return db


# ---------------------------------------------------------------------------
# Login tests
# ---------------------------------------------------------------------------


async def test_login_success_creates_hashed_refresh_token_and_audits() -> None:
    """Valid login issues access + refresh tokens, stores only SHA-256 hash, and commits once."""
    user = _make_user(email="admin@example.com", password="CorrectPassword!1")
    db = _make_mock_db([_scalar_result(user)])
    limiter = InMemoryRateLimiter()
    cfg = _test_settings()

    req = LoginRequest(email="  ADMIN@Example.COM ", password="CorrectPassword!1")
    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        resp, raw_refresh = await AuthService.authenticate_user(
            db,
            req,
            ip_address="127.0.0.1",
            request_id="req-login-1",
            rate_limiter=limiter,
            settings=cfg,
        )

    assert resp.token_type == "bearer"
    assert resp.expires_in == 900
    assert resp.user.email == "admin@example.com"
    assert len(raw_refresh) >= 43

    added_obj = db.add.call_args.args[0]
    assert isinstance(added_obj, RefreshToken)
    assert added_obj.user_id == user.id
    assert added_obj.token_hash == hash_refresh_token(raw_refresh)
    assert added_obj.token_hash != raw_refresh

    mock_audit.assert_awaited_once()
    assert mock_audit.call_args.kwargs["action"] == "AUTH_LOGIN_SUCCESS"
    assert mock_audit.call_args.kwargs["request_id"] == "req-login-1"
    db.commit.assert_awaited_once()


async def test_login_unknown_email_runs_dummy_verify_and_commits_audit() -> None:
    """Unknown email triggers dummy Argon2id check, audits INVALID_CREDENTIALS, and commits."""
    db = _make_mock_db([_scalar_result(None)])
    limiter = InMemoryRateLimiter()
    cfg = _test_settings()

    with (
        patch("app.modules.auth.service.verify_dummy_password") as mock_dummy,
        patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit,
    ):
        with pytest.raises(AuthenticationError) as exc_info:
            await AuthService.authenticate_user(
                db,
                LoginRequest(email="missing@example.com", password="SomePassword1!"),
                ip_address="10.0.0.5",
                request_id="bad\nreq-id",
                rate_limiter=limiter,
                settings=cfg,
            )

    assert exc_info.value.error_code == "AUTH_INVALID_CREDENTIALS"
    mock_dummy.assert_called_once_with("SomePassword1!")
    mock_audit.assert_awaited_once()
    assert mock_audit.call_args.kwargs["actor_role"] == AuditActorRole.ANONYMOUS
    assert mock_audit.call_args.kwargs["metadata"] == {
        "reason": AuthLoginFailedReason.INVALID_CREDENTIALS
    }
    assert mock_audit.call_args.kwargs["request_id"] is None
    db.commit.assert_awaited_once()


async def test_login_wrong_password_and_inactive_user() -> None:
    """Wrong password returns generic 401; inactive user returns 403; both commit audit."""
    user = _make_user(password="RealPass!123")
    db_wrong = _make_mock_db([_scalar_result(user)])
    limiter = InMemoryRateLimiter()
    cfg = _test_settings()

    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        with pytest.raises(AuthenticationError) as exc_wrong:
            await AuthService.authenticate_user(
                db_wrong,
                LoginRequest(email="admin@example.com", password="WrongPassword!"),
                rate_limiter=limiter,
                settings=cfg,
            )
    assert exc_wrong.value.error_code == "AUTH_INVALID_CREDENTIALS"
    assert mock_audit.call_args.kwargs["metadata"] == {
        "reason": AuthLoginFailedReason.INVALID_CREDENTIALS
    }
    db_wrong.commit.assert_awaited_once()

    inactive = _make_user(password="RealPass!123", is_active=False)
    db_inactive = _make_mock_db([_scalar_result(inactive)])
    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        with pytest.raises(AuthorizationError) as exc_inact:
            await AuthService.authenticate_user(
                db_inactive,
                LoginRequest(email="admin@example.com", password="RealPass!123"),
                rate_limiter=limiter,
                settings=cfg,
            )
    assert exc_inact.value.error_code == "AUTH_ACCOUNT_INACTIVE"
    assert mock_audit.call_args.kwargs["metadata"] == {
        "reason": AuthLoginFailedReason.ACCOUNT_INACTIVE
    }
    db_inactive.commit.assert_awaited_once()


async def test_login_all_three_rate_limit_policies_and_audit() -> None:
    """Combined (5), per-account (10), and per-IP (20) limits trigger 429 and audit."""
    cfg = _test_settings()
    limiter = InMemoryRateLimiter()

    # 1. Combined IP/account limit = 5
    for _ in range(5):
        db = _make_mock_db([_scalar_result(None)])
        with pytest.raises(AuthenticationError):
            await AuthService.authenticate_user(
                db,
                LoginRequest(email="target@example.com", password="bad"),
                ip_address="1.1.1.1",
                rate_limiter=limiter,
                settings=cfg,
            )

    db_limited = _make_mock_db()
    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        with pytest.raises(RateLimitExceededError):
            await AuthService.authenticate_user(
                db_limited,
                LoginRequest(email="target@example.com", password="bad"),
                ip_address="1.1.1.1",
                rate_limiter=limiter,
                settings=cfg,
            )
    assert mock_audit.call_args.kwargs["metadata"] == {"reason": AuthLoginFailedReason.RATE_LIMITED}
    db_limited.commit.assert_awaited_once()

    # 2. Per-account limit = 10 across distinct IPs
    for i in range(5):
        db = _make_mock_db([_scalar_result(None)])
        with pytest.raises(AuthenticationError):
            await AuthService.authenticate_user(
                db,
                LoginRequest(email="target@example.com", password="bad"),
                ip_address=f"2.2.2.{i}",
                rate_limiter=limiter,
                settings=cfg,
            )
    with pytest.raises(RateLimitExceededError):
        await AuthService.authenticate_user(
            _make_mock_db(),
            LoginRequest(email="target@example.com", password="bad"),
            ip_address="2.2.2.99",
            rate_limiter=limiter,
            settings=cfg,
        )

    # 3. Per-IP limit = 20 across distinct accounts
    ip_limiter = InMemoryRateLimiter()
    for i in range(20):
        db = _make_mock_db([_scalar_result(None)])
        with pytest.raises(AuthenticationError):
            await AuthService.authenticate_user(
                db,
                LoginRequest(email=f"u{i}@example.com", password="bad"),
                ip_address="9.9.9.9",
                rate_limiter=ip_limiter,
                settings=cfg,
            )
    with pytest.raises(RateLimitExceededError):
        await AuthService.authenticate_user(
            _make_mock_db(),
            LoginRequest(email="u99@example.com", password="bad"),
            ip_address="9.9.9.9",
            rate_limiter=ip_limiter,
            settings=cfg,
        )


async def test_login_audit_failure_prevents_authentication() -> None:
    """AuditService failure fails closed and does not commit."""
    user = _make_user(password="Correct!123")
    db = _make_mock_db([_scalar_result(user)])
    with patch(
        "app.modules.auth.service.AuditService.record_event",
        new=AsyncMock(side_effect=RuntimeError("audit write failed")),
    ):
        with pytest.raises(RuntimeError, match="audit write failed"):
            await AuthService.authenticate_user(
                db,
                LoginRequest(email="admin@example.com", password="Correct!123"),
                rate_limiter=InMemoryRateLimiter(),
                settings=_test_settings(),
            )
    db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# Refresh tests
# ---------------------------------------------------------------------------


async def test_refresh_valid_rotation_preserves_family_and_hashes_token() -> None:
    """Valid refresh revokes old row, preserves family_id, stores hash, and audits."""
    user = _make_user()
    family_id = uuid.uuid4()
    old_raw = "old-opaque-refresh-token"
    old_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token(old_raw),
        family_id=family_id,
        expires_at=datetime.now(UTC) + timedelta(days=5),
        revoked_at=None,
    )
    db = _make_mock_db([_scalar_result(old_row), _scalar_result(user)])

    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        resp, new_raw = await AuthService.refresh_session(
            db,
            old_raw,
            ip_address="127.0.0.1",
            request_id="req-ref-1",
            rate_limiter=InMemoryRateLimiter(),
            settings=_test_settings(),
        )

    assert resp.token_type == "bearer"
    assert old_row.revoked_at is not None
    assert new_raw != old_raw

    new_row = db.add.call_args.args[0]
    assert isinstance(new_row, RefreshToken)
    assert new_row.family_id == family_id
    assert new_row.token_hash == hash_refresh_token(new_raw)
    assert new_row.token_hash != new_raw
    assert mock_audit.call_args.kwargs["action"] == "AUTH_TOKEN_REFRESHED"
    assert mock_audit.call_args.kwargs["metadata"] == {"family_id": family_id}
    db.commit.assert_awaited_once()


async def test_refresh_missing_unknown_expired_and_inactive() -> None:
    """Missing, unknown, expired, and inactive-user refresh attempts fail appropriately."""
    cfg = _test_settings()
    limiter = InMemoryRateLimiter()

    with pytest.raises(AuthenticationError) as exc_missing:
        await AuthService.refresh_session(
            _make_mock_db(), None, rate_limiter=limiter, settings=cfg
        )
    assert exc_missing.value.error_code == "AUTH_MISSING_REFRESH_TOKEN"

    with pytest.raises(AuthenticationError) as exc_unknown:
        await AuthService.refresh_session(
            _make_mock_db([_scalar_result(None)]),
            "unknown-token",
            rate_limiter=limiter,
            settings=cfg,
        )
    assert exc_unknown.value.error_code == "AUTH_INVALID_REFRESH_TOKEN"

    expired_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        token_hash=hash_refresh_token("exp-tok"),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) - timedelta(seconds=5),
        revoked_at=None,
    )
    db_exp = _make_mock_db([_scalar_result(expired_row)])
    with pytest.raises(AuthenticationError) as exc_exp:
        await AuthService.refresh_session(
            db_exp, "exp-tok", rate_limiter=limiter, settings=cfg
        )
    assert exc_exp.value.error_code == "AUTH_REFRESH_EXPIRED"
    assert expired_row.revoked_at is not None
    db_exp.commit.assert_awaited_once()

    inactive_user = _make_user(is_active=False)
    active_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=inactive_user.id,
        token_hash=hash_refresh_token("inact-tok"),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        revoked_at=None,
    )
    db_inact = _make_mock_db([_scalar_result(active_row), _scalar_result(inactive_user), None])
    with pytest.raises(AuthorizationError) as exc_inact:
        await AuthService.refresh_session(
            db_inact, "inact-tok", rate_limiter=limiter, settings=cfg
        )
    assert exc_inact.value.error_code == "AUTH_ACCOUNT_INACTIVE"
    db_inact.commit.assert_awaited_once()


async def test_refresh_reuse_revokes_family_and_commits_before_raise() -> None:
    """Presenting a revoked token revokes its family, audits, and commits before raising."""
    user = _make_user()
    family_id = uuid.uuid4()
    revoked_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token("reused-tok"),
        family_id=family_id,
        expires_at=datetime.now(UTC) + timedelta(days=5),
        revoked_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    db = _make_mock_db([_scalar_result(revoked_row), MagicMock(), _scalar_result(user)])

    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        with pytest.raises(AuthenticationError) as exc_info:
            await AuthService.refresh_session(
                db,
                "reused-tok",
                rate_limiter=InMemoryRateLimiter(),
                settings=_test_settings(),
            )

    assert exc_info.value.error_code == "AUTH_TOKEN_REUSED"
    assert mock_audit.call_args.kwargs["action"] == "AUTH_REFRESH_REUSE_DETECTED"
    assert mock_audit.call_args.kwargs["metadata"] == {"family_id": family_id}
    db.commit.assert_awaited_once()


async def test_refresh_db_error_and_audit_failure_do_not_commit() -> None:
    """Unexpected DB errors and audit failures propagate without committing."""
    db_err = _make_mock_db()
    db_err.execute.side_effect = RuntimeError("db failure")
    with pytest.raises(RuntimeError, match="db failure"):
        await AuthService.refresh_session(
            db_err,
            "some-tok",
            rate_limiter=InMemoryRateLimiter(),
            settings=_test_settings(),
        )
    db_err.commit.assert_not_awaited()

    user = _make_user()
    row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token("good-tok"),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        revoked_at=None,
    )
    db_audit_err = _make_mock_db([_scalar_result(row), _scalar_result(user)])
    with patch(
        "app.modules.auth.service.AuditService.record_event",
        new=AsyncMock(side_effect=RuntimeError("audit failure")),
    ):
        with pytest.raises(RuntimeError, match="audit failure"):
            await AuthService.refresh_session(
                db_audit_err,
                "good-tok",
                rate_limiter=InMemoryRateLimiter(),
                settings=_test_settings(),
            )
    db_audit_err.commit.assert_not_awaited()


async def test_refresh_rate_limit_uses_refresh_ip_policy_and_client_ip_key() -> None:
    """Refresh checks REFRESH_IP_POLICY with normalized ip_key and aborts cleanly when limited."""
    user = _make_user()
    family_id = uuid.uuid4()
    raw_token = "valid-refresh-tok"

    # 1. Allowed path: verifies exact key + policy, token rotation, approved audit metadata, commit
    old_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token(raw_token),
        family_id=family_id,
        expires_at=datetime.now(UTC) + timedelta(days=5),
        revoked_at=None,
    )
    db_allowed = _make_mock_db([_scalar_result(old_row), _scalar_result(user)])
    spy_limiter = MagicMock()
    spy_limiter.check = AsyncMock(
        return_value=RateLimitResult(allowed=True, remaining=29, retry_after_seconds=0)
    )

    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        resp, new_raw = await AuthService.refresh_session(
            db_allowed,
            raw_token,
            ip_address="  203.0.113.10  ",
            request_id="req-rl-ok",
            rate_limiter=spy_limiter,
            settings=_test_settings(),
        )

    assert resp.token_type == "bearer"
    assert new_raw != raw_token
    spy_limiter.check.assert_awaited_once_with(
        ip_key("refresh", "203.0.113.10"),
        REFRESH_IP_POLICY,
    )
    mock_audit.assert_awaited_once()
    assert mock_audit.call_args.kwargs["action"] == "AUTH_TOKEN_REFRESHED"
    assert mock_audit.call_args.kwargs["metadata"] == {"family_id": family_id}
    db_allowed.add.assert_called_once()
    db_allowed.commit.assert_awaited_once()

    # 2. Rate-limited path: audits AUTH_REFRESH_RATE_LIMITED, flushes & commits before 429
    db_limited = _make_mock_db()
    call_order: list[str] = []
    orig_flush = db_limited.flush
    orig_commit = db_limited.commit

    async def _track_flush() -> None:
        call_order.append("flush")
        await orig_flush()

    async def _track_commit() -> None:
        call_order.append("commit")
        await orig_commit()

    db_limited.flush = AsyncMock(side_effect=_track_flush)
    db_limited.commit = AsyncMock(side_effect=_track_commit)

    limited_limiter = MagicMock()
    limited_limiter.check = AsyncMock(
        return_value=RateLimitResult(allowed=False, remaining=0, retry_after_seconds=42)
    )

    with pytest.raises(RateLimitExceededError) as exc_info:
        await AuthService.refresh_session(
            db_limited,
            raw_token,
            ip_address=" 2001:0db8::1 ",
            request_id="req-rl-blocked",
            rate_limiter=limited_limiter,
            settings=_test_settings(),
        )

    limited_limiter.check.assert_awaited_once_with(
        ip_key("refresh", "2001:db8::1"),
        REFRESH_IP_POLICY,
    )
    assert exc_info.value.status_code == 429
    assert exc_info.value.error_code == "RATE_LIMIT_EXCEEDED"
    assert exc_info.value.detail == "Too many requests. Please try again later."
    assert exc_info.value.headers == {"Retry-After": "42"}

    db_limited.execute.assert_not_awaited()
    db_limited.add.assert_called_once()
    audit_entry = db_limited.add.call_args.args[0]
    assert isinstance(audit_entry, AuditLog)
    assert audit_entry.action == "AUTH_REFRESH_RATE_LIMITED"
    assert audit_entry.entity_type == "auth"
    assert audit_entry.actor_role == AuditActorRole.SYSTEM.value
    assert audit_entry.actor_id is None
    assert audit_entry.ip_address == "2001:db8::1"
    assert audit_entry.metadata_ == {
        "retry_after_seconds": 42,
        "request_id": "req-rl-blocked",
    }
    assert call_order == ["flush", "commit"]


async def test_refresh_rate_limit_audit_failure_propagates_without_returning_429() -> None:
    """Audit failure during refresh rate-limit propagates without committing or returning 429."""
    db = _make_mock_db()
    db.flush.side_effect = RuntimeError("audit flush failed")
    limited_limiter = MagicMock()
    limited_limiter.check = AsyncMock(
        return_value=RateLimitResult(allowed=False, remaining=0, retry_after_seconds=15)
    )

    with pytest.raises(RuntimeError, match="audit flush failed"):
        await AuthService.refresh_session(
            db,
            "some-refresh-token",
            ip_address="not-a-valid-ip",
            request_id="req-rl-err",
            rate_limiter=limited_limiter,
            settings=_test_settings(),
        )

    limited_limiter.check.assert_awaited_once_with(
        ip_key("refresh", "unknown"),
        REFRESH_IP_POLICY,
    )
    db.execute.assert_not_awaited()
    db.commit.assert_not_awaited()


async def test_refresh_ip_policy_enforces_limit_per_ip_with_in_memory_limiter() -> None:
    """InMemoryRateLimiter enforces REFRESH_IP_POLICY (30/900s) per IP without cross-IP bleed."""
    cfg = _test_settings()
    limiter = InMemoryRateLimiter()
    user = _make_user()

    for _ in range(REFRESH_IP_POLICY.limit):
        row = RefreshToken(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=hash_refresh_token("tok"),
            family_id=uuid.uuid4(),
            expires_at=datetime.now(UTC) + timedelta(days=5),
            revoked_at=None,
        )
        db = _make_mock_db([_scalar_result(row), _scalar_result(user)])
        with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()):
            await AuthService.refresh_session(
                db,
                "tok",
                ip_address="198.51.100.1",
                rate_limiter=limiter,
                settings=cfg,
            )

    # 31st request from same IP records audit, commits, and is rate-limited before touching tokens
    db_blocked = _make_mock_db()
    with pytest.raises(RateLimitExceededError) as exc_info:
        await AuthService.refresh_session(
            db_blocked,
            "tok",
            ip_address="198.51.100.1",
            rate_limiter=limiter,
            settings=cfg,
        )

    assert exc_info.value.status_code == 429
    assert exc_info.value.error_code == "RATE_LIMIT_EXCEEDED"
    assert exc_info.value.headers is not None
    retry_after = int(exc_info.value.headers["Retry-After"])
    assert retry_after >= 1
    db_blocked.execute.assert_not_awaited()
    db_blocked.add.assert_called_once()
    blocked_audit = db_blocked.add.call_args.args[0]
    assert isinstance(blocked_audit, AuditLog)
    assert blocked_audit.action == "AUTH_REFRESH_RATE_LIMITED"
    assert blocked_audit.actor_role == AuditActorRole.SYSTEM.value
    assert blocked_audit.actor_id is None
    assert blocked_audit.ip_address == "198.51.100.1"
    assert blocked_audit.metadata_ == {"retry_after_seconds": retry_after}
    db_blocked.flush.assert_awaited_once()
    db_blocked.commit.assert_awaited_once()

    # Distinct IP still succeeds under REFRESH_IP_POLICY
    other_family = uuid.uuid4()
    other_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token("tok-other"),
        family_id=other_family,
        expires_at=datetime.now(UTC) + timedelta(days=5),
        revoked_at=None,
    )
    db_other = _make_mock_db([_scalar_result(other_row), _scalar_result(user)])
    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        resp, _ = await AuthService.refresh_session(
            db_other,
            "tok-other",
            ip_address="198.51.100.2",
            rate_limiter=limiter,
            settings=cfg,
        )
    assert resp.token_type == "bearer"
    mock_audit.assert_awaited_once()
    assert mock_audit.call_args.kwargs["metadata"] == {"family_id": other_family}
    db_other.commit.assert_awaited_once()


# ---------------------------------------------------------------------------
# Logout tests
# ---------------------------------------------------------------------------


async def test_logout_valid_missing_unknown_and_deleted_user() -> None:
    """Logout revokes only the presented token's family and handles edge cases idempotently."""
    # Missing & unknown
    db_missing = _make_mock_db()
    resp_missing = await AuthService.logout_session(db_missing, None)
    assert resp_missing.detail == "Logged out successfully"
    db_missing.commit.assert_not_awaited()

    db_unknown = _make_mock_db([_scalar_result(None)])
    resp_unknown = await AuthService.logout_session(db_unknown, "unknown-tok")
    assert resp_unknown.detail == "Logged out successfully"
    db_unknown.commit.assert_not_awaited()

    # Valid with existing user
    user = _make_user(role=UserRole.STAFF)
    family_id = uuid.uuid4()
    tok = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token("valid-logout"),
        family_id=family_id,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db_valid = _make_mock_db([_scalar_result(tok), MagicMock(), _scalar_result(user)])
    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        resp_valid = await AuthService.logout_session(db_valid, "valid-logout")
    assert resp_valid.detail == "Logged out successfully"
    assert mock_audit.call_args.kwargs["action"] == "AUTH_LOGOUT"
    assert mock_audit.call_args.kwargs["actor_id"] == user.id
    assert mock_audit.call_args.kwargs["actor_role"] == UserRole.STAFF.value
    assert mock_audit.call_args.kwargs["entity_id"] == family_id
    db_valid.commit.assert_awaited_once()

    # Deleted user falls back to SYSTEM actor
    db_deleted = _make_mock_db([_scalar_result(tok), MagicMock(), _scalar_result(None)])
    with patch("app.modules.auth.service.AuditService.record_event", new=AsyncMock()) as mock_audit:
        await AuthService.logout_session(db_deleted, "valid-logout")
    assert mock_audit.call_args.kwargs["actor_role"] == AuditActorRole.SYSTEM
    assert mock_audit.call_args.kwargs["actor_id"] is None
    db_deleted.commit.assert_awaited_once()


async def test_logout_audit_failure_does_not_commit() -> None:
    """Audit failure during logout prevents commit."""
    tok = RefreshToken(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        token_hash=hash_refresh_token("tok"),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db = _make_mock_db([_scalar_result(tok), MagicMock(), _scalar_result(None)])
    with patch(
        "app.modules.auth.service.AuditService.record_event",
        new=AsyncMock(side_effect=RuntimeError("audit boom")),
    ):
        with pytest.raises(RuntimeError, match="audit boom"):
            await AuthService.logout_session(db, "tok")
    db.commit.assert_not_awaited()
