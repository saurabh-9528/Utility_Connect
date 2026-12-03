"""Unit tests for FastAPI authentication dependencies, RBAC, and CSRF origin validation."""

import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import register_exception_handlers
from app.core.security import create_access_token, generate_refresh_token, hash_password
from app.modules.auth.dependencies import get_current_user, require_roles, verify_csrf_origin
from app.modules.auth.models import User, UserRole


def _test_settings(*, cors_origins: list[str] | None = None) -> Settings:
    return Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secrets.token_urlsafe(32),
        ACCESS_TOKEN_EXPIRE_MINUTES=15,
        REFRESH_TOKEN_EXPIRE_DAYS=7,
        CORS_ORIGINS=cors_origins if cors_origins is not None else ["https://app.example.com"],
    )


def _make_user(
    *,
    user_id: uuid.UUID | None = None,
    email: str = "user@example.com",
    role: UserRole = UserRole.ADMIN,
    is_active: bool = True,
) -> User:
    now = datetime.now(UTC)
    return User(
        id=user_id or uuid.uuid4(),
        email=email,
        password_hash=hash_password("ValidPass!123"),
        full_name="Test User",
        role=role.value,
        is_active=is_active,
        created_at=now,
        updated_at=now,
    )


def _make_mock_db(user: User | None) -> AsyncMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = user
    db = AsyncMock(spec=AsyncSession)
    db.execute = AsyncMock(return_value=result)
    return db


def _build_test_app(db: AsyncMock, cfg: Settings) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg

    @app.get("/me")
    async def me(user: Annotated[User, Depends(get_current_user)]) -> dict[str, str]:
        return {"id": str(user.id), "role": user.role}

    @app.get("/admin-only")
    async def admin_only(
        user: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    ) -> dict[str, str]:
        return {"role": user.role}

    @app.get("/staff-only")
    async def staff_only(
        user: Annotated[User, Depends(require_roles(UserRole.STAFF))],
    ) -> dict[str, str]:
        return {"role": user.role}

    @app.post("/shared")
    async def shared(
        user: Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))],
    ) -> dict[str, str]:
        return {"role": user.role}

    @app.post("/csrf-protected", dependencies=[Depends(verify_csrf_origin)])
    async def csrf_protected() -> dict[str, bool]:
        return {"ok": True}

    return app


# ---------------------------------------------------------------------------
# Bearer Authentication Tests
# ---------------------------------------------------------------------------


async def test_auth_missing_and_non_bearer_scheme() -> None:
    """Missing Authorization header and non-Bearer scheme return 401 with WWW-Authenticate."""
    app = _build_test_app(_make_mock_db(None), _test_settings())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_missing = await client.get("/me")
        r_basic = await client.get("/me", headers={"Authorization": "Basic dXNlcjpwYXNz"})

    for resp in (r_missing, r_basic):
        assert resp.status_code == 401
        assert resp.headers.get("www-authenticate") == "Bearer"
        assert resp.json()["error_code"] == "AUTH_MISSING_TOKEN"


