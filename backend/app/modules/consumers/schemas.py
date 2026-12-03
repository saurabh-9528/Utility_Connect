"""Pydantic schemas, normalization helpers, and phone masking for Consumer Management."""

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

_CONSUMER_NUMBER_RE = re.compile(r"^[A-Z0-9-]+$")
_CONSUMER_NUMBER_MIN_LEN = 3
_CONSUMER_NUMBER_MAX_LEN = 32

_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
_DEMO_PIN_RE = re.compile(r"^\d{4,12}$")

# Assigned ITU-T E.164 international calling codes (prefix-free; longest-prefix matched).
_ITU_CALLING_CODES = frozenset(
    {
        # 1-digit
        "1", "7",
        # 2-digit
        "20", "27", "30", "31", "32", "33", "34", "36", "39",
        "40", "41", "43", "44", "45", "46", "47", "48", "49",
        "51", "52", "53", "54", "55", "56", "57", "58",
        "60", "61", "62", "63", "64", "65", "66",
        "81", "82", "84", "86",
        "90", "91", "92", "93", "94", "95", "98",
        # 3-digit
        "211", "212", "213", "216", "218",
        "220", "221", "222", "223", "224", "225", "226", "227", "228", "229",
        "230", "231", "232", "233", "234", "235", "236", "237", "238", "239",
        "240", "241", "242", "243", "244", "245", "246", "247", "248", "249",
        "250", "251", "252", "253", "254", "255", "256", "257", "258",
        "260", "261", "262", "263", "264", "265", "266", "267", "268", "269",
        "290", "291", "297", "298", "299",
        "350", "351", "352", "353", "354", "355", "356", "357", "358", "359",
        "370", "371", "372", "373", "374", "375", "376", "377", "378",
        "380", "381", "382", "383", "385", "386", "387", "389",
        "420", "421", "423",
        "500", "501", "502", "503", "504", "505", "506", "507", "508", "509",
        "590", "591", "592", "593", "594", "595", "596", "597", "598", "599",
        "670", "672", "673", "674", "675", "676", "677", "678", "679",
        "680", "681", "682", "683", "685", "686", "687", "688", "689",
        "690", "691", "692",
        "800", "808", "850", "852", "853", "855", "856", "870", "878",
        "880", "881", "882", "883", "886", "888",
        "960", "961", "962", "963", "964", "965", "966", "967", "968",
        "970", "971", "972", "973", "974", "975", "976", "977",
        "992", "993", "994", "995", "996", "998",
    }
)


def normalize_consumer_number(value: Any) -> str:
    """Trim whitespace, uppercase, and validate consumer_number format and bounds."""
    if not isinstance(value, str):
        raise ValueError("consumer_number must be a string.")
    normalized = value.strip().upper()
    if (
        len(normalized) < _CONSUMER_NUMBER_MIN_LEN
        or len(normalized) > _CONSUMER_NUMBER_MAX_LEN
    ):
        raise ValueError(
            f"consumer_number must be between {_CONSUMER_NUMBER_MIN_LEN} "
            f"and {_CONSUMER_NUMBER_MAX_LEN} characters."
        )
    if not _CONSUMER_NUMBER_RE.fullmatch(normalized):
        raise ValueError(
            "consumer_number may contain only uppercase letters, digits, and hyphens."
        )
    return normalized


def normalize_phone_number(value: Any) -> str:
    """Strip surrounding whitespace, remove spaces/hyphens, and validate strict E.164."""
    if not isinstance(value, str):
        raise ValueError("phone_number must be a string.")
    stripped = value.strip()
    if "(" in stripped or ")" in stripped:
        raise ValueError("phone_number must not contain parentheses.")
    normalized = stripped.replace(" ", "").replace("-", "")
    if not _E164_RE.fullmatch(normalized):
        raise ValueError("phone_number must be a valid E.164 number (e.g. +919876543210).")
    return normalized


def mask_phone_number(phone: str) -> str:
    """Mask middle digits of an E.164 phone number while preserving calling code and last 4."""
    if not _E164_RE.fullmatch(phone):
        return "*" * len(phone) if len(phone) <= 4 else f"{'*' * (len(phone) - 4)}{phone[-4:]}"

    digits = phone[1:]
    for cc_len in (3, 2, 1):
        cc = digits[:cc_len]
        if cc in _ITU_CALLING_CODES:
            subscriber = digits[cc_len:]
            if len(subscriber) <= 4:
                return f"+{cc}{'*' * len(subscriber)}"
            return f"+{cc}{'*' * (len(subscriber) - 4)}{subscriber[-4:]}"

    # Unrecognized calling code: fail safely without exposing prefix digits
    return f"{'*' * (len(phone) - 4)}{phone[-4:]}"


