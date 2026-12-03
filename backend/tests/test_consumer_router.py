"""API tests for the Admin-only Consumer router (`/api/v1/consumers/*`)."""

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
    ConflictError,
    NotFoundError,
    RateLimitExceededError,
    register_exception_handlers,
)
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.core.security import create_access_token, hash_password
from app.modules.auth.models import User, UserRole
from app.modules.consumers.router import router
from app.modules.consumers.schemas import (
    ConsumerListResponse,
    ConsumerPhoneRevealResponse,
    ConsumerResponse,
)


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secrets.token_urlsafe(32),
        ACCESS_TOKEN_EXPIRE_MINUTES=15,
        REFRESH_TOKEN_EXPIRE_DAYS=7,
        COOKIE_SECURE=True,
        COOKIE_SAMESITE="lax",
        CORS_ORIGINS=["https://app.example.com"],
    )


def _make_user(*, role: UserRole = UserRole.ADMIN, is_active: bool = True) -> User:
    now = datetime.now(UTC)
    return User(
        id=uuid.uuid4(),
        email=f"{role.value.lower()}@example.com",
        password_hash=hash_password("ValidPass!123"),
        full_name="Test User",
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


def _make_consumer_response(
    *,
    consumer_id: uuid.UUID | None = None,
    phone_number: str = "+919876543210",
    is_active: bool = True,
    has_demo_pin: bool = False,
) -> ConsumerResponse:
    now = datetime.now(UTC)
    return ConsumerResponse(
        id=consumer_id or uuid.uuid4(),
        consumer_number="UC-100045",
        full_name="Aarav Sharma",
        phone_number=phone_number,
        address="12 MG Road",
        meter_serial="MTR-9001",
        tariff_category="DOMESTIC",
        expected_digit_count=6,
        is_active=is_active,
        is_sample_data=False,
        has_demo_pin=has_demo_pin,
        created_at=now,
        updated_at=now,
    )


def _build_router_app(
    db: AsyncMock,
    cfg: Settings,
    limiter: InMemoryRateLimiter | None = None,
) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(router, prefix="/api/v1")
    active_limiter = limiter if limiter is not None else InMemoryRateLimiter()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_rate_limiter] = lambda: active_limiter
    return app


def _auth_headers(user: User, cfg: Settings, *, request_id: str | None = None) -> dict[str, str]:
    token = create_access_token(subject=user.id, role=user.role, settings=cfg)
    headers = {"Authorization": f"Bearer {token}"}
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return headers


