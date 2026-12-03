"""Unit tests for AuditService and audit schemas (strictly no-DB with AsyncMock)."""

import uuid
from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditLog
from app.modules.audit.schemas import (
    EVENT_METADATA_SCHEMAS,
    AuditActorRole,
    AuthLoginFailedReason,
    normalize_ip_address,
)
from app.modules.audit.service import AuditService, _sanitize_audit_value, prepare_audit_metadata
from app.modules.auth.models import User


class _DummyCustomObj:
    def __repr__(self) -> str:
        return "SECRET_REPR_SHOULD_NEVER_RUN"


def _make_mock_db() -> AsyncMock:
    db = AsyncMock(spec=AsyncSession)
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    return db


# ---------------------------------------------------------------------------
# Event creation
# ---------------------------------------------------------------------------


async def test_record_event_admin_and_staff_with_entity_and_request_id() -> None:
    """Valid ADMIN and STAFF events flush an AuditLog with expected fields."""
    db = _make_mock_db()
    admin_id = uuid.uuid4()
    entry = await AuditService.record_event(
        db,
        action="AUTH_LOGIN_SUCCESS",
        entity_type="user",
        actor_id=admin_id,
        actor_role=AuditActorRole.ADMIN,
        entity_id=admin_id,
        ip_address="192.168.1.10",
        request_id="req-123",
    )
    assert isinstance(entry, AuditLog)
    assert entry.actor_id == admin_id
    assert entry.actor_role == "ADMIN"
    assert entry.action == "AUTH_LOGIN_SUCCESS"
    assert entry.entity_type == "user"
    assert entry.entity_id == str(admin_id)
    assert entry.ip_address == "192.168.1.10"
    assert entry.metadata_ == {"request_id": "req-123"}

    staff_id = uuid.uuid4()
    family_id = uuid.uuid4()
    staff_entry = await AuditService.record_event(
        db,
        action="AUTH_TOKEN_REFRESHED",
        entity_type="refresh_token_family",
        actor_id=staff_id,
        actor_role=AuditActorRole.STAFF,
        entity_id=family_id,
        metadata={"family_id": family_id},
    )
    assert staff_entry.actor_role == "STAFF"
    assert staff_entry.metadata_ == {"family_id": str(family_id)}


async def test_record_event_system_and_anonymous_with_null_actor_id() -> None:
    """SYSTEM and ANONYMOUS events permit actor_id=None."""
    db = _make_mock_db()
    anon_entry = await AuditService.record_event(
        db,
        action="AUTH_LOGIN_FAILED",
        entity_type="auth",
        actor_id=None,
        actor_role=AuditActorRole.ANONYMOUS,
        metadata={"reason": "invalid_credentials"},
    )
    assert anon_entry.actor_id is None
    assert anon_entry.actor_role == "ANONYMOUS"

    sys_entry = await AuditService.record_event(
        db,
        action="AUTH_LOGOUT",
        entity_type="auth",
        actor_id=None,
        actor_role=AuditActorRole.SYSTEM,
    )
    assert sys_entry.actor_id is None
    assert sys_entry.actor_role == "SYSTEM"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


async def test_validation_rejects_invalid_action_entity_actor_and_metadata() -> None:
    """Invalid action, entity_type, actor UUID, missing ADMIN/STAFF ID, and bad keys fail."""
    db = _make_mock_db()
    uid = uuid.uuid4()

    with pytest.raises(ValueError, match="action"):
        await AuditService.record_event(
            db, action="bad_lower", entity_type="user", actor_id=uid, actor_role="ADMIN"
        )

    with pytest.raises(ValueError, match="entity_type"):
        await AuditService.record_event(
            db, action="AUTH_LOGOUT", entity_type="BadUpper", actor_id=uid, actor_role="ADMIN"
        )

    with pytest.raises(ValueError, match="UUID"):
        await AuditService.record_event(
            db, action="AUTH_LOGOUT", entity_type="user", actor_id="not-a-uuid", actor_role="ADMIN"
        )

    with pytest.raises(ValueError, match="actor_id is required"):
        await AuditService.record_event(
            db, action="AUTH_LOGOUT", entity_type="user", actor_id=None, actor_role="ADMIN"
        )

    with pytest.raises(ValueError, match="actor_id is required"):
        await AuditService.record_event(
            db, action="AUTH_LOGOUT", entity_type="user", actor_id=None, actor_role="STAFF"
        )

    with pytest.raises(ValueError, match="entity_id"):
        await AuditService.record_event(
            db,
            action="AUTH_LOGOUT",
            entity_type="user",
            actor_id=uid,
            actor_role="ADMIN",
            entity_id="x" * 65,
        )

    with pytest.raises(ValueError, match="actor_role"):
        await AuditService.record_event(
            db, action="AUTH_LOGOUT", entity_type="user", actor_id=uid, actor_role="SUPERUSER"
        )

    # Unknown metadata key
    with pytest.raises(ValueError, match="Invalid metadata"):
        await AuditService.record_event(
            db,
            action="AUTH_LOGIN_SUCCESS",
            entity_type="user",
            actor_id=uid,
            actor_role="ADMIN",
            metadata={"unexpected_key": "value"},
        )

    # Key allowed for another action but not for AUTH_LOGIN_SUCCESS
    with pytest.raises(ValueError, match="Invalid metadata"):
        await AuditService.record_event(
            db,
            action="AUTH_LOGIN_SUCCESS",
            entity_type="user",
            actor_id=uid,
            actor_role="ADMIN",
            metadata={"family_id": str(uuid.uuid4())},
        )

    db.add.assert_not_called()
    db.flush.assert_not_awaited()


