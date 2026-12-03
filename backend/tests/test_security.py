"""Unit tests for core security primitives (Argon2id, refresh hashing, JWT)."""

import secrets
import uuid
from datetime import timedelta

import jwt
import pytest

from app.core.config import Settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_access_token,
    verify_dummy_password,
    verify_password,
)


def _settings(
    secret: str | None = None,
    previous: str | None = None,
) -> Settings:
    return Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secret or secrets.token_urlsafe(32),
        JWT_SECRET_PREVIOUS=previous,
    )


def test_argon2id_hash_and_verify() -> None:
    """Argon2id hashes verify correctly and reject wrong or malformed inputs."""
    hashed = hash_password("StrongPass!234")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPass!234", hashed) is True
    assert verify_password("WrongPass!234", hashed) is False
    assert verify_password("StrongPass!234", "not-a-valid-argon2-hash") is False
    assert verify_password("", hashed) is False


def test_dummy_password_verification_completes_safely() -> None:
    """Dummy Argon2id verification executes without raising."""
    verify_dummy_password("any-attempted-password")


def test_refresh_token_generation_and_sha256_hash() -> None:
    """Refresh tokens are unique URL-safe strings and hash to 64-char SHA-256 hex."""
    t1 = generate_refresh_token()
    t2 = generate_refresh_token()
    assert len(t1) >= 43
    assert t1 != t2

    digest = hash_refresh_token(t1)
    assert len(digest) == 64
    assert digest == hash_refresh_token(t1)
    assert digest != hash_refresh_token(t2)


def test_valid_jwt_create_and_verify() -> None:
    """Valid access token verifies and returns expected claims."""
    cfg = _settings()
    user_id = uuid.uuid4()
    token = create_access_token(user_id, "ADMIN", settings=cfg)
    claims = verify_access_token(token, settings=cfg)

    assert claims.sub == str(user_id)
    assert claims.role == "ADMIN"
    assert claims.token_type == "access"
    assert claims.iss == cfg.jwt_issuer
    assert claims.aud == cfg.jwt_audience
    assert claims.jti


def test_expired_jwt_rejected() -> None:
    """Expired access tokens raise TokenValidationError with AUTH_TOKEN_EXPIRED."""
    cfg = _settings()
    token = create_access_token(
        uuid.uuid4(),
        "STAFF",
        settings=cfg,
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(TokenValidationError) as exc_info:
        verify_access_token(token, settings=cfg)
    assert exc_info.value.error_code == "AUTH_TOKEN_EXPIRED"


def test_wrong_signature_rejected() -> None:
    """Tokens signed with an unknown secret are rejected without leaking keys."""
    cfg_a = _settings()
    cfg_b = _settings()
    token = create_access_token(uuid.uuid4(), "ADMIN", settings=cfg_a)

    with pytest.raises(TokenValidationError) as exc_info:
        verify_access_token(token, settings=cfg_b)
    assert exc_info.value.error_code == "AUTH_INVALID_TOKEN"
    assert cfg_a.jwt_secret.get_secret_value() not in str(exc_info.value)


def test_wrong_issuer_or_audience_rejected() -> None:
    """Tokens with mismatched iss or aud claims are rejected."""
    secret = secrets.token_urlsafe(32)
    cfg_issue = _settings(secret=secret)
    cfg_wrong_iss = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secret,
        JWT_ISSUER="other-issuer",
    )
    cfg_wrong_aud = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:dummy@127.0.0.1:5433/utility_connect_test",
        JWT_SECRET=secret,
        JWT_AUDIENCE="other-audience",
    )
    token = create_access_token(uuid.uuid4(), "STAFF", settings=cfg_issue)

    with pytest.raises(TokenValidationError):
        verify_access_token(token, settings=cfg_wrong_iss)
    with pytest.raises(TokenValidationError):
        verify_access_token(token, settings=cfg_wrong_aud)


def test_wrong_algorithm_and_wrong_token_type_rejected() -> None:
    """HS512, unsigned alg=none, and non-access token types are rejected."""
    cfg = _settings()
    secret = cfg.jwt_secret.get_secret_value()
    base_payload = {
        "sub": str(uuid.uuid4()),
        "role": "ADMIN",
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": 1_900_000_000,
        "exp": 4_102_444_800,
    }

    hs512_token = jwt.encode(base_payload, secret, algorithm="HS512")
    with pytest.raises(TokenValidationError):
        verify_access_token(hs512_token, settings=cfg)

    none_token = jwt.encode(base_payload, "", algorithm="none")
    with pytest.raises(TokenValidationError):
        verify_access_token(none_token, settings=cfg)

    wrong_type_token = jwt.encode({**base_payload, "type": "refresh"}, secret, algorithm="HS256")
    with pytest.raises(TokenValidationError):
        verify_access_token(wrong_type_token, settings=cfg)


def test_previous_key_rotation_verification() -> None:
    """Tokens signed with JWT_SECRET_PREVIOUS verify while new tokens use JWT_SECRET."""
    old_secret = secrets.token_urlsafe(32)
    new_secret = secrets.token_urlsafe(32)

    old_cfg = _settings(secret=old_secret)
    rotated_cfg = _settings(secret=new_secret, previous=old_secret)

    old_token = create_access_token(uuid.uuid4(), "STAFF", settings=old_cfg)
    claims = verify_access_token(old_token, settings=rotated_cfg)
    assert claims.role == "STAFF"

    new_token = create_access_token(uuid.uuid4(), "ADMIN", settings=rotated_cfg)
    with pytest.raises(TokenValidationError):
        verify_access_token(new_token, settings=old_cfg)