def _create_body(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "consumer_number": "uc-100045",
        "full_name": "Aarav Sharma",
        "phone_number": "+919876543210",
        "address": "12 MG Road",
        "meter_serial": "MTR-9001",
        "tariff_category": "DOMESTIC",
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# Auth & RBAC across all 7 endpoints
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/v1/consumers", _create_body()),
        ("GET", "/api/v1/consumers", None),
        ("GET", f"/api/v1/consumers/{uuid.uuid4()}", None),
        ("PATCH", f"/api/v1/consumers/{uuid.uuid4()}", {"full_name": "Updated Name"}),
        ("POST", f"/api/v1/consumers/{uuid.uuid4()}/activate", None),
        ("POST", f"/api/v1/consumers/{uuid.uuid4()}/deactivate", None),
        ("POST", f"/api/v1/consumers/{uuid.uuid4()}/phone-reveal", None),
    ],
)
async def test_all_consumer_endpoints_enforce_admin_rbac(
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    """All 7 consumer endpoints reject unauthenticated (401), STAFF (403), and inactive (403)."""
    cfg = _test_settings()

    # 1. Unauthenticated -> 401
    app_unauth = _build_router_app(_make_mock_db(None), cfg)
    async with AsyncClient(
        transport=ASGITransport(app=app_unauth),
        base_url="https://test",
    ) as client:
        resp_unauth = await client.request(method, path, json=body)
    assert resp_unauth.status_code == 401
    assert resp_unauth.json()["error_code"] == "AUTH_MISSING_TOKEN"

    # 2. STAFF -> 403
    staff = _make_user(role=UserRole.STAFF, is_active=True)
    app_staff = _build_router_app(_make_mock_db(staff), cfg)
    async with AsyncClient(
        transport=ASGITransport(app=app_staff),
        base_url="https://test",
    ) as client:
        resp_staff = await client.request(
            method,
            path,
            json=body,
            headers=_auth_headers(staff, cfg),
        )
    assert resp_staff.status_code == 403
    assert resp_staff.json()["error_code"] == "AUTH_INSUFFICIENT_ROLE"

    # 3. Inactive ADMIN -> 403
    inactive_admin = _make_user(role=UserRole.ADMIN, is_active=False)
    app_inactive = _build_router_app(_make_mock_db(inactive_admin), cfg)
    async with AsyncClient(
        transport=ASGITransport(app=app_inactive),
        base_url="https://test",
    ) as client:
        resp_inactive = await client.request(
            method,
            path,
            json=body,
            headers=_auth_headers(inactive_admin, cfg),
        )
    assert resp_inactive.status_code == 403
    assert resp_inactive.json()["error_code"] == "AUTH_ACCOUNT_INACTIVE"


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


async def test_create_consumer_endpoint_success_conflict_and_validation() -> None:
    """POST /api/v1/consumers returns 201 masked response, 409 conflict, and 422 redacted."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    db = _make_mock_db(admin)
    app = _build_router_app(db, cfg)
    expected = _make_consumer_response(has_demo_pin=True)

    with patch(
        "app.modules.consumers.router.ConsumerService.create_consumer",
        new=AsyncMock(return_value=expected),
    ) as mock_create:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("198.51.100.10", 12345)),
            base_url="https://test",
        ) as client:
            resp = await client.post(
                "/api/v1/consumers",
                json=_create_body(demo_pin="482910"),
                headers=_auth_headers(admin, cfg, request_id="req-create-1"),
            )

    assert resp.status_code == 201
    payload = resp.json()
    assert payload["phone_number"] == "+91******3210"
    assert payload["has_demo_pin"] is True
    assert "demo_pin" not in payload
    assert "demo_pin_hash" not in payload
    assert "482910" not in resp.text
    mock_create.assert_awaited_once()
    assert mock_create.call_args.kwargs["actor_id"] == admin.id
    assert mock_create.call_args.kwargs["actor_role"] == admin.role
    assert mock_create.call_args.kwargs["ip_address"] == "198.51.100.10"
    assert mock_create.call_args.kwargs["request_id"] == "req-create-1"

    # Duplicate conflict -> 409
    with patch(
        "app.modules.consumers.router.ConsumerService.create_consumer",
        new=AsyncMock(
            side_effect=ConflictError(
                "Consumer with this consumer number or phone number already exists.",
                "CONSUMER_DUPLICATE_IDENTIFIER",
            )
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
        ) as client:
            resp_dup = await client.post(
                "/api/v1/consumers",
                json=_create_body(),
                headers=_auth_headers(admin, cfg),
            )
    assert resp_dup.status_code == 409
    assert resp_dup.json()["error_code"] == "CONSUMER_DUPLICATE_IDENTIFIER"

    # Invalid demo_pin -> 422 with redacted value
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://test",
    ) as client:
        resp_val = await client.post(
            "/api/v1/consumers",
            json=_create_body(demo_pin="12ab"),
            headers=_auth_headers(admin, cfg),
        )
    assert resp_val.status_code == 422
    assert resp_val.json()["error_code"] == "VALIDATION_ERROR"
    assert "12ab" not in resp_val.text


# ---------------------------------------------------------------------------
# List & Detail
# ---------------------------------------------------------------------------


async def test_list_consumers_endpoint_pagination_filters_and_validation() -> None:
    """GET /api/v1/consumers handles defaults, filters, and 422 query validation."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    app = _build_router_app(_make_mock_db(admin), cfg)
    item = _make_consumer_response()

    with patch(
        "app.modules.consumers.router.ConsumerService.list_consumers",
        new=AsyncMock(
            return_value=ConsumerListResponse(items=[item], total=1, page=1, page_size=20)
        ),
    ) as mock_list:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
        ) as client:
            resp_default = await client.get(
                "/api/v1/consumers",
                headers=_auth_headers(admin, cfg),
            )
            resp_filtered = await client.get(
                "/api/v1/consumers?page=2&page_size=50&search=Aarav&is_active=false",
                headers=_auth_headers(admin, cfg),
            )

    assert resp_default.status_code == 200
    assert resp_default.json()["items"][0]["phone_number"] == "+91******3210"
    assert mock_list.call_args_list[0].kwargs == {
        "page": 1,
        "page_size": 20,
        "search": None,
        "is_active": None,
    }
    assert resp_filtered.status_code == 200
    assert mock_list.call_args_list[1].kwargs == {
        "page": 2,
        "page_size": 50,
        "search": "Aarav",
        "is_active": False,
    }

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://test",
    ) as client:
        for bad_query in ("page=0", "page_size=0", "page_size=101", f"search={'x' * 101}"):
            resp_bad = await client.get(
                f"/api/v1/consumers?{bad_query}",
                headers=_auth_headers(admin, cfg),
            )
            assert resp_bad.status_code == 422
            assert resp_bad.json()["error_code"] == "VALIDATION_ERROR"