def test_ip_normalization_and_malformed_ip_handling() -> None:
    """Valid IPv4/IPv6 are normalized; malformed IPs become None without raising."""
    assert normalize_ip_address(" 127.0.0.1 ") == "127.0.0.1"
    assert normalize_ip_address("2001:0db8:0000:0000:0000:0000:0000:0001") == "2001:db8::1"
    assert normalize_ip_address("not-an-ip; DROP TABLE users;") is None
    assert normalize_ip_address("   ") is None
    assert normalize_ip_address(None) is None


# ---------------------------------------------------------------------------
# Metadata security
# ---------------------------------------------------------------------------


def test_metadata_sanitization_nested_keys_tokens_emails_and_phones() -> None:
    """Layer 3 redacts sensitive keys, JWTs, Bearer tokens, emails, and phone numbers."""
    sample_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.sigpart123"
    raw = {
        "nested": {
            "password": "p1",
            "password_hash": "$argon2id$v=19$m=65536$abc",
            "token": "t1",
            "refresh_token": "rt1",
            "token_hash": "ab" * 32,
            "jwt": sample_jwt,
            "secret": "s1",
            "authorization": "Bearer xyz123",
            "credential": "c1",
        },
        "note": f"User alice@example.com phone +919876543210 sent Bearer tok999 and {sample_jwt}",
    }
    sanitized = _sanitize_audit_value(raw)
    nested = sanitized["nested"]
    for key in (
        "password",
        "password_hash",
        "token",
        "refresh_token",
        "token_hash",
        "jwt",
        "secret",
        "authorization",
        "credential",
    ):
        assert nested[key] == "[REDACTED]"

    note = sanitized["note"]
    assert "alice@example.com" not in note
    assert "a***@example.com" in note
    assert "9876543210" not in note
    assert "3210" in note
    assert "tok999" not in note
    assert sample_jwt not in note


async def test_metadata_rejects_nan_inf_objects_orm_and_mappings() -> None:
    """Layer 2 rejects NaN, Infinity, arbitrary objects, ORM instances, and MappingProxyType."""
    db = _make_mock_db()
    uid = uuid.uuid4()

    for bad_val in (float("nan"), float("inf"), _DummyCustomObj(), User(email="a@b.com")):
        with pytest.raises(ValueError, match="Unsupported|NaN|Infinity"):
            await AuditService.record_event(
                db,
                action="AUTH_LOGIN_FAILED",
                entity_type="auth",
                actor_id=uid,
                actor_role="ANONYMOUS",
                metadata={"reason": bad_val},  # type: ignore[dict-item]
            )

    with pytest.raises(ValueError, match="plain dict"):
        await AuditService.record_event(
            db,
            action="AUTH_LOGIN_FAILED",
            entity_type="auth",
            actor_id=uid,
            actor_role="ANONYMOUS",
            metadata=MappingProxyType({"reason": "x"}),  # type: ignore[arg-type]
        )


