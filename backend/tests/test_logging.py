"""Unit tests for structured JSON logging and PII/credential redaction."""

import json
import logging

from app.core.logging import StructuredJsonFormatter


def _format_record(
    message: str,
    *,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    formatter = StructuredJsonFormatter()
    record = logging.LogRecord(
        name="utility_connect.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    if extra:
        for k, v in extra.items():
            setattr(record, k, v)
    return json.loads(formatter.format(record))


def test_email_masking_in_logs() -> None:
    """Email addresses are masked while preserving domain."""
    parsed = _format_record("Login attempt for alice.smith@example.com")
    assert "alice.smith@example.com" not in parsed["message"]  # type: ignore[operator]
    assert "a***@example.com" in parsed["message"]  # type: ignore[operator]


def test_password_and_secret_redaction() -> None:
    """Passwords and secrets in messages and extra context are redacted."""
    parsed = _format_record(
        "Auth failed password=MySuperSecret123",
        extra={"password": "MySuperSecret123", "token_hash": "abcd" * 16},
    )
    assert "MySuperSecret123" not in json.dumps(parsed)
    assert parsed["context"]["password"] == "[REDACTED]"  # type: ignore[index]
    assert parsed["context"]["token_hash"] == "[REDACTED]"  # type: ignore[index]


def test_jwt_and_refresh_token_redaction() -> None:
    """JWTs and refresh tokens are redacted from log output."""
    sample_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.signaturepart123"
    parsed = _format_record(
        f"Token rejected: {sample_jwt}",
        extra={"refresh_token": "raw-refresh-token-value"},
    )
    serialized = json.dumps(parsed)
    assert sample_jwt not in serialized
    assert "raw-refresh-token-value" not in serialized
    assert parsed["context"]["refresh_token"] == "[REDACTED]"  # type: ignore[index]


def test_authorization_header_redaction() -> None:
    """Authorization Bearer headers are redacted."""
    parsed = _format_record(
        "Header Authorization: Bearer abcdef1234567890",
        extra={"authorization": "Bearer abcdef1234567890"},
    )
    serialized = json.dumps(parsed)
    assert "abcdef1234567890" not in serialized
    assert parsed["context"]["authorization"] == "[REDACTED]"  # type: ignore[index]


def test_demo_pin_and_hash_redaction_in_logs() -> None:
    """demo_pin and demo_pin_hash are redacted in messages and nested structured context."""
    parsed = _format_record(
        "Consumer create failed demo_pin=4321 demo_pin_hash=$argon2id$xyz",
        extra={
            "DEMO_PIN": "4321",
            "nested": {"demo_pin": "9876", "demo_pin_hash": "$argon2id$abc"},
        },
    )
    serialized = json.dumps(parsed)
    assert "4321" not in serialized
    assert "9876" not in serialized
    assert "$argon2id$" not in serialized
    assert parsed["context"]["DEMO_PIN"] == "[REDACTED]"  # type: ignore[index]
    assert parsed["context"]["nested"]["demo_pin"] == "[REDACTED]"  # type: ignore[index]
    assert parsed["context"]["nested"]["demo_pin_hash"] == "[REDACTED]"  # type: ignore[index]