def _validate_non_empty_text(value: Any, *, field_name: str, max_length: int) -> str:
    """Strip surrounding whitespace and enforce non-empty bounded string length."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be empty.")
    if len(stripped) > max_length:
        raise ValueError(f"{field_name} must not exceed {max_length} characters.")
    return stripped


class ConsumerCreate(BaseModel):
    """Request payload for `POST /api/v1/consumers`."""

    model_config = ConfigDict(extra="forbid")

    consumer_number: str
    full_name: str
    phone_number: str
    address: str
    meter_serial: str
    tariff_category: str
    expected_digit_count: int | None = Field(default=None, strict=True, ge=1, le=12)
    demo_pin: str | None = None
    is_sample_data: StrictBool = False

    @field_validator("consumer_number", mode="before")
    @classmethod
    def _validate_consumer_number(cls, value: Any) -> str:
        return normalize_consumer_number(value)

    @field_validator("phone_number", mode="before")
    @classmethod
    def _validate_phone_number(cls, value: Any) -> str:
        return normalize_phone_number(value)

    @field_validator("full_name", mode="before")
    @classmethod
    def _validate_full_name(cls, value: Any) -> str:
        return _validate_non_empty_text(value, field_name="full_name", max_length=150)

    @field_validator("address", mode="before")
    @classmethod
    def _validate_address(cls, value: Any) -> str:
        return _validate_non_empty_text(value, field_name="address", max_length=500)

    @field_validator("meter_serial", mode="before")
    @classmethod
    def _validate_meter_serial(cls, value: Any) -> str:
        return _validate_non_empty_text(value, field_name="meter_serial", max_length=64)

    @field_validator("tariff_category", mode="before")
    @classmethod
    def _validate_tariff_category(cls, value: Any) -> str:
        return _validate_non_empty_text(value, field_name="tariff_category", max_length=50)

    @field_validator("demo_pin", mode="before")
    @classmethod
    def _validate_demo_pin(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not _DEMO_PIN_RE.fullmatch(value):
            raise ValueError("demo_pin must be 4 to 12 numeric digits.")
        return value


class ConsumerUpdate(BaseModel):
    """Partial update payload for `PATCH /api/v1/consumers/{consumer_id}`."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = None
    phone_number: str | None = None
    address: str | None = None
    meter_serial: str | None = None
    tariff_category: str | None = None
    expected_digit_count: int | None = Field(default=None, strict=True, ge=1, le=12)
    is_sample_data: StrictBool | None = None

    @field_validator("phone_number", mode="before")
    @classmethod
    def _validate_phone_number(cls, value: Any) -> str | None:
        if value is None:
            return None
        return normalize_phone_number(value)

    @field_validator("full_name", mode="before")
    @classmethod
    def _validate_full_name(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _validate_non_empty_text(value, field_name="full_name", max_length=150)

    @field_validator("address", mode="before")
    @classmethod
    def _validate_address(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _validate_non_empty_text(value, field_name="address", max_length=500)

    @field_validator("meter_serial", mode="before")
    @classmethod
    def _validate_meter_serial(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _validate_non_empty_text(value, field_name="meter_serial", max_length=64)

    @field_validator("tariff_category", mode="before")
    @classmethod
    def _validate_tariff_category(cls, value: Any) -> str | None:
        if value is None:
            return None
        return _validate_non_empty_text(value, field_name="tariff_category", max_length=50)

    @model_validator(mode="after")
    def _validate_non_empty_and_non_null_fields(self) -> "ConsumerUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided for update.")
        non_nullable = (
            "full_name",
            "phone_number",
            "address",
            "meter_serial",
            "tariff_category",
            "is_sample_data",
        )
        for field_name in non_nullable:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} must not be null.")
        return self


class ConsumerResponse(BaseModel):
    """Publicly safe consumer profile with masked phone number and no PIN/hash."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    consumer_number: str
    full_name: str
    phone_number: str
    address: str
    meter_serial: str
    tariff_category: str
    expected_digit_count: int | None
    is_active: bool
    is_sample_data: bool
    has_demo_pin: bool
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="before")
    @classmethod
    def _derive_masked_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            payload = dict(data)
            raw_phone = payload.get("phone_number")
            if isinstance(raw_phone, str):
                payload["phone_number"] = mask_phone_number(raw_phone)
            if "has_demo_pin" not in payload:
                payload["has_demo_pin"] = bool(payload.get("demo_pin_hash"))
            payload.pop("demo_pin_hash", None)
            payload.pop("demo_pin", None)
            return payload

        if hasattr(data, "phone_number") and hasattr(data, "id"):
            return {
                "id": data.id,
                "consumer_number": data.consumer_number,
                "full_name": data.full_name,
                "phone_number": mask_phone_number(data.phone_number),
                "address": data.address,
                "meter_serial": data.meter_serial,
                "tariff_category": data.tariff_category,
                "expected_digit_count": data.expected_digit_count,
                "is_active": data.is_active,
                "is_sample_data": data.is_sample_data,
                "has_demo_pin": bool(getattr(data, "demo_pin_hash", None)),
                "created_at": data.created_at,
                "updated_at": data.updated_at,
            }
        return data


class ConsumerListResponse(BaseModel):
    """Paginated list of ConsumerResponse items."""

    items: list[ConsumerResponse]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)


class ConsumerPhoneRevealResponse(BaseModel):
    """Response for the audited ADMIN-only phone-number reveal endpoint."""

    consumer_id: uuid.UUID
    phone_number: str