def test_metadata_rejects_excessive_depth_and_oversized_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Layer 4 rejects metadata exceeding depth 5 or 16,384 serialized bytes."""
    deep = {"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}}
    with pytest.raises(ValueError, match="nesting depth"):
        prepare_audit_metadata("AUTH_LOGIN_FAILED", deep)

    class _LargePayloadSchema(BaseModel):
        model_config = ConfigDict(extra="forbid")
        request_id: str | None = None
        blob: str

    monkeypatch.setitem(EVENT_METADATA_SCHEMAS, "TEST_LARGE_EVENT", _LargePayloadSchema)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="16384 bytes"):
        prepare_audit_metadata("TEST_LARGE_EVENT", {"blob": "x" * 17_000})


# ---------------------------------------------------------------------------
# Transaction ownership & failure handling
# ---------------------------------------------------------------------------


async def test_transaction_ownership_flush_only_and_append_only() -> None:
    """AuditService calls add + flush, never commit/rollback, and has no update/delete API."""
    db = _make_mock_db()
    uid = uuid.uuid4()

    await AuditService.record_event(
        db,
        action="AUTH_LOGIN_SUCCESS",
        entity_type="user",
        actor_id=uid,
        actor_role=AuditActorRole.ADMIN,
    )

    db.add.assert_called_once()
    db.flush.assert_awaited_once()
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()

    for forbidden in ("update_event", "delete_event", "update", "delete"):
        assert not hasattr(AuditService, forbidden)


async def test_flush_exception_propagates_without_hidden_commit_or_rollback() -> None:
    """Flush errors propagate directly to the caller without hidden commit or rollback."""
    db = _make_mock_db()
    db.flush.side_effect = RuntimeError("simulated flush error")
    uid = uuid.uuid4()

    with pytest.raises(RuntimeError, match="simulated flush error"):
        await AuditService.record_event(
            db,
            action="AUTH_LOGIN_SUCCESS",
            entity_type="user",
            actor_id=uid,
            actor_role=AuditActorRole.ADMIN,
        )

    db.add.assert_called_once()
    db.commit.assert_not_awaited()
    db.rollback.assert_not_awaited()


async def test_auth_login_failed_reason_enum_and_serialization() -> None:
    """Only approved AuthLoginFailedReason values are accepted and serialized as strings."""
    db = _make_mock_db()

    for reason in AuthLoginFailedReason:
        entry = await AuditService.record_event(
            db,
            action="AUTH_LOGIN_FAILED",
            entity_type="auth",
            actor_id=None,
            actor_role=AuditActorRole.ANONYMOUS,
            metadata={"reason": reason},
        )
        assert entry.metadata_ == {"reason": reason.value}
        assert type(entry.metadata_["reason"]) is str

    db.reset_mock()
    for bad_reason in ("", "unknown_reason", "wrong password for alice@example.com"):
        with pytest.raises(ValueError, match="Invalid metadata"):
            await AuditService.record_event(
                db,
                action="AUTH_LOGIN_FAILED",
                entity_type="auth",
                actor_id=None,
                actor_role=AuditActorRole.ANONYMOUS,
                metadata={"reason": bad_reason},
            )

    db.add.assert_not_called()
    db.flush.assert_not_awaited()


async def test_request_id_format_and_bounds_validation() -> None:
    """request_id allows safe bounded tokens/None and rejects whitespace, newlines, and symbols."""
    db = _make_mock_db()
    uid = uuid.uuid4()

    for valid_req in (None, "req-123_ABC:45.6", "a" * 128):
        entry = await AuditService.record_event(
            db,
            action="AUTH_LOGIN_SUCCESS",
            entity_type="user",
            actor_id=uid,
            actor_role=AuditActorRole.ADMIN,
            request_id=valid_req,
        )
        expected = {"request_id": valid_req} if valid_req is not None else {}
        assert entry.metadata_ == expected

    db.reset_mock()
    invalid_requests = (
        "",
        "   ",
        "req-123\n",
        "req\r\n123",
        "req with space",
        "alice@example.com",
        "Bearer=secret",
        "a" * 129,
    )
    for bad_req in invalid_requests:
        with pytest.raises(ValueError, match="Invalid metadata"):
            await AuditService.record_event(
                db,
                action="AUTH_LOGIN_SUCCESS",
                entity_type="user",
                actor_id=uid,
                actor_role=AuditActorRole.ADMIN,
                request_id=bad_req,
            )

    db.add.assert_not_called()
    db.flush.assert_not_awaited()


async def test_auth_refresh_rate_limited_metadata_validation() -> None:
    """AUTH_REFRESH_RATE_LIMITED validates retry_after_seconds and rejects invalid metadata."""
    db = _make_mock_db()

    for valid_seconds in (1, 42, 86_400):
        entry = await AuditService.record_event(
            db,
            action="AUTH_REFRESH_RATE_LIMITED",
            entity_type="auth",
            actor_id=None,
            actor_role=AuditActorRole.SYSTEM,
            metadata={"retry_after_seconds": valid_seconds},
            ip_address=" 2001:0db8::1 ",
            request_id="req-refresh-rl-1",
        )
        assert entry.action == "AUTH_REFRESH_RATE_LIMITED"
        assert entry.actor_role == "SYSTEM"
        assert entry.actor_id is None
        assert entry.ip_address == "2001:db8::1"
        assert entry.metadata_ == {
            "retry_after_seconds": valid_seconds,
            "request_id": "req-refresh-rl-1",
        }

    db.reset_mock()
    invalid_payloads: list[dict[str, object] | None] = [
        None,
        {},
        {"retry_after_seconds": 0},
        {"retry_after_seconds": -5},
        {"retry_after_seconds": 86_401},
        {"retry_after_seconds": True},
        {"retry_after_seconds": 1.5},
        {"retry_after_seconds": "42"},
        {"retry_after_seconds": 42, "extra_field": "forbidden"},
        {"retry_after_seconds": 42, "request_id": "bad req id"},
    ]
    for payload in invalid_payloads:
        with pytest.raises(ValueError, match="Invalid metadata"):
            await AuditService.record_event(
                db,
                action="AUTH_REFRESH_RATE_LIMITED",
                entity_type="auth",
                actor_id=None,
                actor_role=AuditActorRole.SYSTEM,
                metadata=payload,
            )

    db.add.assert_not_called()
    db.flush.assert_not_awaited()


async def test_consumer_audit_event_schemas_and_sensitive_field_rejection() -> None:
    """Consumer audit events validate strict metadata and reject PIN/phone/secret keys."""
    db = _make_mock_db()
    admin_id = uuid.uuid4()
    consumer_id = uuid.uuid4()

    for action in (
        "CONSUMER_CREATED",
        "CONSUMER_ACTIVATED",
        "CONSUMER_DEACTIVATED",
        "CONSUMER_PHONE_REVEALED",
    ):
        entry = await AuditService.record_event(
            db,
            action=action,
            entity_type="consumer",
            actor_id=admin_id,
            actor_role="ADMIN",
            entity_id=consumer_id,
            request_id="req-cons-1",
        )
        assert entry.action == action
        assert entry.metadata_ == {"request_id": "req-cons-1"}

    upd = await AuditService.record_event(
        db,
        action="CONSUMER_UPDATED",
        entity_type="consumer",
        actor_id=admin_id,
        actor_role="ADMIN",
        entity_id=consumer_id,
        metadata={"updated_fields": [" full_name ", "meter_serial"]},
        request_id="req-cons-upd",
    )
    assert upd.metadata_ == {
        "updated_fields": ["full_name", "meter_serial"],
        "request_id": "req-cons-upd",
    }

    db.reset_mock()
    invalid_updated_payloads: list[dict[str, object] | None] = [
        None,
        {},
        {"updated_fields": []},
        {"updated_fields": [f"field_{i}" for i in range(21)]},
        {"updated_fields": ["InvalidField"]},
        {"updated_fields": ["+919876543210"]},
        {"updated_fields": ["full_name"], "old_value": "Alice"},
        {"updated_fields": ["full_name"], "demo_pin": "1234"},
    ]
    for payload in invalid_updated_payloads:
        with pytest.raises(ValueError, match="Invalid metadata"):
            await AuditService.record_event(
                db,
                action="CONSUMER_UPDATED",
                entity_type="consumer",
                actor_id=admin_id,
                actor_role="ADMIN",
                entity_id=consumer_id,
                metadata=payload,
            )

    for forbidden_key in (
        "demo_pin",
        "demo_pin_hash",
        "phone_number",
        "password",
        "token",
        "unexpected",
    ):
        with pytest.raises(ValueError, match="Invalid metadata"):
            await AuditService.record_event(
                db,
                action="CONSUMER_PHONE_REVEALED",
                entity_type="consumer",
                actor_id=admin_id,
                actor_role="ADMIN",
                entity_id=consumer_id,
                metadata={forbidden_key: "secret-val"},
            )

    db.add.assert_not_called()
    db.flush.assert_not_awaited()
