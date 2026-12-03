"""Pydantic request and response schemas for authentication."""

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.auth.models import UserRole

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_EMAIL_MIN_LEN = 3
_EMAIL_MAX_LEN = 255


class LoginRequest(BaseModel):
    """Credentials payload for `POST /api/v1/auth/login`."""

    email: str
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_and_validate_email(cls, value: Any) -> str:
        """Strip whitespace, lowercase, and validate length and basic email format."""
        if not isinstance(value, str):
            raise ValueError("Email must be a string.")
        normalized = value.strip().lower()
        if len(normalized) < _EMAIL_MIN_LEN or len(normalized) > _EMAIL_MAX_LEN:
            raise ValueError(
                f"Email length must be between {_EMAIL_MIN_LEN} and {_EMAIL_MAX_LEN} characters."
            )
        if not _EMAIL_RE.fullmatch(normalized):
            raise ValueError("Invalid email address format.")
        return normalized


class AuthenticatedUserResponse(BaseModel):
    """Publicly safe authenticated user profile returned by login and `/me`."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class LoginResponse(BaseModel):
    """Response payload for `POST /api/v1/auth/login`."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: AuthenticatedUserResponse


class RefreshResponse(BaseModel):
    """Response payload for `POST /api/v1/auth/refresh`."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class LogoutResponse(BaseModel):
    """Response payload for `POST /api/v1/auth/logout`."""

    detail: str = "Logged out successfully"
