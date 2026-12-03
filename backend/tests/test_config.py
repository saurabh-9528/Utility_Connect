"""Unit tests for Settings validation and fail-fast security configuration."""

import json
import logging
import secrets
import traceback

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import StructuredJsonFormatter


def _make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "DATABASE_URL": "postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        "JWT_SECRET": secrets.token_urlsafe(32),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_missing_or_empty_jwt_secret_fails() -> None:
    """Missing, empty, or whitespace-only JWT_SECRET must fail validation."""
    with pytest.raises(ValidationError):
        _make_settings(JWT_SECRET="")
    with pytest.raises(ValidationError):
        _make_settings(JWT_SECRET="   ")


def test_placeholder_jwt_secret_fails_without_leaking_value() -> None:
    """Placeholder secrets must be rejected and never echoed in the error message."""
    placeholder = "CHANGE_ME_REPLACE_WITH_32_PLUS_CHAR_RANDOM_SECRET"
    with pytest.raises(ValidationError) as exc_info:
        _make_settings(JWT_SECRET=placeholder)
    assert placeholder not in str(exc_info.value)


def test_short_hex_jwt_secret_fails() -> None:
    """Hex secrets shorter than 64 characters must be rejected."""
    short_hex = secrets.token_hex(16)
    with pytest.raises(ValidationError):
        _make_settings(JWT_SECRET=short_hex)


def test_valid_hex_jwt_secret_succeeds() -> None:
    """A 64-character hexadecimal secret from secrets.token_hex(32) is accepted."""
    valid_hex = secrets.token_hex(32)
    settings = _make_settings(JWT_SECRET=valid_hex)
    assert settings.jwt_secret.get_secret_value() == valid_hex


def test_valid_urlsafe_jwt_secret_succeeds() -> None:
    """A URL-safe secret from secrets.token_urlsafe(32) is accepted."""
    valid_urlsafe = secrets.token_urlsafe(32)
    settings = _make_settings(JWT_SECRET=valid_urlsafe)
    assert settings.jwt_secret.get_secret_value() == valid_urlsafe


def test_previous_secret_validation() -> None:
    """JWT_SECRET_PREVIOUS must pass the same validation when provided."""
    with pytest.raises(ValidationError):
        _make_settings(JWT_SECRET_PREVIOUS="short_bad_secret")

    prev = secrets.token_urlsafe(32)
    settings = _make_settings(JWT_SECRET_PREVIOUS=prev)
    assert settings.jwt_secret_previous is not None
    assert settings.jwt_secret_previous.get_secret_value() == prev


def test_invalid_jwt_algorithm_rejected() -> None:
    """Only HS256 is permitted for JWT_ALGORITHM."""
    for alg in ("none", "RS256", "HS512"):
        with pytest.raises(ValidationError):
            _make_settings(JWT_ALGORITHM=alg)


def test_invalid_access_token_lifetime_rejected() -> None:
    """ACCESS_TOKEN_EXPIRE_MINUTES must be between 1 and 60 inclusive."""
    with pytest.raises(ValidationError):
        _make_settings(ACCESS_TOKEN_EXPIRE_MINUTES=0)
    with pytest.raises(ValidationError):
        _make_settings(ACCESS_TOKEN_EXPIRE_MINUTES=61)


def test_samesite_none_requires_cookie_secure() -> None:
    """SameSite=none without Secure=True must be rejected."""
    with pytest.raises(ValidationError):
        _make_settings(APP_ENV="development", COOKIE_SAMESITE="none", COOKIE_SECURE=False)

    settings = _make_settings(APP_ENV="production", COOKIE_SAMESITE="none")
    assert settings.cookie_secure is True
    assert settings.cookie_samesite == "none"


def test_secret_redaction_regression_for_jwt_secret_and_previous() -> None:
    """Fake invalid secrets must never leak in errors, tracebacks, or logs."""
    fake_secret = "FAKE_SENTINEL_PRIMARY_SECRET_987654321"
    fake_prev = "FAKE_SENTINEL_PREVIOUS_SECRET_123456789"
    formatter = StructuredJsonFormatter()

    for field, sentinel in (("JWT_SECRET", fake_secret), ("JWT_SECRET_PREVIOUS", fake_prev)):
        captured_exc: ValidationError | None = None
        captured_tb = ""
        try:
            _make_settings(**{field: sentinel})
        except ValidationError as exc:
            captured_exc = exc
            captured_tb = traceback.format_exc()

        assert captured_exc is not None
        assert sentinel not in str(captured_exc)
        assert sentinel not in repr(captured_exc)
        assert sentinel not in str(captured_exc.errors())
        assert sentinel not in captured_tb

        record = logging.LogRecord(
            name="utility_connect.config",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Configuration validation failed",
            args=(),
            exc_info=(type(captured_exc), captured_exc, captured_exc.__traceback__),
        )
        formatted = formatter.format(record)
        parsed = json.loads(formatted)
        assert sentinel not in formatted
        assert parsed["exception"]["type"] == "ValidationError"

