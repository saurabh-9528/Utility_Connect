"""Unit tests for structured FastAPI exception handlers and error envelopes."""

from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, Field

from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    RateLimitExceededError,
    register_exception_handlers,
)


class _DummyLoginBody(BaseModel):
    email: str
    password: str = Field(min_length=8)


def _build_test_app() -> FastAPI:
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/app-auth-err")
    async def raise_auth() -> None:
        raise AuthenticationError("Invalid credentials.", "AUTH_INVALID_CREDENTIALS")

    @test_app.get("/app-authz-err")
    async def raise_authz() -> None:
        raise AuthorizationError("Forbidden.", "AUTH_INSUFFICIENT_ROLE")

    @test_app.get("/app-rate-err")
    async def raise_rate() -> None:
        raise RateLimitExceededError(retry_after_seconds=42)

    @test_app.post("/validate")
    async def validate_body(body: _DummyLoginBody) -> dict[str, str]:
        return {"email": body.email}

    @test_app.get("/http-404")
    async def raise_http() -> None:
        raise HTTPException(status_code=404, detail="Resource not found")

    @test_app.get("/boom")
    async def raise_unexpected() -> None:
        raise RuntimeError("SELECT password_hash FROM users WHERE secret='leak'")

    return test_app


async def test_app_error_envelopes() -> None:
    """AuthenticationError, AuthorizationError, and RateLimitExceededError render standard JSON."""
    app = _build_test_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r1 = await client.get("/app-auth-err")
        assert r1.status_code == 401
        assert r1.json() == {
            "detail": "Invalid credentials.",
            "error_code": "AUTH_INVALID_CREDENTIALS",
        }

        r2 = await client.get("/app-authz-err")
        assert r2.status_code == 403
        assert r2.json() == {
            "detail": "Forbidden.",
            "error_code": "AUTH_INSUFFICIENT_ROLE",
        }

        r3 = await client.get("/app-rate-err")
        assert r3.status_code == 429
        assert r3.headers["Retry-After"] == "42"
        assert r3.json()["error_code"] == "RATE_LIMIT_EXCEEDED"


async def test_validation_error_envelope_redacts_sensitive_inputs() -> None:
    """HTTP 422 responses follow the envelope and never echo password inputs."""
    app = _build_test_app()
    secret_pwd = "bad"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/validate", json={"email": "a@b.com", "password": secret_pwd})

    assert resp.status_code == 422
    data = resp.json()
    assert data["error_code"] == "VALIDATION_ERROR"
    assert data["detail"] == "Request validation failed"
    assert len(data["errors"]) == 1
    assert "input" not in data["errors"][0]
    assert secret_pwd not in resp.text


async def test_http_and_unhandled_500_envelopes() -> None:
    """HTTPException and unhandled exceptions return safe structured envelopes."""
    app = _build_test_app()
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        r404 = await client.get("/http-404")
        assert r404.status_code == 404
        assert r404.json() == {"detail": "Resource not found", "error_code": "HTTP_404"}

        r500 = await client.get("/boom")
        assert r500.status_code == 500
        assert r500.json() == {
            "detail": "An unexpected internal error occurred",
            "error_code": "INTERNAL_SERVER_ERROR",
        }
        assert "password_hash" not in r500.text
        assert "leak" not in r500.text


async def test_not_found_and_conflict_errors_and_demo_pin_redaction() -> None:
    """NotFoundError (404), ConflictError (409), and demo_pin validation redaction work."""

    class _NestedPin(BaseModel):
        demo_pin: str = Field(min_length=4)

    class _PinBody(BaseModel):
        demo_pin: str = Field(min_length=4)
        demo_pin_hash: str = Field(min_length=10)
        nested: _NestedPin

    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/not-found")
    async def nf() -> None:
        raise NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")

    @app.get("/conflict")
    async def cf() -> None:
        raise ConflictError("Duplicate identifier.", "CONSUMER_DUPLICATE_IDENTIFIER")

    @app.post("/pin-validate")
    async def pv(body: _PinBody) -> dict[str, str]:
        return {"ok": "yes"}

    secret_pin = "99"
    secret_hash = "badhash"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_nf = await client.get("/not-found")
        r_cf = await client.get("/conflict")
        r_pin = await client.post(
            "/pin-validate",
            json={
                "demo_pin": secret_pin,
                "demo_pin_hash": secret_hash,
                "nested": {"demo_pin": "1"},
            },
        )

    assert r_nf.status_code == 404
    assert r_nf.json() == {"detail": "Consumer not found.", "error_code": "CONSUMER_NOT_FOUND"}

    assert r_cf.status_code == 409
    assert r_cf.json() == {
        "detail": "Duplicate identifier.",
        "error_code": "CONSUMER_DUPLICATE_IDENTIFIER",
    }

    assert r_pin.status_code == 422
    pin_data = r_pin.json()
    assert pin_data["error_code"] == "VALIDATION_ERROR"
    assert len(pin_data["errors"]) == 3
    for err in pin_data["errors"]:
        assert err["msg"] == "Invalid sensitive field value"
        assert "input" not in err
    assert secret_pin not in r_pin.text
    assert secret_hash not in r_pin.text


async def test_uppercase_and_nested_pin_validation_redaction() -> None:
    """Uppercase DEMO_PIN, DEMO_PIN_HASH, and nested PIN paths redact without leaking values."""

    class _UpperNested(BaseModel):
        DEMO_PIN: str = Field(min_length=4)

    class _UpperPinBody(BaseModel):
        DEMO_PIN: str = Field(min_length=4)
        DEMO_PIN_HASH: str = Field(min_length=12)
        nested: _UpperNested

    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/upper-pin")
    async def upper_pin(body: _UpperPinBody) -> dict[str, str]:
        return {"ok": "yes"}

    raw_pin = "77"
    raw_hash = "badhashval"
    nested_pin = "88"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/upper-pin",
            json={
                "DEMO_PIN": raw_pin,
                "DEMO_PIN_HASH": raw_hash,
                "nested": {"DEMO_PIN": nested_pin},
            },
        )

    assert resp.status_code == 422
    data = resp.json()
    assert data["error_code"] == "VALIDATION_ERROR"
    assert len(data["errors"]) == 3
    for err in data["errors"]:
        assert err["msg"] == "Invalid sensitive field value"
        assert "input" not in err
    for leaked in (raw_pin, raw_hash, nested_pin):
        assert leaked not in resp.text
