"""Unit tests for Consumer Pydantic schemas, normalizers, and phone masking."""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.modules.consumers.models import Consumer
from app.modules.consumers.schemas import (
    ConsumerCreate,
    ConsumerListResponse,
    ConsumerPhoneRevealResponse,
    ConsumerResponse,
    ConsumerUpdate,
    mask_phone_number,
    normalize_consumer_number,
    normalize_phone_number,
)


def _valid_create_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "consumer_number": "uc-100045",
        "full_name": "Aarav Sharma",
        "phone_number": "+919876543210",
        "address": "12 MG Road, Sector 4",
        "meter_serial": "MTR-9001",
        "tariff_category": "DOMESTIC",
    }
    payload.update(overrides)
    return payload


def test_normalize_consumer_number_and_invalid_cases() -> None:
    """consumer_number trims/uppercases and rejects invalid chars or out-of-bounds lengths."""
    assert normalize_consumer_number("  uc-100045 \t") == "UC-100045"
    assert normalize_consumer_number("abc") == "ABC"
    assert len(normalize_consumer_number("A" * 32)) == 32

    for bad in ("", "  ", "ab", "A" * 33, "UC 100", "UC_100", "UC@100"):
        with pytest.raises(ValueError):
            normalize_consumer_number(bad)


def test_normalize_phone_number_strict_e164_and_no_parentheses() -> None:
    """Phone normalization strips spaces/hyphens only and rejects parentheses or non-E.164."""
    assert normalize_phone_number("  +91 98765-43210 ") == "+919876543210"
    assert normalize_phone_number("+1-415-555-1234") == "+14155551234"
    assert normalize_phone_number("+12345678") == "+12345678"

    for bad in (
        "",
        "9876543210",
        "+0123456789",
        "+1234567",
        "+1234567890123456",
        "+1 (415) 555-1234",
        "+91(987)6543210",
        "+91abc1234567",
    ):
        with pytest.raises(ValueError):
            normalize_phone_number(bad)


def test_mask_phone_number_preserves_prefix_and_last_four() -> None:
    """mask_phone_number preserves calling code (+1, +44, +91, +971) and last 4 safely."""
    assert mask_phone_number("+14155551234") == "+1******1234"
    assert mask_phone_number("+447911123456") == "+44******3456"
    assert mask_phone_number("+919876543210") == "+91******3210"
    assert mask_phone_number("+971501234567") == "+971*****4567"

    # Unrecognized calling code and invalid/short numbers fail safely
    masked_unknown_cc = mask_phone_number("+99912345678")
    assert masked_unknown_cc == "********5678"
    assert "+999" not in masked_unknown_cc
    assert mask_phone_number("12345") == "*2345"
    assert mask_phone_number("123") == "***"


def test_consumer_create_valid_bounds_demo_pin_and_unknown_fields() -> None:
    """ConsumerCreate validates required fields, bounds, optional demo_pin, and forbids extras."""
    created = ConsumerCreate(**_valid_create_payload())  # type: ignore[arg-type]
    assert created.consumer_number == "UC-100045"
    assert created.phone_number == "+919876543210"
    assert created.demo_pin is None
    assert created.expected_digit_count is None
    assert created.is_sample_data is False

    with_pin = ConsumerCreate(
        **_valid_create_payload(  # type: ignore[arg-type]
            expected_digit_count=6,
            demo_pin="1234",
            is_sample_data=True,
        )
    )
    assert with_pin.demo_pin == "1234"
    assert with_pin.expected_digit_count == 6
    assert with_pin.is_sample_data is True
    assert ConsumerCreate(
        **_valid_create_payload(demo_pin="123456789012")  # type: ignore[arg-type]
    ).demo_pin == "123456789012"

    # Invalid expected_digit_count, demo_pin, missing required, or unknown fields
    for bad_kwargs in (
        {"expected_digit_count": 0},
        {"expected_digit_count": 13},
        {"expected_digit_count": True},
        {"demo_pin": "123"},
        {"demo_pin": "1234567890123"},
        {"demo_pin": "12ab"},
        {"demo_pin": " 1234 "},
        {"full_name": "   "},
        {"full_name": "x" * 151},
        {"address": "x" * 501},
        {"meter_serial": "x" * 65},
        {"tariff_category": "x" * 51},
        {"unknown_field": "nope"},
    ):
        with pytest.raises(ValidationError):
            ConsumerCreate(**_valid_create_payload(**bad_kwargs))  # type: ignore[arg-type]

    for bad_bool in ("true", "false", 1, 0):
        with pytest.raises(ValidationError):
            ConsumerCreate(**_valid_create_payload(is_sample_data=bad_bool))  # type: ignore[arg-type]

    # Missing required field
    incomplete = _valid_create_payload()
    del incomplete["address"]
    with pytest.raises(ValidationError):
        ConsumerCreate(**incomplete)  # type: ignore[arg-type]


