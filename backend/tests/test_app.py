"""Tests for FastAPI application factory, router wiring, CORS, and exception handlers."""

import logging
import secrets
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import ROOT_ENV_FILE, Settings, get_settings
from app.core.database import get_db
from app.core.rate_limit import (
    LOGIN_COMBINED_POLICY,
    REFRESH_IP_POLICY,
    InMemoryRateLimiter,
    get_rate_limiter,
)
from app.core.security import create_access_token, hash_password
from app.modules.audit.models import AuditLog
from app.modules.auth.models import RefreshToken, User, UserRole
from app.modules.auth.router import REFRESH_COOKIE_NAME


def _import_create_app(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    get_settings.cache_clear()
    try:
        from app.main import create_app

        return create_app
    finally:
        get_settings.cache_clear()


def _test_settings(*, cors_origins: list[str] | None = None) -> Settings:
    return Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secrets.token_urlsafe(32),
        CORS_ORIGINS=cors_origins if cors_origins is not None else ["http://localhost:5173"],
    )


async def test_create_app_wires_health_and_auth_routes_without_duplicate_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """create_app() accepts explicit Settings and mounts /health + /api/v1/auth/* cleanly."""
    create_app = _import_create_app(monkeypatch)
    application = create_app(_test_settings())

    route_methods: dict[str, set[str]] = {}
    for route in application.routes:
        if isinstance(route, APIRoute):
            route_methods.setdefault(route.path, set()).update(route.methods)

    assert "GET" in route_methods["/api/v1/health"]
    assert "POST" in route_methods["/api/v1/auth/login"]
    assert "POST" in route_methods["/api/v1/auth/refresh"]
    assert "POST" in route_methods["/api/v1/auth/logout"]
    assert "GET" in route_methods["/api/v1/auth/me"]
    assert not any(path.startswith("/api/v1/api/v1") for path in route_methods)

    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        health_resp = await client.get("/api/v1/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"status": "ok"}

        # Global exception handler active on mounted auth routes
        me_resp = await client.get("/api/v1/auth/me")
        assert me_resp.status_code == 401
        assert me_resp.json()["error_code"] == "AUTH_MISSING_TOKEN"
        assert me_resp.headers.get("www-authenticate") == "Bearer"


async def test_app_cors_allows_configured_origin_and_rejects_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CORSMiddleware authorizes configured origins with credentials and rejects others."""
    create_app = _import_create_app(monkeypatch)
    application = create_app(_test_settings(cors_origins=["https://dashboard.example.com"]))

    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        preflight_ok = await client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "https://dashboard.example.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type, X-Request-ID",
            },
        )
        assert preflight_ok.status_code == 200
        assert (
            preflight_ok.headers.get("access-control-allow-origin")
            == "https://dashboard.example.com"
        )
        assert preflight_ok.headers.get("access-control-allow-credentials") == "true"
        allowed_hdrs = {
            h.strip().lower()
            for h in preflight_ok.headers.get("access-control-allow-headers", "").split(",")
        }
        assert {"authorization", "content-type", "x-request-id"}.issubset(allowed_hdrs)

        preflight_bad = await client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in preflight_bad.headers


def test_create_app_rejects_wildcard_only_cors_and_weak_jwt_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """create_app() rejects wildcard-only CORS and fails fast on weak/placeholder JWT_SECRET."""
    create_app = _import_create_app(monkeypatch)
    with pytest.raises(ValueError, match="non-wildcard"):
        create_app(_test_settings(cors_origins=["*"]))

    env_before = ROOT_ENV_FILE.read_text(encoding="utf-8") if ROOT_ENV_FILE.is_file() else None
    monkeypatch.setenv("JWT_SECRET", "CHANGE_ME_WEAK_SECRET")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValidationError):
            create_app()
    finally:
        get_settings.cache_clear()

    if env_before is not None:
        assert ROOT_ENV_FILE.read_text(encoding="utf-8") == env_before


def _make_mock_db(scalar_value: object = None) -> AsyncMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = scalar_value
    db = AsyncMock(spec=AsyncSession)
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(return_value=result)
    return db


def _make_user(*, role: UserRole = UserRole.ADMIN, is_active: bool = True) -> User:
    now = datetime.now(UTC)
    return User(
        id=uuid.uuid4(),
        email="user@example.com",
        password_hash=hash_password("ValidPass!123"),
        full_name="Test User",
        role=role.value,
        is_active=is_active,
        created_at=now,
        updated_at=now,
    )


async def test_login_validation_envelope_redacts_password_and_skips_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid email or missing password returns 422 envelope without echoing password or DB."""
    create_app = _import_create_app(monkeypatch)
    cfg = _test_settings()
    application = create_app(cfg)
    db = _make_mock_db()
    application.dependency_overrides[get_db] = lambda: db
    application.dependency_overrides[get_settings] = lambda: cfg
    secret_pw = "MySecretPassword!123"

    try:
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            r_bad_email = await client.post(
                "/api/v1/auth/login",
                json={"email": "not-an-email", "password": secret_pw},
            )
            r_missing_pw = await client.post(
                "/api/v1/auth/login",
                json={"email": "user@example.com"},
            )
    finally:
        application.dependency_overrides.clear()

    for resp in (r_bad_email, r_missing_pw):
        assert resp.status_code == 422
        body = resp.json()
        assert body["detail"] == "Request validation failed"
        assert body["error_code"] == "VALIDATION_ERROR"
        assert len(body["errors"]) == 1
        assert "input" not in body["errors"][0]
        assert secret_pw not in resp.text

    db.execute.assert_not_awaited()
    db.add.assert_not_called()
    db.commit.assert_not_awaited()


async def test_me_database_backed_deleted_inactive_and_authoritative_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /me uses real get_current_user against mocked AsyncSession for status and DB role."""
    create_app = _import_create_app(monkeypatch)
    cfg = _test_settings()
    application = create_app(cfg)

    staff_user = _make_user(role=UserRole.STAFF, is_active=True)
    inactive_user = _make_user(role=UserRole.ADMIN, is_active=False)
    stale_admin_tok = create_access_token(staff_user.id, UserRole.ADMIN.value, settings=cfg)
    inactive_tok = create_access_token(inactive_user.id, UserRole.ADMIN.value, settings=cfg)
    deleted_tok = create_access_token(uuid.uuid4(), UserRole.ADMIN.value, settings=cfg)

    current_db = _make_mock_db(None)
    application.dependency_overrides[get_db] = lambda: current_db
    application.dependency_overrides[get_settings] = lambda: cfg

    try:
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            # 1. Deleted user -> 401
            r_deleted = await client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {deleted_tok}"}
            )
            assert r_deleted.status_code == 401
            assert r_deleted.json()["error_code"] == "AUTH_INVALID_TOKEN"
            assert r_deleted.headers.get("www-authenticate") == "Bearer"

            # 2. Inactive user -> 403 AUTH_ACCOUNT_INACTIVE
            current_db = _make_mock_db(inactive_user)
            r_inactive = await client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {inactive_tok}"}
            )
            assert r_inactive.status_code == 403
            assert r_inactive.json()["error_code"] == "AUTH_ACCOUNT_INACTIVE"

            # 3. Valid user: DB role (STAFF) overrides JWT role (ADMIN)
            current_db = _make_mock_db(staff_user)
            r_valid = await client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {stale_admin_tok}"}
            )
            assert r_valid.status_code == 200
            body = r_valid.json()
            assert body["id"] == str(staff_user.id)
            assert body["role"] == "STAFF"
            assert "password_hash" not in body
    finally:
        application.dependency_overrides.clear()


async def test_full_login_rate_limit_api_path(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Full /login API -> AuthService -> InMemoryRateLimiter -> AuditService path returns 429."""
    create_app = _import_create_app(monkeypatch)
    cfg = _test_settings()
    application = create_app(cfg)
    limiter = InMemoryRateLimiter()
    current_db = _make_mock_db(None)
    attempt_pw = "WrongSecretPassword!9"

    application.dependency_overrides[get_db] = lambda: current_db
    application.dependency_overrides[get_settings] = lambda: cfg
    application.dependency_overrides[get_rate_limiter] = lambda: limiter

    try:
        with caplog.at_level(logging.DEBUG):
            async with AsyncClient(
                transport=ASGITransport(app=application, client=("198.51.100.10", 5000)),
                base_url="http://test",
            ) as client:
                for _ in range(LOGIN_COMBINED_POLICY.limit):
                    r_fail = await client.post(
                        "/api/v1/auth/login",
                        json={"email": "target@example.com", "password": attempt_pw},
                    )
                    assert r_fail.status_code == 401

                current_db = _make_mock_db(None)
                r_limited = await client.post(
                    "/api/v1/auth/login",
                    json={"email": "target@example.com", "password": attempt_pw},
                )
    finally:
        application.dependency_overrides.clear()

    assert r_limited.status_code == 429
    assert r_limited.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert int(r_limited.headers["retry-after"]) >= 1
    assert "set-cookie" not in r_limited.headers
    assert attempt_pw not in r_limited.text
    assert attempt_pw not in caplog.text

    current_db.add.assert_called_once()
    audit_entry = current_db.add.call_args.args[0]
    assert isinstance(audit_entry, AuditLog)
    assert not isinstance(audit_entry, RefreshToken)
    assert audit_entry.action == "AUTH_LOGIN_FAILED"
    assert audit_entry.metadata_ == {"reason": "rate_limited"}
    current_db.flush.assert_awaited_once()
    current_db.commit.assert_awaited_once()


async def test_full_refresh_rate_limit_api_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Full /refresh API -> AuthService -> InMemoryRateLimiter -> AuditService path returns 429."""
    create_app = _import_create_app(monkeypatch)
    cfg = _test_settings(cors_origins=["https://app.example.com"])
    application = create_app(cfg)
    limiter = InMemoryRateLimiter()
    current_db = _make_mock_db(None)

    application.dependency_overrides[get_db] = lambda: current_db
    application.dependency_overrides[get_settings] = lambda: cfg
    application.dependency_overrides[get_rate_limiter] = lambda: limiter

    try:
        async with AsyncClient(
            transport=ASGITransport(app=application, client=("198.51.100.20", 6000)),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: "valid-existing-tok"},
        ) as client:
            for _ in range(REFRESH_IP_POLICY.limit):
                r_unauth = await client.post(
                    "/api/v1/auth/refresh",
                    headers={"Origin": "https://app.example.com"},
                )
                assert r_unauth.status_code == 401

            current_db = _make_mock_db(None)
            r_limited = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "https://app.example.com"},
            )
    finally:
        application.dependency_overrides.clear()

    assert r_limited.status_code == 429
    assert r_limited.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    retry_after = int(r_limited.headers["retry-after"])
    assert retry_after >= 1
    assert "set-cookie" not in r_limited.headers

    current_db.execute.assert_not_awaited()
    current_db.add.assert_called_once()
    audit_entry = current_db.add.call_args.args[0]
    assert isinstance(audit_entry, AuditLog)
    assert audit_entry.action == "AUTH_REFRESH_RATE_LIMITED"
    assert audit_entry.actor_role == "SYSTEM"
    assert audit_entry.actor_id is None
    assert audit_entry.metadata_ == {"retry_after_seconds": retry_after}
    current_db.flush.assert_awaited_once()
    current_db.commit.assert_awaited_once()