async def test_get_consumer_endpoint_success_404_and_invalid_uuid() -> None:
    """GET /api/v1/consumers/{consumer_id} returns masked response, 404, or 422."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    app = _build_router_app(_make_mock_db(admin), cfg)
    cid = uuid.uuid4()

    with patch(
        "app.modules.consumers.router.ConsumerService.get_consumer",
        new=AsyncMock(return_value=_make_consumer_response(consumer_id=cid)),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
        ) as client:
            resp = await client.get(
                f"/api/v1/consumers/{cid}",
                headers=_auth_headers(admin, cfg),
            )
    assert resp.status_code == 200
    assert resp.json()["id"] == str(cid)
    assert resp.json()["phone_number"] == "+91******3210"

    with patch(
        "app.modules.consumers.router.ConsumerService.get_consumer",
        new=AsyncMock(side_effect=NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
        ) as client:
            resp_nf = await client.get(
                f"/api/v1/consumers/{cid}",
                headers=_auth_headers(admin, cfg),
            )
    assert resp_nf.status_code == 404
    assert resp_nf.json()["error_code"] == "CONSUMER_NOT_FOUND"

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://test",
    ) as client:
        resp_uuid = await client.get(
            "/api/v1/consumers/not-a-uuid",
            headers=_auth_headers(admin, cfg),
        )
    assert resp_uuid.status_code == 422
    assert resp_uuid.json()["error_code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------


async def test_update_consumer_endpoint_success_404_409_and_422() -> None:
    """PATCH /api/v1/consumers/{consumer_id} forwards context and handles 404/409/422."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    app = _build_router_app(_make_mock_db(admin), cfg)
    cid = uuid.uuid4()

    with patch(
        "app.modules.consumers.router.ConsumerService.update_consumer",
        new=AsyncMock(return_value=_make_consumer_response(consumer_id=cid)),
    ) as mock_upd:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("198.51.100.11", 23456)),
            base_url="https://test",
        ) as client:
            resp = await client.patch(
                f"/api/v1/consumers/{cid}",
                json={"full_name": "Updated Name"},
                headers=_auth_headers(admin, cfg, request_id="req-upd-1"),
            )
    assert resp.status_code == 200
    assert resp.json()["phone_number"] == "+91******3210"
    assert mock_upd.call_args.kwargs["actor_id"] == admin.id
    assert mock_upd.call_args.kwargs["ip_address"] == "198.51.100.11"
    assert mock_upd.call_args.kwargs["request_id"] == "req-upd-1"

    for exc, expected_status in [
        (NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND"), 404),
        (
            ConflictError(
                "Consumer with this consumer number or phone number already exists.",
                "CONSUMER_DUPLICATE_IDENTIFIER",
            ),
            409,
        ),
    ]:
        with patch(
            "app.modules.consumers.router.ConsumerService.update_consumer",
            new=AsyncMock(side_effect=exc),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="https://test",
            ) as client:
                resp_err = await client.patch(
                    f"/api/v1/consumers/{cid}",
                    json={"phone_number": "+919999988888"},
                    headers=_auth_headers(admin, cfg),
                )
        assert resp_err.status_code == expected_status

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://test",
    ) as client:
        resp_empty = await client.patch(
            f"/api/v1/consumers/{cid}",
            json={},
            headers=_auth_headers(admin, cfg),
        )
        resp_forbidden = await client.patch(
            f"/api/v1/consumers/{cid}",
            json={"consumer_number": "UC-999"},
            headers=_auth_headers(admin, cfg),
        )
    assert resp_empty.status_code == 422
    assert resp_forbidden.status_code == 422


