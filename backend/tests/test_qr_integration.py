"""PostgreSQL 16 integration tests for `/api/v1/qr/*` endpoints and audit logging."""

import uuid

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.modules.audit.models import AuditLog
from app.modules.auth.models import User, UserRole


async def _seed_user(session: AsyncSession, *, role: UserRole) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"qr.{role.value.lower()}@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name=f"QR {role.value}",
        role=role.value,
        is_active=True,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def test_integration_qr_preview_download_rbac_and_audit(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Admin generates SVG/PNG QR codes with audit logging; unauth/STAFF rejected."""
    admin = await _seed_user(pg_session, role=UserRole.ADMIN)
    staff = await _seed_user(pg_session, role=UserRole.STAFF)

    admin_tok = create_access_token(admin.id, admin.role, settings=pg_test_env)
    staff_tok = create_access_token(staff.id, staff.role, settings=pg_test_env)

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        unauth = await client.get("/api/v1/qr/preview")
        assert unauth.status_code == 401

        r_staff = await client.get(
            "/api/v1/qr/preview",
            headers={"Authorization": f"Bearer {staff_tok}"},
        )
        assert r_staff.status_code == 403

        r_prev = await client.get(
            "/api/v1/qr/preview",
            params={"intent": "SUBMIT_READING"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_prev.status_code == 200
        body = r_prev.json()
        assert body["intent"] == "SUBMIT_READING"
        assert body["wa_me_url"].startswith("https://wa.me/")
        assert body["wa_me_url"].endswith("?text=SUBMIT_READING")
        assert body["svg_markup"].startswith("<svg ")

        r_png = await client.get(
            "/api/v1/qr/download",
            params={"intent": "CHECK_BILL", "format": "png"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_png.status_code == 200
        assert r_png.headers["content-type"] == "image/png"
        assert r_png.headers["x-content-type-options"] == "nosniff"
        assert r_png.content.startswith(b"\x89PNG\r\n\x1a\n")

        r_unsafe = await client.get(
            "/api/v1/qr/preview",
            params={"intent": "CUSTOM", "custom_text": "javascript:alert(1)"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_unsafe.status_code == 400
        assert r_unsafe.json()["error_code"] == "QR_UNSAFE_PREFILL"

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        cnt = (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.action == "QR_GENERATED")
            )
        ).scalar_one()
        assert cnt == 2
