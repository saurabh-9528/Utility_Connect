"""Core security primitives: Argon2id password hashing, refresh-token hashing, and JWT."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import ExpiredSignatureError, InvalidSignatureError, PyJWTError

from app.core.config import Settings, get_settings

_PASSWORD_HASHER = PasswordHasher()
_DUMMY_PASSWORD_HASH: str = _PASSWORD_HASHER.hash("utility-connect-dummy-timing-guard")
_REQUIRED_JWT_CLAIMS = ["exp", "iat", "sub", "iss", "aud", "jti", "type"]


class TokenValidationError(ValueError):
    """Raised when a JWT access token fails validation without exposing secrets or token data."""

    def __init__(self, detail: str, error_code: str = "AUTH_INVALID_TOKEN") -> None:
        super().__init__(detail)
        self.detail = detail
        self.error_code = error_code


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    """Validated claims extracted from a JWT access token."""

    sub: str
    role: str
    jti: str
    iss: str
    aud: str
    iat: int
    exp: int
    token_type: str


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    if not password:
        raise ValueError("Password must not be empty.")
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash, returning False on mismatch/error."""
    if not password or not password_hash:
        return False
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    """Execute a constant-shape Argon2id verification to mitigate unknown-account timing leaks."""
    verify_password(password or "dummy", _DUMMY_PASSWORD_HASH)


def generate_refresh_token() -> str:
    """Generate a cryptographically random 256-bit URL-safe refresh token."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """Return the 64-character lowercase SHA-256 hex digest of a raw refresh token."""
    if not raw_token:
        raise ValueError("Refresh token must not be empty.")
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(
    subject: str | uuid.UUID,
    role: str,
    *,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed HS256 JWT access token with required standard and app claims."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    lifetime = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=cfg.access_token_expire_minutes)
    )
    exp = now + lifetime

    payload: dict[str, Any] = {
        "sub": str(subject),
        "role": str(role),
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(
        payload,
        cfg.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )


def _decode_with_secret(token: str, secret: str, cfg: Settings) -> dict[str, Any]:
    """Decode and validate a JWT access token against a specific HS256 secret."""
    return jwt.decode(
        token,
        secret,
        algorithms=["HS256"],
        issuer=cfg.jwt_issuer,
        audience=cfg.jwt_audience,
        options={"require": _REQUIRED_JWT_CLAIMS},
    )


def verify_access_token(
    token: str,
    *,
    settings: Settings | None = None,
) -> AccessTokenClaims:
    """Verify a JWT access token, supporting optional previous-key rotation."""
    if not token or not token.strip():
        raise TokenValidationError("Missing access token.", "AUTH_MISSING_TOKEN")

    cfg = settings or get_settings()
    primary_secret = cfg.jwt_secret.get_secret_value()
    previous_secret = (
        cfg.jwt_secret_previous.get_secret_value()
        if cfg.jwt_secret_previous is not None
        else None
    )

    try:
        payload = _decode_with_secret(token, primary_secret, cfg)
    except InvalidSignatureError:
        if not previous_secret:
            raise TokenValidationError("Invalid access token.", "AUTH_INVALID_TOKEN") from None
        try:
            payload = _decode_with_secret(token, previous_secret, cfg)
        except ExpiredSignatureError:
            raise TokenValidationError("Access token has expired.", "AUTH_TOKEN_EXPIRED") from None
        except PyJWTError:
            raise TokenValidationError("Invalid access token.", "AUTH_INVALID_TOKEN") from None
    except ExpiredSignatureError:
        raise TokenValidationError("Access token has expired.", "AUTH_TOKEN_EXPIRED") from None
    except PyJWTError:
        raise TokenValidationError("Invalid access token.", "AUTH_INVALID_TOKEN") from None

    token_type = payload.get("type")
    if token_type != "access":
        raise TokenValidationError("Invalid token type.", "AUTH_INVALID_TOKEN")

    sub = payload.get("sub")
    role = payload.get("role")
    jti = payload.get("jti")
    if not isinstance(sub, str) or not sub or not isinstance(role, str) or not role:
        raise TokenValidationError("Invalid access token claims.", "AUTH_INVALID_TOKEN")
    if not isinstance(jti, str) or not jti:
        raise TokenValidationError("Invalid access token claims.", "AUTH_INVALID_TOKEN")

    return AccessTokenClaims(
        sub=sub,
        role=role,
        jti=jti,
        iss=str(payload["iss"]),
        aud=str(payload["aud"]),
        iat=int(payload["iat"]),
        exp=int(payload["exp"]),
        token_type=token_type,
    )
