"""Pydantic schemas, actor roles, and event-specific metadata allowlists for AuditService."""

import ipaddress
import re
import uuid
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

ACTION_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,99}$")
ENTITY_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
REQUEST_ID_RE = r"^[A-Za-z0-9._:-]{1,128}$"

ENTITY_ID_MAX_LEN = 64
REQUEST_ID_MAX_LEN = 128
IP_ADDRESS_MAX_LEN = 45
MAX_METADATA_DEPTH = 5
MAX_METADATA_BYTES = 16_384


class AuditActorRole(StrEnum):
    """Authorized actor roles recorded in `audit_logs.actor_role`."""

    ADMIN = "ADMIN"
    STAFF = "STAFF"
    SYSTEM = "SYSTEM"
    ANONYMOUS = "ANONYMOUS"


class AuthLoginFailedReason(StrEnum):
    """Approved reason codes for `AUTH_LOGIN_FAILED` audit events."""

    INVALID_CREDENTIALS = "invalid_credentials"
    ACCOUNT_INACTIVE = "account_inactive"
    RATE_LIMITED = "rate_limited"


class _BaseEventMetadata(BaseModel):
    """Base metadata schema forbidding any unapproved keys."""

    model_config = ConfigDict(extra="forbid")

    request_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=REQUEST_ID_MAX_LEN,
        pattern=REQUEST_ID_RE,
    )


class AuthLoginSuccessMetadata(_BaseEventMetadata):
    """Approved metadata for `AUTH_LOGIN_SUCCESS`."""


class AuthLoginFailedMetadata(_BaseEventMetadata):
    """Approved metadata for `AUTH_LOGIN_FAILED`."""

    reason: AuthLoginFailedReason


class AuthTokenRefreshedMetadata(_BaseEventMetadata):
    """Approved metadata for `AUTH_TOKEN_REFRESHED`."""

    family_id: uuid.UUID


class AuthRefreshReuseDetectedMetadata(_BaseEventMetadata):
    """Approved metadata for `AUTH_REFRESH_REUSE_DETECTED`."""

    family_id: uuid.UUID


class AuthRefreshRateLimitedMetadata(_BaseEventMetadata):
    """Approved metadata for `AUTH_REFRESH_RATE_LIMITED`."""

    retry_after_seconds: int = Field(strict=True, ge=1, le=86_400)


class AuthLogoutMetadata(_BaseEventMetadata):
    """Approved metadata for `AUTH_LOGOUT`."""


class ConsumerCreatedMetadata(_BaseEventMetadata):
    """Approved metadata for `CONSUMER_CREATED`."""


class ConsumerUpdatedMetadata(_BaseEventMetadata):
    """Approved metadata for `CONSUMER_UPDATED` (field names only, never values)."""

    updated_fields: list[str] = Field(min_length=1, max_length=20)

    @field_validator("updated_fields", mode="after")
    @classmethod
    def validate_updated_fields(cls, value: list[str]) -> list[str]:
        """Ensure updated_fields contains valid snake_case field identifiers only."""
        cleaned: list[str] = []
        for field_name in value:
            stripped = field_name.strip()
            if not stripped or not ENTITY_TYPE_RE.fullmatch(stripped):
                raise ValueError("updated_fields must contain valid snake_case field names.")
            cleaned.append(stripped)
        return cleaned


class ConsumerActivatedMetadata(_BaseEventMetadata):
    """Approved metadata for `CONSUMER_ACTIVATED`."""


class ConsumerDeactivatedMetadata(_BaseEventMetadata):
    """Approved metadata for `CONSUMER_DEACTIVATED`."""


class ConsumerPhoneRevealedMetadata(_BaseEventMetadata):
    """Approved metadata for `CONSUMER_PHONE_REVEALED`."""


class ReadingSubmittedMetadata(_BaseEventMetadata):
    """Approved metadata for `READING_SUBMITTED`."""


class ReadingApprovedMetadata(_BaseEventMetadata):
    """Approved metadata for `READING_APPROVED`."""


class ReadingCorrectedMetadata(_BaseEventMetadata):
    """Approved metadata for `READING_CORRECTED`."""


class ReadingRejectedMetadata(_BaseEventMetadata):
    """Approved metadata for `READING_REJECTED`."""


class GrievanceCreatedMetadata(_BaseEventMetadata):
    """Approved metadata for `GRIEVANCE_CREATED`."""


class GrievanceAssignedMetadata(_BaseEventMetadata):
    """Approved metadata for `GRIEVANCE_ASSIGNED`."""


class GrievanceStatusChangedMetadata(_BaseEventMetadata):
    """Approved metadata for `GRIEVANCE_STATUS_CHANGED`."""


class GrievanceCommentAddedMetadata(_BaseEventMetadata):
    """Approved metadata for `GRIEVANCE_COMMENT_ADDED`."""


class NotificationDispatchedMetadata(_BaseEventMetadata):
    """Approved metadata for `NOTIFICATION_DISPATCHED`."""


