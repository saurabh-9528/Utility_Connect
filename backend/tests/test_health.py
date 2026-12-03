import secrets

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings


async def test_health_check_returns_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify GET /api/v1/health returns HTTP 200 and {"status": "ok"}."""
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))
    get_settings.cache_clear()
    try:
        from app.main import app

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/v1/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
    finally:
        get_settings.cache_clear()