# ---------------------------------------------------------------------------
# Activate / Deactivate
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("action_path", "service_attr", "expected_active"),
    [
        ("activate", "activate_consumer", True),
        ("deactivate", "deactivate_consumer", False),
    ],
)
async def test_lifecycle_endpoints_success_idempotent_404_and_context(
    action_path: str,
    service_attr: str,
    expected_active: bool,
) -> None:
    """POST .../activate and .../deactivate forward context, preserve idempotency, and 404."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    app = _build_router_app(_make_mock_db(admin), cfg)
    cid = uuid.uuid4()
    expected = _make_consumer_response(consumer_id=cid, is_active=expected_active)

    with patch(
        f"app.modules.consumers.router.ConsumerService.{service_attr}",
        new=AsyncMock(return_value=expected),
    ) as mock_lifecycle:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("198.51.100.12", 34567)),
            base_url="https://test",
        ) as client:
            resp = await client.post(
                f"/api/v1/consumers/{cid}/{action_path}",
                headers=_auth_headers(admin, cfg, request_id="req-life-1"),
            )
    assert resp.status_code == 200
    assert resp.json()["is_active"] is expected_active
    assert resp.json()["phone_number"] == "+91******3210"
    assert mock_lifecycle.call_args.kwargs["actor_id"] == admin.id
    assert mock_lifecycle.call_args.kwargs["actor_role"] == admin.role
    assert mock_lifecycle.call_args.kwargs["ip_address"] == "198.51.100.12"
    assert mock_lifecycle.call_args.kwargs["request_id"] == "req-life-1"

    with patch(
        f"app.modules.consumers.router.ConsumerService.{service_attr}",
        new=AsyncMock(side_effect=NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
        ) as client:
            resp_nf = await client.post(
                f"/api/v1/consumers/{cid}/{action_path}",
                headers=_auth_headers(admin, cfg),
            )
    assert resp_nf.status_code == 404


# ---------------------------------------------------------------------------
# Phone Reveal
# ---------------------------------------------------------------------------


async def test_phone_reveal_endpoint_success_404_and_429() -> None:
    """POST .../phone-reveal returns unmasked phone, forwards limiter, and handles 404/429."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    limiter = InMemoryRateLimiter(clock=lambda: 500.0)
    app = _build_router_app(_make_mock_db(admin), cfg, limiter=limiter)
    cid = uuid.uuid4()

    with patch(
        "app.modules.consumers.router.ConsumerService.reveal_consumer_phone",
        new=AsyncMock(
            return_value=ConsumerPhoneRevealResponse(
                consumer_id=cid,
                phone_number="+919876543210",
            )
        ),
    ) as mock_reveal:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("198.51.100.13", 45678)),
            base_url="https://test",
        ) as client:
            resp = await client.post(
                f"/api/v1/consumers/{cid}/phone-reveal",
                headers=_auth_headers(admin, cfg, request_id="req-rev-1"),
            )
    assert resp.status_code == 200
    assert resp.json() == {"consumer_id": str(cid), "phone_number": "+919876543210"}
    assert mock_reveal.call_args.kwargs["rate_limiter"] is limiter
    assert mock_reveal.call_args.kwargs["actor_id"] == admin.id
    assert mock_reveal.call_args.kwargs["ip_address"] == "198.51.100.13"
    assert mock_reveal.call_args.kwargs["request_id"] == "req-rev-1"

    # 404
    with patch(
        "app.modules.consumers.router.ConsumerService.reveal_consumer_phone",
        new=AsyncMock(side_effect=NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
        ) as client:
            resp_nf = await client.post(
                f"/api/v1/consumers/{cid}/phone-reveal",
                headers=_auth_headers(admin, cfg),
            )
    assert resp_nf.status_code == 404

    # 429 with Retry-After
    with patch(
        "app.modules.consumers.router.ConsumerService.reveal_consumer_phone",
        new=AsyncMock(
            side_effect=RateLimitExceededError(
                42,
                error_code="CONSUMER_PHONE_REVEAL_RATE_LIMITED",
            )
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
        ) as client:
            resp_rl = await client.post(
                f"/api/v1/consumers/{cid}/phone-reveal",
                headers=_auth_headers(admin, cfg),
            )
    assert resp_rl.status_code == 429
    assert resp_rl.json()["error_code"] == "CONSUMER_PHONE_REVEAL_RATE_LIMITED"
    assert resp_rl.headers["Retry-After"] == "42"


# ---------------------------------------------------------------------------
# Error Envelope & App Registration
# ---------------------------------------------------------------------------


async def test_unexpected_error_returns_safe_500_envelope() -> None:
    """Unhandled exceptions render a generic 500 envelope without leaking internal details."""
    cfg = _test_settings()
    admin = _make_user(role=UserRole.ADMIN)
    app = _build_router_app(_make_mock_db(admin), cfg)

    with patch(
        "app.modules.consumers.router.ConsumerService.get_consumer",
        new=AsyncMock(side_effect=RuntimeError("SELECT * FROM consumers secret leak")),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="https://test",
        ) as client:
            resp = await client.get(
                f"/api/v1/consumers/{uuid.uuid4()}",
                headers=_auth_headers(admin, cfg),
            )
    assert resp.status_code == 500
    assert resp.json() == {
        "detail": "An unexpected internal error occurred",
        "error_code": "INTERNAL_SERVER_ERROR",
    }
    assert "SELECT" not in resp.text


async def test_consumer_routes_registered_once_alongside_auth_and_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """create_app() registers all 7 Consumer routes once and preserves auth/health routes."""
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    get_settings.cache_clear()
    try:
        from app.main import create_app

        app = create_app(_test_settings())
    finally:
        get_settings.cache_clear()
    route_signatures = [
        (tuple(sorted(r.methods or ())), r.path)
        for r in app.routes
        if hasattr(r, "path")
    ]
    expected_consumer_routes = [
        (("POST",), "/api/v1/consumers"),
        (("GET",), "/api/v1/consumers"),
        (("GET",), "/api/v1/consumers/{consumer_id}"),
        (("PATCH",), "/api/v1/consumers/{consumer_id}"),
        (("POST",), "/api/v1/consumers/{consumer_id}/activate"),
        (("POST",), "/api/v1/consumers/{consumer_id}/deactivate"),
        (("POST",), "/api/v1/consumers/{consumer_id}/phone-reveal"),
    ]
    for sig in expected_consumer_routes:
        assert route_signatures.count(sig) == 1

    assert (("POST",), "/api/v1/auth/login") in route_signatures
    assert (("GET",), "/api/v1/health") in route_signatures
