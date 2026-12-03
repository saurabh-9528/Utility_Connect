"""Append-only AuditService for recording security and operational audit events.

Append-only semantics are enforced at the application service layer in Phase 2:
`AuditService` exposes only `record_event(...)` and provides no update or delete
methods. `AuditService` flushes to the caller-supplied `AsyncSession` and never
commits, rolls back, or opens an independent session.
"""

import json
import math
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import redact_sensitive_text, sanitize_log_value
from app.modules.audit.models import AuditLog
from app.modules.audit.schemas import (
    EVENT_METADATA_SCHEMAS,
    MAX_METADATA_BYTES,
    MAX_METADATA_DEPTH,
    AuditActorRole,
    normalize_ip_address,
    validate_action_and_entity,
    validate_actor,
)

_AUDIT_REDACTED = "[REDACTED]"
_AUDIT_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "passwd",
        "pwd",
        "token",
        "access_token",
        "refresh_token",
        "token_hash",
        "jwt",
        "secret",
        "jwt_secret",
        "jwt_secret_previous",
        "authorization",
        "cookie",
        "set-cookie",
        "set_cookie",
        "credential",
        "credentials",
        "api_key",
        "x-api-key",
    }
)
_PHONE_RE = re.compile(r"(?<!\w)(\+?\d[\d\s-]{6,14}\d{4})(?!\w)")


def _mask_phone_numbers(text: str) -> str:
    """Mask phone numbers while preserving up to 4 trailing digits."""

    def _replace(match: re.Match[str]) -> str:
        raw = match.group(1)
        digits = re.sub(r"\D", "", raw)
        if len(digits) < 8:
            return raw
        prefix = "+" if raw.startswith("+") else ""
        return f"{prefix}{'*' * (len(digits) - 4)}{digits[-4:]}"

    return _PHONE_RE.sub(_replace, text)


def _validate_and_coerce_json_value(value: Any, *, depth: int) -> Any:
    """Enforce strict JSON-safe types and nesting depth without arbitrary str()/repr()."""
    if depth > MAX_METADATA_DEPTH:
        raise ValueError(f"Audit metadata exceeds maximum nesting depth of {MAX_METADATA_DEPTH}.")

    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("Audit metadata must not contain NaN or Infinity floats.")
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        utc_dt = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return utc_dt.isoformat()
    if isinstance(value, list | tuple):
        return [_validate_and_coerce_json_value(item, depth=depth + 1) for item in value]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("Audit metadata dictionary keys must be strings.")
            result[key] = _validate_and_coerce_json_value(item, depth=depth + 1)
        return result

    raise ValueError(f"Unsupported audit metadata value type: {type(value).__name__}.")


def _sanitize_audit_value(value: Any, key_hint: str | None = None) -> Any:
    """Recursively redact sensitive keys, tokens, emails, and phone numbers."""
    if key_hint is not None and key_hint.strip().lower() in _AUDIT_SENSITIVE_KEYS:
        return _AUDIT_REDACTED

    if isinstance(value, dict):
        return {k: _sanitize_audit_value(v, key_hint=k) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_audit_value(item) for item in value]
    if isinstance(value, str):
        redacted = redact_sensitive_text(value)
        return _mask_phone_numbers(redacted)
    return sanitize_log_value(value, key_hint=key_hint)


def prepare_audit_metadata(
    action: str,
    metadata: dict[str, Any] | None,
    *,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Apply 4-layer defense-in-depth validation and sanitization to audit metadata."""
    schema_cls = EVENT_METADATA_SCHEMAS.get(action)
    if schema_cls is None:
        raise ValueError(f"Unsupported audit action: {action!r}.")

    if metadata is not None and type(metadata) is not dict:
        raise ValueError("Audit metadata must be a plain dict or None.")

    raw_dict: dict[str, Any] = dict(metadata) if metadata is not None else {}
    if request_id is not None:
        if "request_id" in raw_dict and raw_dict["request_id"] != request_id:
            raise ValueError("Conflicting request_id values provided in metadata and argument.")
        raw_dict["request_id"] = request_id

    # Layer 2 & 4 (depth + strict JSON-safe types before Pydantic coercion)
    json_safe = _validate_and_coerce_json_value(raw_dict, depth=1)

    # Layer 1 (event-specific allowlist; forbids unknown keys)
    try:
        validated = schema_cls.model_validate(json_safe)
    except ValidationError as exc:
        raise ValueError(
            f"Invalid metadata for audit action {action}: {exc.error_count()} error(s)."
        ) from None

    dumped = validated.model_dump(mode="json", exclude_none=True)

    # Layer 3 (recursive sanitization & PII masking)
    sanitized: dict[str, Any] = _sanitize_audit_value(dumped)

    # Layer 4 (serialized byte size bound)
    serialized = json.dumps(sanitized, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(serialized) > MAX_METADATA_BYTES:
        raise ValueError(
            f"Audit metadata exceeds maximum serialized size of {MAX_METADATA_BYTES} bytes."
        )

    return sanitized


class AuditService:
    """Application service for recording immutable audit log entries."""

    @staticmethod
    async def record_event(
        db: AsyncSession,
        *,
        action: str,
        entity_type: str,
        actor_id: uuid.UUID | str | None = None,
        actor_role: AuditActorRole | str = AuditActorRole.SYSTEM,
        entity_id: uuid.UUID | str | None = None,
        metadata: dict[str, Any] | None = None,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> AuditLog:
        """Validate, sanitize, and flush an AuditLog entry to the caller's AsyncSession."""
        validated_action, validated_entity_type, validated_entity_id = validate_action_and_entity(
            action,
            entity_type,
            entity_id,
        )
        validated_role, validated_actor_id = validate_actor(actor_role, actor_id)
        sanitized_metadata = prepare_audit_metadata(
            validated_action,
            metadata,
            request_id=request_id,
        )
        normalized_ip = normalize_ip_address(ip_address)

        entry = AuditLog(
            actor_id=validated_actor_id,
            actor_role=validated_role.value,
            action=validated_action,
            entity_type=validated_entity_type,
            entity_id=validated_entity_id,
            metadata_=sanitized_metadata,
            ip_address=normalized_ip,
        )
        db.add(entry)
        await db.flush()
        return entry