def test_consumer_update_partial_and_forbidden_fields() -> None:
    """ConsumerUpdate supports partial PATCH, rejects empty/null/unknown/is_active/demo_pin."""
    upd = ConsumerUpdate(full_name="  Priya Verma ", phone_number="+91 98765-00001")
    assert upd.full_name == "Priya Verma"
    assert upd.phone_number == "+919876500001"
    assert upd.model_dump(exclude_unset=True) == {
        "full_name": "Priya Verma",
        "phone_number": "+919876500001",
    }

    # Clearing nullable expected_digit_count is permitted
    clear_digits = ConsumerUpdate(expected_digit_count=None)
    assert clear_digits.model_fields_set == {"expected_digit_count"}
    assert clear_digits.expected_digit_count is None

    # Empty update rejected
    with pytest.raises(ValidationError):
        ConsumerUpdate()

    # Non-nullable field set to None rejected
    with pytest.raises(ValidationError):
        ConsumerUpdate(full_name=None)

    # Strict boolean validation on is_sample_data
    assert ConsumerUpdate(is_sample_data=True).is_sample_data is True
    assert ConsumerUpdate(is_sample_data=False).is_sample_data is False
    for bad_bool in ("true", "false", 1, 0):
        with pytest.raises(ValidationError):
            ConsumerUpdate(is_sample_data=bad_bool)  # type: ignore[arg-type]

    # Forbidden fields rejected
    for forbidden in (
        {"is_active": False},
        {"demo_pin": "1234"},
        {"demo_pin_hash": "$argon2id$hash"},
        {"consumer_number": "UC-999"},
        {"extra": "x"},
    ):
        with pytest.raises(ValidationError):
            ConsumerUpdate(**forbidden)  # type: ignore[arg-type]


def test_consumer_response_masks_phone_derives_has_demo_pin_and_excludes_hashes() -> None:
    """ConsumerResponse masks phone, derives has_demo_pin, and never exposes PIN/hash."""
    now = datetime.now(UTC)
    orm_with_pin = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-100045",
        full_name="Aarav Sharma",
        phone_number="+919876543210",
        demo_pin_hash="$argon2id$v=19$m=65536$secret_hash",
        expected_digit_count=6,
        address="12 MG Road",
        meter_serial="MTR-9001",
        tariff_category="DOMESTIC",
        is_active=True,
        is_sample_data=True,
        created_at=now,
        updated_at=now,
    )
    resp = ConsumerResponse.model_validate(orm_with_pin)
    dumped = resp.model_dump()
    assert dumped["phone_number"] == "+91******3210"
    assert dumped["has_demo_pin"] is True
    assert "demo_pin" not in dumped
    assert "demo_pin_hash" not in dumped
    assert "$argon2id$" not in resp.model_dump_json()

    orm_no_pin = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-100046",
        full_name="Meera Nair",
        phone_number="+919811112222",
        demo_pin_hash=None,
        expected_digit_count=None,
        address="44 Lake View",
        meter_serial="MTR-9002",
        tariff_category="COMMERCIAL",
        is_active=True,
        is_sample_data=False,
        created_at=now,
        updated_at=now,
    )
    resp_no_pin = ConsumerResponse.model_validate(orm_no_pin)
    assert resp_no_pin.has_demo_pin is False
    assert resp_no_pin.phone_number == "+91******2222"

    list_resp = ConsumerListResponse(items=[resp, resp_no_pin], total=2, page=1, page_size=20)
    assert list_resp.total == 2
    assert list_resp.page == 1
    assert list_resp.page_size == 20
    assert len(list_resp.items) == 2

    with pytest.raises(ValidationError):
        ConsumerListResponse(items=[], total=0, page=0, page_size=20)
    with pytest.raises(ValidationError):
        ConsumerListResponse(items=[], total=0, page=1, page_size=101)

    reveal = ConsumerPhoneRevealResponse(consumer_id=orm_with_pin.id, phone_number="+919876543210")
    assert reveal.consumer_id == orm_with_pin.id
    assert reveal.phone_number == "+919876543210"


def test_consumer_response_raw_dict_validation_derives_has_demo_pin_and_excludes_hashes() -> None:
    """ConsumerResponse.model_validate(dict) masks phone, derives has_demo_pin, and strips PIN."""
    now = datetime.now(UTC)
    raw_with_hash = {
        "id": uuid.uuid4(),
        "consumer_number": "UC-200001",
        "full_name": "Raw Dict Consumer",
        "phone_number": "+971501234567",
        "demo_pin_hash": "$argon2id$v=19$m=65536$raw_secret_hash",
        "demo_pin": "1234",
        "address": "10 Palm Ave",
        "meter_serial": "MTR-777",
        "tariff_category": "DOMESTIC",
        "expected_digit_count": 7,
        "is_active": True,
        "is_sample_data": False,
        "created_at": now,
        "updated_at": now,
    }
    resp_with_pin = ConsumerResponse.model_validate(raw_with_hash)
    dumped = resp_with_pin.model_dump()
    assert dumped["phone_number"] == "+971*****4567"
    assert dumped["has_demo_pin"] is True
    assert "demo_pin" not in dumped
    assert "demo_pin_hash" not in dumped
    assert "$argon2id$" not in resp_with_pin.model_dump_json()

    raw_without_hash = dict(raw_with_hash, demo_pin_hash=None)
    raw_without_hash.pop("demo_pin")
    resp_without_pin = ConsumerResponse.model_validate(raw_without_hash)
    assert resp_without_pin.has_demo_pin is False
    assert "demo_pin_hash" not in resp_without_pin.model_dump()
