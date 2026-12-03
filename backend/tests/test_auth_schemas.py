"""Unit tests for authentication request and response schemas."""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.modules.auth.models import User, UserRole
from app.modules.auth.schemas import (
    AuthenticatedUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)


def test_login_request_email_normalization_and_password_preservation() -> None:
    """Emails are trimmed and lowercased; password whitespace is preserved."""
    req = LoginRequest(email="  Admin.User@Example.COM \t", password="  My Pass! 123  ")
    assert req.email == "admin.user@example.com"
    assert req.password == "  My Pass! 123  "


@pytest.mark.parametrize(
    "bad_email",
    [
        "",
        "   ",
        "a@",
        "ab",
        "plainaddress",
        "missing@tld",
        "@missinglocal.com",
        "two@@example.com",
        "has space@example.com",
        f"{'a' * 245}@example.com",
    ],
)
def test_login_request_rejects_invalid_emails(bad_email: str) -> None:
    """Empty, too-short, too-long (>255), and malformed emails are rejected."""
    with pytest.raises(ValidationError):
        LoginRequest(email=bad_email, password="ValidPassword1!")


def test_login_request_password_length_bounds() -> None:
    """Empty and >128-char passwords are rejected; 128-char password is accepted."""
    with pytest.raises(ValidationError):
        LoginRequest(email="user@example.com", password="")

    max_pw = "p" * 128
    ok = LoginRequest(email="user@example.com", password=max_pw)
    assert len(ok.password) == 128

    with pytest.raises(ValidationError):
        LoginRequest(email="user@example.com", password="p" * 129)


def test_response_schemas_serialization_defaults_and_no_sensitive_fields() -> None:
    """Response schemas serialize cleanly with defaults and never expose internal secrets."""
    user_id = uuid.uuid4()
    now = datetime.now(UTC)
    orm_user = User(
        id=user_id,
        email="staff@example.com",
        password_hash="$argon2id$v=19$m=65536$secret_hash",
        full_name="Staff Agent",
        role=UserRole.STAFF.value,
        is_active=True,
        created_at=now,
        updated_at=now,
    )

    user_resp = AuthenticatedUserResponse.model_validate(orm_user)
    user_dump = user_resp.model_dump()
    assert user_dump == {
        "id": user_id,
        "email": "staff@example.com",
        "full_name": "Staff Agent",
        "role": UserRole.STAFF,
        "is_active": True,
        "created_at": now,
    }
    for forbidden in ("password", "password_hash", "refresh_token", "token_hash", "family_id"):
        assert forbidden not in user_dump

    login_resp = LoginResponse(access_token="jwt-token", expires_in=900, user=user_resp)
    assert login_resp.token_type == "bearer"
    assert login_resp.model_dump()["user"]["email"] == "staff@example.com"

    refresh_resp = RefreshResponse(access_token="new-jwt-token", expires_in=900)
    assert refresh_resp.token_type == "bearer"
    assert set(refresh_resp.model_dump().keys()) == {"access_token", "token_type", "expires_in"}

    logout_resp = LogoutResponse()
    assert logout_resp.detail == "Logged out successfully"