class NotificationFailedMetadata(_BaseEventMetadata):
    """Approved metadata for `NOTIFICATION_FAILED`."""


class QRGeneratedMetadata(_BaseEventMetadata):
    """Approved metadata for `QR_GENERATED`."""


class AnalyticsCsvExportedMetadata(_BaseEventMetadata):
    """Approved metadata for `ANALYTICS_CSV_EXPORTED`."""


EVENT_METADATA_SCHEMAS: dict[str, type[_BaseEventMetadata]] = {
    "AUTH_LOGIN_SUCCESS": AuthLoginSuccessMetadata,
    "AUTH_LOGIN_FAILED": AuthLoginFailedMetadata,
    "AUTH_TOKEN_REFRESHED": AuthTokenRefreshedMetadata,
    "AUTH_REFRESH_REUSE_DETECTED": AuthRefreshReuseDetectedMetadata,
    "AUTH_REFRESH_RATE_LIMITED": AuthRefreshRateLimitedMetadata,
    "AUTH_LOGOUT": AuthLogoutMetadata,
    "CONSUMER_CREATED": ConsumerCreatedMetadata,
    "CONSUMER_UPDATED": ConsumerUpdatedMetadata,
    "CONSUMER_ACTIVATED": ConsumerActivatedMetadata,
    "CONSUMER_DEACTIVATED": ConsumerDeactivatedMetadata,
    "CONSUMER_PHONE_REVEALED": ConsumerPhoneRevealedMetadata,
    "READING_SUBMITTED": ReadingSubmittedMetadata,
    "READING_APPROVED": ReadingApprovedMetadata,
    "READING_CORRECTED": ReadingCorrectedMetadata,
    "READING_REJECTED": ReadingRejectedMetadata,
    "GRIEVANCE_CREATED": GrievanceCreatedMetadata,
    "GRIEVANCE_ASSIGNED": GrievanceAssignedMetadata,
    "GRIEVANCE_STATUS_CHANGED": GrievanceStatusChangedMetadata,
    "GRIEVANCE_COMMENT_ADDED": GrievanceCommentAddedMetadata,
    "NOTIFICATION_DISPATCHED": NotificationDispatchedMetadata,
    "NOTIFICATION_FAILED": NotificationFailedMetadata,
    "QR_GENERATED": QRGeneratedMetadata,
    "ANALYTICS_CSV_EXPORTED": AnalyticsCsvExportedMetadata,
}


def normalize_ip_address(raw_ip: str | None) -> str | None:
    """Normalize IPv4/IPv6 strings via `ipaddress.ip_address`; return None if invalid."""
    if raw_ip is None:
        return None
    stripped = raw_ip.strip()
    if not stripped:
        return None
    try:
        normalized = str(ipaddress.ip_address(stripped))
    except ValueError:
        return None
    if len(normalized) > IP_ADDRESS_MAX_LEN:
        return None
    return normalized


def validate_actor(
    actor_role: AuditActorRole | str,
    actor_id: uuid.UUID | str | None,
) -> tuple[AuditActorRole, uuid.UUID | None]:
    """Validate actor role and actor_id consistency."""
    try:
        role = AuditActorRole(str(actor_role))
    except ValueError:
        raise ValueError(f"Unsupported audit actor_role: {actor_role!r}.") from None

    parsed_id: uuid.UUID | None = None
    if actor_id is not None:
        if isinstance(actor_id, uuid.UUID):
            parsed_id = actor_id
        elif isinstance(actor_id, str):
            try:
                parsed_id = uuid.UUID(actor_id)
            except ValueError:
                raise ValueError("actor_id must be a valid UUID.") from None
        else:
            raise ValueError("actor_id must be a UUID or None.")

    if role in (AuditActorRole.ADMIN, AuditActorRole.STAFF) and parsed_id is None:
        raise ValueError(f"actor_id is required when actor_role is {role.value}.")

    return role, parsed_id


def validate_action_and_entity(
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | str | None,
) -> tuple[str, str, str | None]:
    """Validate action, entity_type, and entity_id conventions."""
    if not isinstance(action, str) or not ACTION_RE.fullmatch(action):
        raise ValueError(
            "action must be uppercase domain-prefixed snake_case (2-100 chars)."
        )
    if not isinstance(entity_type, str) or not ENTITY_TYPE_RE.fullmatch(entity_type):
        raise ValueError("entity_type must be lowercase snake_case (2-64 chars).")

    normalized_entity_id: str | None = None
    if entity_id is not None:
        if isinstance(entity_id, uuid.UUID):
            normalized_entity_id = str(entity_id)
        elif isinstance(entity_id, str):
            stripped = entity_id.strip()
            if not stripped:
                raise ValueError("entity_id must not be empty when provided.")
            normalized_entity_id = stripped
        else:
            raise ValueError("entity_id must be a string, UUID, or None.")

        if len(normalized_entity_id) > ENTITY_ID_MAX_LEN:
            raise ValueError(f"entity_id must not exceed {ENTITY_ID_MAX_LEN} characters.")

    return action, entity_type, normalized_entity_id