async def test_auth_malformed_expired_and_refresh_tokens_rejected() -> None:
    """Malformed, expired, opaque refresh, and type=refresh JWTs return 401 without leaks."""
    cfg = _test_settings()
    app = _build_test_app(_make_mock_db(_make_user()), cfg)
    uid = uuid.uuid4()

    expired_tok = create_access_token(
        uid, UserRole.ADMIN.value, settings=cfg, expires_delta=timedelta(minutes=-5)
    )
    opaque_refresh = generate_refresh_token()
    now = datetime.now(UTC)
    refresh_jwt = jwt.encode(
        {
            "sub": str(uid),
            "role": UserRole.ADMIN.value,
            "type": "refresh",
            "jti": str(uuid.uuid4()),
            "iss": cfg.jwt_issuer,
            "aud": cfg.jwt_audience,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        cfg.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_malformed = await client.get("/me", headers={"Authorization": "Bearer not.a.jwt"})
        r_expired = await client.get("/me", headers={"Authorization": f"Bearer {expired_tok}"})
        r_opaque = await client.get("/me", headers={"Authorization": f"Bearer {opaque_refresh}"})
        r_refresh_jwt = await client.get("/me", headers={"Authorization": f"Bearer {refresh_jwt}"})

    assert r_malformed.status_code == 401
    assert r_malformed.json()["error_code"] == "AUTH_INVALID_TOKEN"
    assert r_expired.status_code == 401
    assert r_expired.json()["error_code"] == "AUTH_TOKEN_EXPIRED"
    assert r_opaque.status_code == 401
    assert r_opaque.json()["error_code"] == "AUTH_INVALID_TOKEN"
    assert r_refresh_jwt.status_code == 401
    assert r_refresh_jwt.json()["error_code"] == "AUTH_INVALID_TOKEN"

    for resp in (r_malformed, r_expired, r_opaque, r_refresh_jwt):
        assert resp.headers.get("www-authenticate") == "Bearer"
        assert cfg.jwt_secret.get_secret_value() not in resp.text
        assert opaque_refresh not in resp.text


async def test_auth_invalid_uuid_subject_and_unknown_role() -> None:
    """Invalid UUID subject or unknown role claim returns 401 without querying DB."""
    cfg = _test_settings()
    db = _make_mock_db(None)
    app = _build_test_app(db, cfg)

    bad_sub_tok = create_access_token("not-a-uuid", UserRole.ADMIN.value, settings=cfg)
    bad_role_tok = create_access_token(uuid.uuid4(), "SUPERUSER", settings=cfg)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_sub = await client.get("/me", headers={"Authorization": f"Bearer {bad_sub_tok}"})
        r_role = await client.get("/me", headers={"Authorization": f"Bearer {bad_role_tok}"})

    for resp in (r_sub, r_role):
        assert resp.status_code == 401
        assert resp.headers.get("www-authenticate") == "Bearer"
        assert resp.json()["error_code"] == "AUTH_INVALID_TOKEN"
    db.execute.assert_not_awaited()


async def test_auth_deleted_and_inactive_user() -> None:
    """Deleted user returns 401; inactive user returns 403 AUTH_ACCOUNT_INACTIVE."""
    cfg = _test_settings()
    uid = uuid.uuid4()
    tok = create_access_token(uid, UserRole.ADMIN.value, settings=cfg)

    app_deleted = _build_test_app(_make_mock_db(None), cfg)
    app_inactive = _build_test_app(_make_mock_db(_make_user(user_id=uid, is_active=False)), cfg)

    async with AsyncClient(
        transport=ASGITransport(app=app_deleted), base_url="http://test"
    ) as c_del:
        r_del = await c_del.get("/me", headers={"Authorization": f"Bearer {tok}"})

    async with AsyncClient(
        transport=ASGITransport(app=app_inactive), base_url="http://test"
    ) as c_inact:
        r_inact = await c_inact.get("/me", headers={"Authorization": f"Bearer {tok}"})

    assert r_del.status_code == 401
    assert r_del.headers.get("www-authenticate") == "Bearer"
    assert r_del.json()["error_code"] == "AUTH_INVALID_TOKEN"

    assert r_inact.status_code == 403
    assert r_inact.json()["error_code"] == "AUTH_ACCOUNT_INACTIVE"


async def test_auth_valid_admin_staff_and_db_role_authoritative() -> None:
    """Valid ADMIN/STAFF succeed on /me, and DB role overrides stale JWT role."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    staff = _make_user(role=UserRole.STAFF)

    # JWT claims ADMIN, but DB says STAFF -> DB is authoritative
    stale_admin_tok = create_access_token(staff.id, UserRole.ADMIN.value, settings=cfg)
    admin_tok = create_access_token(admin.id, UserRole.ADMIN.value, settings=cfg)
    staff_tok = create_access_token(staff.id, UserRole.STAFF.value, settings=cfg)

    app_admin = _build_test_app(_make_mock_db(admin), cfg)
    app_staff = _build_test_app(_make_mock_db(staff), cfg)

    async with AsyncClient(
        transport=ASGITransport(app=app_admin), base_url="http://test"
    ) as c_admin:
        r_admin = await c_admin.get("/me", headers={"Authorization": f"Bearer {admin_tok}"})

    async with AsyncClient(
        transport=ASGITransport(app=app_staff), base_url="http://test"
    ) as c_staff:
        r_staff = await c_staff.get("/me", headers={"Authorization": f"Bearer {staff_tok}"})
        r_stale_me = await c_staff.get(
            "/me", headers={"Authorization": f"Bearer {stale_admin_tok}"}
        )
        r_stale_admin = await c_staff.get(
            "/admin-only", headers={"Authorization": f"Bearer {stale_admin_tok}"}
        )

    assert r_admin.status_code == 200
    assert r_admin.json() == {"id": str(admin.id), "role": "ADMIN"}
    assert r_staff.status_code == 200
    assert r_staff.json() == {"id": str(staff.id), "role": "STAFF"}
    assert r_stale_me.status_code == 200
    assert r_stale_me.json()["role"] == "STAFF"
    assert r_stale_admin.status_code == 403
    assert r_stale_admin.json()["error_code"] == "AUTH_INSUFFICIENT_ROLE"


# ---------------------------------------------------------------------------
# RBAC Tests
# ---------------------------------------------------------------------------


async def test_rbac_admin_staff_shared_and_escalation_blocked() -> None:
    """RBAC enforces ADMIN-only, STAFF-only, shared routes, and ignores client role hints."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    staff = _make_user(role=UserRole.STAFF)
    admin_tok = create_access_token(admin.id, UserRole.ADMIN.value, settings=cfg)
    staff_tok = create_access_token(staff.id, UserRole.STAFF.value, settings=cfg)

    app_admin = _build_test_app(_make_mock_db(admin), cfg)
    app_staff = _build_test_app(_make_mock_db(staff), cfg)

    async with AsyncClient(
        transport=ASGITransport(app=app_admin), base_url="http://test"
    ) as c_admin:
        assert (
            await c_admin.get("/admin-only", headers={"Authorization": f"Bearer {admin_tok}"})
        ).status_code == 200
        r_admin_on_staff = await c_admin.get(
            "/staff-only", headers={"Authorization": f"Bearer {admin_tok}"}
        )
        assert r_admin_on_staff.status_code == 403
        assert r_admin_on_staff.json()["error_code"] == "AUTH_INSUFFICIENT_ROLE"
        assert (
            await c_admin.post("/shared", headers={"Authorization": f"Bearer {admin_tok}"})
        ).status_code == 200

    async with AsyncClient(
        transport=ASGITransport(app=app_staff), base_url="http://test"
    ) as c_staff:
        assert (
            await c_staff.get("/staff-only", headers={"Authorization": f"Bearer {staff_tok}"})
        ).status_code == 200
        assert (
            await c_staff.post("/shared", headers={"Authorization": f"Bearer {staff_tok}"})
        ).status_code == 200
        # Client-supplied role escalation attempt via header/query
        r_escalate = await c_staff.get(
            "/admin-only?role=ADMIN",
            headers={
                "Authorization": f"Bearer {staff_tok}",
                "X-Role": "ADMIN",
                "X-User-Role": "ADMIN",
            },
        )
        assert r_escalate.status_code == 403
        assert r_escalate.json()["error_code"] == "AUTH_INSUFFICIENT_ROLE"


def test_require_roles_rejects_empty_role_list() -> None:
    """require_roles() fails fast during dependency construction if no roles are provided."""
    with pytest.raises(ValueError, match="at least one"):
        require_roles()


# ---------------------------------------------------------------------------
# CSRF Origin Validation Tests
# ---------------------------------------------------------------------------


async def test_csrf_trusted_origin_precedence_referer_and_normalization() -> None:
    """Exact origin, Origin>Referer precedence, Referer fallback, default ports, case, and IPv6."""
    cfg = _test_settings(
        cors_origins=[
            "https://app.example.com",
            "http://localhost:80",
            "http://[2001:db8::1]:5173",
        ]
    )
    app = _build_test_app(_make_mock_db(None), cfg)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Exact Origin + uppercase normalization + explicit default port 443
        assert (
            await client.post(
                "/csrf-protected",
                headers={"Origin": "HTTPS://APP.EXAMPLE.COM:443"},
            )
        ).status_code == 200

        # Origin takes precedence over untrusted Referer
        assert (
            await client.post(
                "/csrf-protected",
                headers={
                    "Origin": "https://app.example.com",
                    "Referer": "https://evil.example.net/attack",
                },
            )
        ).status_code == 200

        # Untrusted Origin takes precedence over trusted Referer -> rejected
        r_bad_origin = await client.post(
            "/csrf-protected",
            headers={
                "Origin": "https://evil.example.net",
                "Referer": "https://app.example.com/dashboard",
            },
        )
        assert r_bad_origin.status_code == 403
        assert r_bad_origin.json()["error_code"] == "AUTH_CSRF_ORIGIN_UNTRUSTED"

        # Referer fallback when Origin is absent
        assert (
            await client.post(
                "/csrf-protected",
                headers={"Referer": "https://app.example.com/login?next=/dashboard"},
            )
        ).status_code == 200

        # HTTP default port 80 normalization
        assert (
            await client.post("/csrf-protected", headers={"Origin": "http://localhost"})
        ).status_code == 200

        # IPv6 origin normalization
        assert (
            await client.post("/csrf-protected", headers={"Origin": "http://[2001:0db8::1]:5173"})
        ).status_code == 200


@pytest.mark.parametrize(
    ("headers", "expected_code"),
    [
        ({}, "AUTH_CSRF_ORIGIN_MISSING"),
        ({"Origin": "https://evil.com"}, "AUTH_CSRF_ORIGIN_UNTRUSTED"),
        ({"Origin": "https://app.example.com.evil.com"}, "AUTH_CSRF_ORIGIN_UNTRUSTED"),
        ({"Origin": "https://evil-app.example.com"}, "AUTH_CSRF_ORIGIN_UNTRUSTED"),
        ({"Origin": "https://sub.app.example.com"}, "AUTH_CSRF_ORIGIN_UNTRUSTED"),
        ({"Origin": "http://app.example.com"}, "AUTH_CSRF_ORIGIN_UNTRUSTED"),
        ({"Origin": "https://app.example.com:8443"}, "AUTH_CSRF_ORIGIN_UNTRUSTED"),
        ({"Origin": "http://[2001:db8::1]:9999"}, "AUTH_CSRF_ORIGIN_UNTRUSTED"),
        ({"Origin": "null"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "not-a-url"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "ftp://app.example.com"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "https://app.example.com:99999"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "https://app.example.com:abc"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "https://user:pass@app.example.com"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "https://@app.example.com"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "https://app.example.com/path"}, "AUTH_CSRF_ORIGIN_INVALID"),
        ({"Origin": "https://app.example.com", "X-Forwarded-Host": "evil.com"}, None),
    ],
)
async def test_csrf_rejections_and_no_raw_header_leak(
    headers: dict[str, str],
    expected_code: str | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Reject missing, untrusted, lookalike, malformed, user-info, and invalid-port origins."""
    cfg = _test_settings(cors_origins=["https://app.example.com", "http://[2001:db8::1]:5173"])
    app = _build_test_app(_make_mock_db(None), cfg)

    with caplog.at_level(logging.DEBUG):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/csrf-protected", headers=headers)

    if expected_code is None:
        # X-Forwarded-Host is ignored; trusted Origin still succeeds
        assert resp.status_code == 200
    else:
        assert resp.status_code == 403
        assert resp.json()["error_code"] == expected_code
        raw_val = headers.get("Origin") or headers.get("Referer")
        if raw_val:
            assert raw_val not in resp.text
            assert raw_val not in caplog.text


async def test_csrf_wildcard_cors_origins_never_accepted() -> None:
    """Wildcard '*' in cors_origins never authorizes credentialed CSRF requests."""
    cfg = _test_settings(cors_origins=["*"])
    app = _build_test_app(_make_mock_db(None), cfg)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/csrf-protected", headers={"Origin": "https://app.example.com"})

    assert resp.status_code == 403
    assert resp.json()["error_code"] == "AUTH_CSRF_ORIGIN_UNTRUSTED"
