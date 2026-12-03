"""PostgreSQL 16 integration tests for protected media streaming (`/api/v1/media/{file_id}`)."""

import uuid
from pathlib import Path

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.modules.auth.models import User, UserRole
from app.modules.ocr.storage import LocalStorageBackend
from tests.test_ocr_storage import _make_png_with_metadata


async def _seed_user(session: AsyncSession, *, role: UserRole) -> User:
    user = User(
        id=uuid.uuid4(),
        email=f"media.{role.value.lower()}@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name=f"Media {role.value}",
        role=role.value,
        is_active=True,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def test_integration_protected_media_streaming_rbac_and_exif_strip(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
    tmp_path: Path,
) -> None:
    """Only authenticated ADMIN/STAFF can fetch stored media; traversal/missing returns 404."""
    staff = await _seed_user(pg_session, role=UserRole.STAFF)
    admin = await _seed_user(pg_session, role=UserRole.ADMIN)

    media_settings = pg_test_env.model_copy(update={"media_root": str(tmp_path)})
    pg_app.dependency_overrides[get_settings] = lambda: media_settings

    storage = LocalStorageBackend(media_root=tmp_path, max_upload_bytes=5 * 1024 * 1024)
    stored = storage.save_image(_make_png_with_metadata())

    staff_token = create_access_token(subject=staff.id, role=staff.role, settings=media_settings)
    admin_token = create_access_token(subject=admin.id, role=admin.role, settings=media_settings)

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        unauth = await client.get(f"/api/v1/media/{stored.file_id}")
        assert unauth.status_code == 401

        staff_resp = await client.get(
            f"/api/v1/media/{stored.file_id}",
            headers={"Authorization": f"Bearer {staff_token}"},
        )
        assert staff_resp.status_code == 200
        assert staff_resp.headers["content-type"] == "image/png"
        assert staff_resp.headers["x-content-type-options"] == "nosniff"
        assert b"SECRET_EXIF_DATA" not in staff_resp.content

        admin_resp = await client.get(
            f"/api/v1/media/{stored.file_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert admin_resp.status_code == 200

        missing = await client.get(
            f"/api/v1/media/{uuid.uuid4()}.png",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert missing.status_code == 404
        assert missing.json()["error_code"] == "MEDIA_NOT_FOUND"
