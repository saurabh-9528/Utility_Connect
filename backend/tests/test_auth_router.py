"""API tests for the FastAPI authentication router (`/api/v1/auth/*`)."""

import logging
import secrets
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    RateLimitExceededError,
    register_exception_handlers,
)
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.core.security import create_access_token, hash_password
from app.modules.auth.models import User, UserRole
from app.modules.auth.router import REFRESH_COOKIE_NAME, REFRESH_COOKIE_PATH, router
from app.modules.auth.schemas import (
    AuthenticatedUserResponse,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)


def _test_settings(
    *,
    cookie_secure: bool = True,
    cookie_samesite: str = "lax",
    cors_origins: list[str] | None = None,
) -> Settings:
    return Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secrets.token_urlsafe(32),
        ACCESS_TOKEN_EXPIRE_MINUTES=15,
        REFRESH_TOKEN_EXPIRE_DAYS=7,
        COOKIE_SECURE=cookie_secure,
        COOKIE_SAMESITE=cookie_samesite,
        CORS_ORIGINS=cors_origins if cors_origins is not None else ["https://app.example.com"],
    )


def _make_user(*, role: UserRole = UserRole.ADMIN, is_active: bool = True) -> User:
    now = datetime.now(UTC)
    return User(
        id=uuid.uuid4(),
        email="admin@example.com",
        password_hash=hash_password("ValidPass!123"),
        full_name="Admin User",
        role=role.value,
        is_active=is_active,
        created_at=now,
        updated_at=now,
    )


def _make_mock_db(user: User | None = None) -> AsyncMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = user
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


def _build_router_app(db: AsyncMock, cfg: Settings) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(router, prefix="/api/v1")
    limiter = InMemoryRateLimiter()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    return app


def _find_refresh_set_cookie(headers: object) -> str:
    set_cookies = headers.get_list("set-cookie")  # type: ignore[attr-defined]
    matches = [c for c in set_cookies if c.startswith(f"{REFRESH_COOKIE_NAME}=")]
    assert len(matches) == 1
    return matches[0]


# ---------------------------------------------------------------------------
# Login endpoint tests
# ---------------------------------------------------------------------------


