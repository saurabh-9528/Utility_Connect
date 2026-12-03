"""Real PostgreSQL 16 integration tests against `utility_connect_test` (127.0.0.1:5433)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_session_factory
from app.core.rate_limit import LOGIN_COMBINED_POLICY, REFRESH_IP_POLICY
from app.core.security import generate_refresh_token, hash_password, hash_refresh_token
from app.modules.audit.models import AuditLog
from app.modules.auth.models import RefreshToken, User, UserRole
from app.modules.auth.router import REFRESH_COOKIE_NAME, REFRESH_COOKIE_PATH

_TRUSTED_ORIGIN = "http://localhost:5173"
_TEST_PASSWORD = "IntegrationStrongPassword!234"


async def _seed_user(
    session: AsyncSession,
    *,
    email: str = "integration.admin@example.com",
    role: UserRole = UserRole.ADMIN,
    is_active: bool = True,
) -> User:
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(_TEST_PASSWORD),
        full_name="Integration User",
        role=role.value,
        is_active=is_active,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _find_refresh_set_cookie(headers: object) -> str:
    set_cookies = headers.get_list("set-cookie")  # type: ignore[attr-defined]
    matches = [c for c in set_cookies if c.startswith(f"{REFRESH_COOKIE_NAME}=")]
    assert len(matches) == 1
    return matches[0]


def _extract_cookie_value(headers: object) -> str:
    hdr = _find_refresh_set_cookie(headers)
    prefix = f"{REFRESH_COOKIE_NAME}="
    after_prefix = hdr[len(prefix) :]
    return after_prefix.split(";", 1)[0]


# ---------------------------------------------------------------------------
# Test A — Complete authentication lifecycle
# ---------------------------------------------------------------------------


async def test_integration_complete_auth_lifecycle(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """End-to-end login -> /me -> refresh -> logout -> post-logout refresh rejection."""
    user = await _seed_user(pg_session, email="lifecycle@example.com", role=UserRole.ADMIN)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.11", 5000)),
        base_url="http://test",
    ) as client:
        # 1. Login
        r_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "lifecycle@example.com", "password": _TEST_PASSWORD},
            headers={"X-Request-ID": "req-int-login"},
        )
        assert r_login.status_code == 200
        login_body = r_login.json()
        assert "refresh_token" not in login_body
        access_token = login_body["access_token"]
        original_cookie = _extract_cookie_value(r_login.headers)
        assert len(original_cookie) >= 43
        login_cookie_hdr = _find_refresh_set_cookie(r_login.headers).lower()
        assert f"path={REFRESH_COOKIE_PATH}".lower() in login_cookie_hdr
        assert "httponly" in login_cookie_hdr

        # 2. /me
        r_me = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert r_me.status_code == 200
        assert r_me.json()["id"] == str(user.id)
        assert r_me.json()["role"] == "ADMIN"

        # 3. Refresh
        r_refresh = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": _TRUSTED_ORIGIN, "X-Request-ID": "req-int-refresh"},
        )
        assert r_refresh.status_code == 200
        assert "refresh_token" not in r_refresh.json()
        rotated_cookie = _extract_cookie_value(r_refresh.headers)
        assert rotated_cookie != original_cookie

        # 4. Logout
        r_logout = await client.post(
            "/api/v1/auth/logout",
            headers={"Origin": _TRUSTED_ORIGIN, "X-Request-ID": "req-int-logout"},
        )
        assert r_logout.status_code == 200
        assert r_logout.json() == {"detail": "Logged out successfully"}
        assert "max-age=0" in _find_refresh_set_cookie(r_logout.headers).lower()

        # 5. Subsequent refresh with the revoked rotated cookie is rejected
        client.cookies.set(REFRESH_COOKIE_NAME, rotated_cookie)
        r_after = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": _TRUSTED_ORIGIN},
        )
        assert r_after.status_code == 401
        assert r_after.json()["error_code"] == "AUTH_TOKEN_REUSED"

    # Verify persisted DB rows in a fresh session
    async with get_session_factory()() as verify_db:
        tokens = (
            await verify_db.execute(
                select(RefreshToken)
                .where(RefreshToken.user_id == user.id)
                .order_by(RefreshToken.created_at)
            )
        ).scalars().all()
        assert len(tokens) == 2
        assert all(t.revoked_at is not None for t in tokens)
        assert tokens[0].token_hash == hash_refresh_token(original_cookie)
        assert tokens[1].token_hash == hash_refresh_token(rotated_cookie)
        assert tokens[0].family_id == tokens[1].family_id

        actions = (
            await verify_db.execute(
                select(AuditLog.action).order_by(AuditLog.created_at)
            )
        ).scalars().all()
        assert "AUTH_LOGIN_SUCCESS" in actions
        assert "AUTH_TOKEN_REFRESHED" in actions
        assert "AUTH_LOGOUT" in actions


# ---------------------------------------------------------------------------
# Test B — Refresh token replay and family-wide revocation
# ---------------------------------------------------------------------------


async def test_integration_refresh_replay_revokes_entire_family(
    pg_app: FastAPI,
    pg_session: AsyncSession,
) -> None:
    """Replaying an old token revokes the whole family and invalidates the replacement token."""
    user = await _seed_user(pg_session, email="replay@example.com")

    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.12", 5000)),
        base_url="http://test",
    ) as client:
        r_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "replay@example.com", "password": _TEST_PASSWORD},
        )
        assert r_login.status_code == 200
        original_tok = _extract_cookie_value(r_login.headers)

        r_refresh = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": _TRUSTED_ORIGIN},
        )
        assert r_refresh.status_code == 200
        replacement_tok = _extract_cookie_value(r_refresh.headers)

        # Replay original token
        client.cookies.set(REFRESH_COOKIE_NAME, original_tok)
        r_replay = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": _TRUSTED_ORIGIN},
        )
        assert r_replay.status_code == 401
        assert r_replay.json()["error_code"] == "AUTH_TOKEN_REUSED"
        assert "max-age=0" in _find_refresh_set_cookie(r_replay.headers).lower()

        # Attempt replacement token -> must also be rejected
        client.cookies.set(REFRESH_COOKIE_NAME, replacement_tok)
        r_replacement = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": _TRUSTED_ORIGIN},
        )
        assert r_replacement.status_code == 401
        assert r_replacement.json()["error_code"] == "AUTH_TOKEN_REUSED"

    async with get_session_factory()() as verify_db:
        rows = (
            await verify_db.execute(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            )
        ).scalars().all()
        assert len(rows) == 2
        family_ids = {r.family_id for r in rows}
        assert len(family_ids) == 1
        assert all(r.revoked_at is not None for r in rows)

        reuse_audits = (
            await verify_db.execute(
                select(AuditLog).where(AuditLog.action == "AUTH_REFRESH_REUSE_DETECTED")
            )
        ).scalars().all()
        assert len(reuse_audits) >= 1
        assert reuse_audits[0].entity_id == str(next(iter(family_ids)))


# ---------------------------------------------------------------------------
# Test C — Concurrent refresh requests (SELECT ... FOR UPDATE)
# ---------------------------------------------------------------------------


async def test_integration_concurrent_refresh_serializes_and_revokes_family(
    pg_app: FastAPI,
    pg_session: AsyncSession,
) -> None:
    """Two concurrent /refresh calls yield [200, 401 AUTH_TOKEN_REUSED] and revoke the family."""
    user = await _seed_user(pg_session, email="concurrent@example.com")

    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.13", 5000)),
        base_url="http://test",
    ) as login_client:
        r_login = await login_client.post(
            "/api/v1/auth/login",
            json={"email": "concurrent@example.com", "password": _TEST_PASSWORD},
        )
        assert r_login.status_code == 200
        shared_cookie = _extract_cookie_value(r_login.headers)

    async with (
        AsyncClient(
            transport=ASGITransport(app=pg_app, client=("198.51.100.13", 5001)),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: shared_cookie},
        ) as client_a,
        AsyncClient(
            transport=ASGITransport(app=pg_app, client=("198.51.100.13", 5002)),
            base_url="http://test",
            cookies={REFRESH_COOKIE_NAME: shared_cookie},
        ) as client_b,
    ):
        r1, r2 = await asyncio.gather(
            client_a.post("/api/v1/auth/refresh", headers={"Origin": _TRUSTED_ORIGIN}),
            client_b.post("/api/v1/auth/refresh", headers={"Origin": _TRUSTED_ORIGIN}),
        )

    assert sorted([r1.status_code, r2.status_code]) == [200, 401]
    winner, loser = (r1, r2) if r1.status_code == 200 else (r2, r1)
    assert loser.json()["error_code"] == "AUTH_TOKEN_REUSED"
    replacement_cookie = _extract_cookie_value(winner.headers)
    assert replacement_cookie != shared_cookie

    # Third refresh with winner's replacement token must fail due to family revocation
    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.13", 5003)),
        base_url="http://test",
        cookies={REFRESH_COOKIE_NAME: replacement_cookie},
    ) as client_c:
        r_third = await client_c.post("/api/v1/auth/refresh", headers={"Origin": _TRUSTED_ORIGIN})
    assert r_third.status_code == 401
    assert r_third.json()["error_code"] == "AUTH_TOKEN_REUSED"

    async with get_session_factory()() as verify_db:
        rows = (
            await verify_db.execute(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            )
        ).scalars().all()
        assert len(rows) == 2
        assert all(r.revoked_at is not None for r in rows)

        reuse_audits = (
            await verify_db.execute(
                select(AuditLog).where(AuditLog.action == "AUTH_REFRESH_REUSE_DETECTED")
            )
        ).scalars().all()
        assert len(reuse_audits) >= 1


# ---------------------------------------------------------------------------
# Test D — Expired refresh token
# ---------------------------------------------------------------------------


async def test_integration_expired_refresh_token_revokes_only_target_row(
    pg_app: FastAPI,
    pg_session: AsyncSession,
) -> None:
    """Expired refresh token returns 401 AUTH_REFRESH_EXPIRED, sets revoked_at, clears cookie."""
    user = await _seed_user(pg_session, email="expired@example.com")
    expired_raw = generate_refresh_token()
    unrelated_raw = generate_refresh_token()

    expired_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token(expired_raw),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) - timedelta(minutes=5),
        revoked_at=None,
    )
    unrelated_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token(unrelated_raw),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=5),
        revoked_at=None,
    )
    pg_session.add_all([expired_row, unrelated_row])
    await pg_session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.14", 5000)),
        base_url="http://test",
        cookies={REFRESH_COOKIE_NAME: expired_raw},
    ) as client:
        resp = await client.post("/api/v1/auth/refresh", headers={"Origin": _TRUSTED_ORIGIN})

    assert resp.status_code == 401
    assert resp.json()["error_code"] == "AUTH_REFRESH_EXPIRED"
    assert "max-age=0" in _find_refresh_set_cookie(resp.headers).lower()

    async with get_session_factory()() as verify_db:
        exp_db = (
            await verify_db.execute(
                select(RefreshToken).where(RefreshToken.id == expired_row.id)
            )
        ).scalar_one()
        unrel_db = (
            await verify_db.execute(
                select(RefreshToken).where(RefreshToken.id == unrelated_row.id)
            )
        ).scalar_one()
        assert exp_db.revoked_at is not None
        assert unrel_db.revoked_at is None


# ---------------------------------------------------------------------------
# Test E — Account status and role changes
# ---------------------------------------------------------------------------


async def test_integration_db_role_and_active_status_override_stale_jwt(
    pg_app: FastAPI,
    pg_session: AsyncSession,
) -> None:
    """DB role updates and is_active=False take immediate effect on /me despite valid JWT."""
    user = await _seed_user(pg_session, email="rolechange@example.com", role=UserRole.STAFF)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.15", 5000)),
        base_url="http://test",
    ) as client:
        r_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "rolechange@example.com", "password": _TEST_PASSWORD},
        )
        assert r_login.status_code == 200
        jwt_token = r_login.json()["access_token"]

        r_staff = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {jwt_token}"}
        )
        assert r_staff.status_code == 200
        assert r_staff.json()["role"] == "STAFF"

        # Promote user in DB; same JWT now reflects ADMIN
        user.role = UserRole.ADMIN.value
        await pg_session.commit()

        r_admin = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {jwt_token}"}
        )
        assert r_admin.status_code == 200
        assert r_admin.json()["role"] == "ADMIN"

        # Deactivate user in DB; same JWT now fails with 403 AUTH_ACCOUNT_INACTIVE
        user.is_active = False
        await pg_session.commit()

        r_inactive = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {jwt_token}"}
        )
        assert r_inactive.status_code == 403
        assert r_inactive.json()["error_code"] == "AUTH_ACCOUNT_INACTIVE"


# ---------------------------------------------------------------------------
# Test F & Test G — Audit durability & login/refresh rate limiting
# ---------------------------------------------------------------------------


async def test_integration_audit_durability_and_rate_limiting(
    pg_app: FastAPI,
    pg_session: AsyncSession,
) -> None:
    """Login & refresh rate limits commit durable audit rows, preserve cookies, and hide secrets."""
    user = await _seed_user(pg_session, email="ratelimit@example.com", role=UserRole.STAFF)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.16", 5000)),
        base_url="http://test",
    ) as client:
        # 1. Login successfully first to obtain a valid refresh cookie
        r_ok = await client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@example.com", "password": _TEST_PASSWORD},
            headers={"X-Request-ID": "req-audit-ok"},
        )
        assert r_ok.status_code == 200
        valid_refresh = _extract_cookie_value(r_ok.headers)

        # 2. Exhaust login combined limit (5) for a separate target email
        for _ in range(LOGIN_COMBINED_POLICY.limit):
            r_bad = await client.post(
                "/api/v1/auth/login",
                json={"email": "bruteforce@example.com", "password": "WrongPassword!99"},
            )
            assert r_bad.status_code == 401

        r_login_429 = await client.post(
            "/api/v1/auth/login",
            json={"email": "bruteforce@example.com", "password": "WrongPassword!99"},
            headers={"X-Request-ID": "req-login-429"},
        )
        assert r_login_429.status_code == 429
        assert r_login_429.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
        assert int(r_login_429.headers["retry-after"]) >= 1

        # 3. Exhaust refresh IP limit (30) with valid refreshes, then trigger 31st (429)
        current_cookie = valid_refresh
        for _ in range(REFRESH_IP_POLICY.limit):
            client.cookies.set(REFRESH_COOKIE_NAME, current_cookie)
            r_ref = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": _TRUSTED_ORIGIN},
            )
            assert r_ref.status_code == 200
            current_cookie = _extract_cookie_value(r_ref.headers)

        client.cookies.set(REFRESH_COOKIE_NAME, current_cookie)
        r_ref_429 = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": _TRUSTED_ORIGIN, "X-Request-ID": "req-ref-429"},
        )
        assert r_ref_429.status_code == 429
        assert r_ref_429.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
        ref_retry_after = int(r_ref_429.headers["retry-after"])
        assert ref_retry_after >= 1
        assert "set-cookie" not in r_ref_429.headers

    # Fresh session: verify durable audit logs & unrotated latest refresh token
    async with get_session_factory()() as verify_db:
        # Latest refresh token must remain unrevoked (no rotation on 429)
        latest_tok = (
            await verify_db.execute(
                select(RefreshToken).where(
                    RefreshToken.token_hash == hash_refresh_token(current_cookie)
                )
            )
        ).scalar_one()
        assert latest_tok.revoked_at is None

        audits = (
            await verify_db.execute(select(AuditLog).order_by(AuditLog.created_at))
        ).scalars().all()

        login_ok = [a for a in audits if a.action == "AUTH_LOGIN_SUCCESS"]
        login_rl = [
            a
            for a in audits
            if a.action == "AUTH_LOGIN_FAILED" and a.metadata_.get("reason") == "rate_limited"
        ]
        ref_ok = [a for a in audits if a.action == "AUTH_TOKEN_REFRESHED"]
        ref_rl = [a for a in audits if a.action == "AUTH_REFRESH_RATE_LIMITED"]

        assert len(login_ok) == 1
        assert login_ok[0].actor_id == user.id
        assert login_ok[0].actor_role == "STAFF"
        assert login_ok[0].ip_address == "198.51.100.16"

        assert len(login_rl) == 1
        assert login_rl[0].actor_role == "ANONYMOUS"
        assert login_rl[0].actor_id is None
        assert login_rl[0].entity_type == "auth"
        assert login_rl[0].ip_address == "198.51.100.16"
        assert login_rl[0].metadata_.get("request_id") == "req-login-429"

        assert len(ref_ok) == REFRESH_IP_POLICY.limit
        assert all(a.entity_type == "refresh_token_family" for a in ref_ok)

        assert len(ref_rl) == 1
        assert ref_rl[0].actor_role == "SYSTEM"
        assert ref_rl[0].actor_id is None
        assert ref_rl[0].entity_type == "auth"
        assert ref_rl[0].ip_address == "198.51.100.16"
        assert ref_rl[0].metadata_ == {
            "retry_after_seconds": ref_retry_after,
            "request_id": "req-ref-429",
        }

        # Ensure zero sensitive values leaked into any stored audit metadata
        for a in audits:
            serialized = str(a.metadata_)
            assert _TEST_PASSWORD not in serialized
            assert "WrongPassword!99" not in serialized
            assert valid_refresh not in serialized
            assert current_cookie not in serialized
            assert hash_refresh_token(current_cookie) not in serialized