async def test_login_success_sets_http_only_cookie_and_omits_refresh_from_json(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Valid login returns 200, sets HttpOnly refresh cookie, and hides raw secrets."""
    cfg = _test_settings(cookie_secure=True, cookie_samesite="lax")
    user = _make_user()
    db = _make_mock_db()
    app = _build_router_app(db, cfg)
    raw_refresh = "opaque-refresh-secret-value"
    login_resp = LoginResponse(
        access_token="jwt-access-tok",
        expires_in=900,
        user=AuthenticatedUserResponse.model_validate(user),
    )

    with (
        caplog.at_level(logging.DEBUG),
        patch(
            "app.modules.auth.router.AuthService.authenticate_user",
            new=AsyncMock(return_value=(login_resp, raw_refresh)),
        ) as mock_auth,
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("198.51.100.42", 12345)),
            base_url="http://test",
        ) as client:
            resp = await client.post(
                "/api/v1/auth/login",
                json={"email": "admin@example.com", "password": "MySecretPassword!1"},
                headers={
                    "X-Forwarded-For": "10.9.9.9",
                    "X-Real-IP": "10.8.8.8",
                    "X-Request-ID": "req-login-1",
                },
            )

    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] == "jwt-access-tok"
    assert body["token_type"] == "bearer"
    assert "refresh_token" not in body
    assert raw_refresh not in resp.text
    assert "MySecretPassword!1" not in resp.text
    assert raw_refresh not in caplog.text
    assert "MySecretPassword!1" not in caplog.text

    cookie_hdr = _find_refresh_set_cookie(resp.headers)
    lowered = cookie_hdr.lower()
    assert f"{REFRESH_COOKIE_NAME}={raw_refresh}" in cookie_hdr
    assert f"path={REFRESH_COOKIE_PATH}".lower() in lowered
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=lax" in lowered
    assert "max-age=604800" in lowered
    assert "domain=" not in lowered

    # Direct peer IP used; forwarded headers ignored
    assert mock_auth.call_args.kwargs["ip_address"] == "198.51.100.42"
    assert mock_auth.call_args.kwargs["request_id"] == "req-login-1"
    db.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("exc", "expected_status", "expected_code", "expected_header"),
    [
        (
            AuthenticationError("Invalid email or password.", "AUTH_INVALID_CREDENTIALS"),
            401,
            "AUTH_INVALID_CREDENTIALS",
            ("www-authenticate", "Bearer"),
        ),
        (
            AuthorizationError("Account is inactive.", "AUTH_ACCOUNT_INACTIVE"),
            403,
            "AUTH_ACCOUNT_INACTIVE",
            None,
        ),
        (
            RateLimitExceededError(retry_after_seconds=37),
            429,
            "RATE_LIMIT_EXCEEDED",
            ("retry-after", "37"),
        ),
    ],
)
async def test_login_errors_preserve_envelope_and_do_not_set_cookie(
    exc: Exception,
    expected_status: int,
    expected_code: str,
    expected_header: tuple[str, str] | None,
) -> None:
    """Login 401/403/429 errors preserve standard envelope/headers and emit no refresh cookie."""
    app = _build_router_app(_make_mock_db(), _test_settings())
    with patch(
        "app.modules.auth.router.AuthService.authenticate_user",
        new=AsyncMock(side_effect=exc),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/auth/login",
                json={"email": "admin@example.com", "password": "bad"},
            )

    assert resp.status_code == expected_status
    assert resp.json()["error_code"] == expected_code
    assert "set-cookie" not in resp.headers
    if expected_header is not None:
        assert resp.headers.get(expected_header[0]) == expected_header[1]


# ---------------------------------------------------------------------------
# Refresh endpoint tests
# ---------------------------------------------------------------------------


async def test_refresh_success_rotates_cookie_and_omits_refresh_from_json() -> None:
    """Valid refresh passes cookie token to service, rotates cookie, and hides token in JSON."""
    cfg = _test_settings(cookie_secure=False, cookie_samesite="strict")
    app = _build_router_app(_make_mock_db(), cfg)
    new_raw = "rotated-refresh-token"
    refresh_resp = RefreshResponse(access_token="new-access-jwt", expires_in=900)

    with patch(
        "app.modules.auth.router.AuthService.refresh_session",
        new=AsyncMock(return_value=(refresh_resp, new_raw)),
    ) as mock_refresh:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("203.0.113.9", 5000)),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: "old-refresh-token"},
        ) as client:
            resp = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "https://app.example.com", "X-Request-ID": "req-ref-1"},
            )

    assert resp.status_code == 200
    assert resp.json() == {
        "access_token": "new-access-jwt",
        "token_type": "bearer",
        "expires_in": 900,
    }
    assert new_raw not in resp.text
    assert mock_refresh.call_args.args[1] == "old-refresh-token"
    assert mock_refresh.call_args.kwargs["ip_address"] == "203.0.113.9"

    cookie_hdr = _find_refresh_set_cookie(resp.headers)
    lowered = cookie_hdr.lower()
    assert f"{REFRESH_COOKIE_NAME}={new_raw}" in cookie_hdr
    assert f"path={REFRESH_COOKIE_PATH}".lower() in lowered
    assert "httponly" in lowered
    assert "samesite=strict" in lowered
    assert "secure" not in lowered


@pytest.mark.parametrize(
    ("exc", "expected_status", "expected_code"),
    [
        (
            AuthenticationError("Missing refresh token.", "AUTH_MISSING_REFRESH_TOKEN"),
            401,
            "AUTH_MISSING_REFRESH_TOKEN",
        ),
        (
            AuthenticationError("Invalid refresh token.", "AUTH_INVALID_REFRESH_TOKEN"),
            401,
            "AUTH_INVALID_REFRESH_TOKEN",
        ),
        (
            AuthenticationError("Refresh token has expired.", "AUTH_REFRESH_EXPIRED"),
            401,
            "AUTH_REFRESH_EXPIRED",
        ),
        (
            AuthenticationError("Refresh token reuse detected.", "AUTH_TOKEN_REUSED"),
            401,
            "AUTH_TOKEN_REUSED",
        ),
        (
            AuthorizationError("Account is inactive.", "AUTH_ACCOUNT_INACTIVE"),
            403,
            "AUTH_ACCOUNT_INACTIVE",
        ),
    ],
)
async def test_refresh_auth_errors_clear_cookie_with_matching_attributes(
    exc: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    """Missing/invalid/expired/reused/inactive refresh errors preserve envelope and clear cookie."""
    cfg = _test_settings(cookie_secure=True, cookie_samesite="lax")
    app = _build_router_app(_make_mock_db(), cfg)

    with patch(
        "app.modules.auth.router.AuthService.refresh_session",
        new=AsyncMock(side_effect=exc),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: "stale-tok"},
        ) as client:
            resp = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "https://app.example.com"},
            )

    assert resp.status_code == expected_status
    assert resp.json() == {"detail": str(exc), "error_code": expected_code}
    if expected_status == 401:
        assert resp.headers.get("www-authenticate") == "Bearer"

    cookie_hdr = _find_refresh_set_cookie(resp.headers)
    lowered = cookie_hdr.lower()
    assert f'{REFRESH_COOKIE_NAME}=""' in cookie_hdr or f"{REFRESH_COOKIE_NAME}=;" in cookie_hdr
    assert f"path={REFRESH_COOKIE_PATH}".lower() in lowered
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=lax" in lowered
    assert "max-age=0" in lowered


async def test_refresh_csrf_rate_limit_and_unexpected_errors_preserve_cookie() -> None:
    """CSRF 403, rate-limit 429, and unexpected 500 errors must NOT clear the refresh cookie."""
    app = _build_router_app(_make_mock_db(), _test_settings())

    # 1. CSRF rejection (missing Origin/Referer)
    with patch("app.modules.auth.router.AuthService.refresh_session", new=AsyncMock()) as mock_ref:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: "valid-tok"},
        ) as client:
            r_csrf = await client.post("/api/v1/auth/refresh")
    assert r_csrf.status_code == 403
    assert r_csrf.json()["error_code"] == "AUTH_CSRF_ORIGIN_MISSING"
    assert "set-cookie" not in r_csrf.headers
    mock_ref.assert_not_awaited()

    # 2. Rate-limit rejection (429)
    with patch(
        "app.modules.auth.router.AuthService.refresh_session",
        new=AsyncMock(side_effect=RateLimitExceededError(retry_after_seconds=25)),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: "valid-tok"},
        ) as client:
            r_rl = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "https://app.example.com"},
            )
    assert r_rl.status_code == 429
    assert r_rl.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert r_rl.headers.get("retry-after") == "25"
    assert "set-cookie" not in r_rl.headers

    # 3. Unexpected server error (500)
    with patch(
        "app.modules.auth.router.AuthService.refresh_session",
        new=AsyncMock(side_effect=RuntimeError("unexpected db crash")),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: "valid-tok"},
        ) as client:
            r_500 = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "https://app.example.com"},
            )
    assert r_500.status_code == 500
    assert r_500.json()["error_code"] == "INTERNAL_SERVER_ERROR"
    assert "unexpected db crash" not in r_500.text
    assert "set-cookie" not in r_500.headers


# ---------------------------------------------------------------------------
# Logout endpoint tests
# ---------------------------------------------------------------------------


async def test_logout_valid_missing_and_csrf_rejected() -> None:
    """Logout clears cookie for valid/missing cookies; CSRF 403 preserves cookie."""
    app = _build_router_app(_make_mock_db(), _test_settings())

    with patch(
        "app.modules.auth.router.AuthService.logout_session",
        new=AsyncMock(return_value=LogoutResponse()),
    ) as mock_logout:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: "tok-1"},
        ) as c_with_cookie:
            r_valid = await c_with_cookie.post(
                "/api/v1/auth/logout",
                headers={"Origin": "https://app.example.com"},
            )
            r_csrf = await c_with_cookie.post("/api/v1/auth/logout")

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_missing = await client.post(
                "/api/v1/auth/logout",
                headers={"Origin": "https://app.example.com"},
            )

    assert r_valid.status_code == 200
    assert r_valid.json() == {"detail": "Logged out successfully"}
    assert "max-age=0" in _find_refresh_set_cookie(r_valid.headers).lower()

    assert r_missing.status_code == 200
    assert r_missing.json() == {"detail": "Logged out successfully"}
    assert "max-age=0" in _find_refresh_set_cookie(r_missing.headers).lower()

    assert mock_logout.await_count == 2
    assert r_csrf.status_code == 403
    assert "set-cookie" not in r_csrf.headers


# ---------------------------------------------------------------------------
# /me endpoint tests
# ---------------------------------------------------------------------------


async def test_me_requires_bearer_only_and_returns_safe_user_schema(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """GET /me succeeds with Bearer JWT without CSRF headers and returns safe user fields."""
    cfg = _test_settings()
    user = _make_user(role=UserRole.STAFF)
    db = _make_mock_db(user)
    app = _build_router_app(db, cfg)
    token = create_access_token(user.id, user.role, settings=cfg)

    with caplog.at_level(logging.DEBUG):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_ok = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
            r_unauth = await client.get("/api/v1/auth/me")
            r_bad = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer bad"})

    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["id"] == str(user.id)
    assert body["email"] == user.email
    assert body["role"] == "STAFF"
    assert "password_hash" not in body
    assert token not in caplog.text

    assert r_unauth.status_code == 401
    assert r_unauth.headers.get("www-authenticate") == "Bearer"
    assert r_unauth.json()["error_code"] == "AUTH_MISSING_TOKEN"

    assert r_bad.status_code == 401
    assert r_bad.headers.get("www-authenticate") == "Bearer"
    assert r_bad.json()["error_code"] == "AUTH_INVALID_TOKEN"
