"""Automated meter-reading validation engine backed by `system_settings` thresholds."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.readings.models import ReadingValidationStatus, SystemSetting

DEFAULT_CONFIDENCE_THRESHOLD = Decimal("0.85")
DEFAULT_SPIKE_MULTIPLIER = Decimal("3.0")
DEFAULT_MIN_HISTORY_COUNT = 2


@dataclass(frozen=True, slots=True)
class ReadingValidationConfig:
    """Validation thresholds loaded from `system_settings` with safe defaults."""

    confidence_threshold: Decimal = DEFAULT_CONFIDENCE_THRESHOLD
    spike_multiplier: Decimal = DEFAULT_SPIKE_MULTIPLIER
    min_history_count: int = DEFAULT_MIN_HISTORY_COUNT


def _parse_decimal_setting(raw: object, default: Decimal, *, min_val: Decimal) -> Decimal:
    if not isinstance(raw, dict):
        return default
    candidate = raw.get("value")
    if candidate is None:
        return default
    try:
        parsed = Decimal(str(candidate))
    except (InvalidOperation, ValueError):
        return default
    if parsed < min_val:
        return default
    return parsed


def _parse_int_setting(raw: object, default: int, *, min_val: int) -> int:
    if not isinstance(raw, dict):
        return default
    candidate = raw.get("value")
    if isinstance(candidate, bool) or not isinstance(candidate, int):
        return default
    return candidate if candidate >= min_val else default


async def load_validation_config(db: AsyncSession) -> ReadingValidationConfig:
    """Load reading validation thresholds from `system_settings` with safe defaults."""
    keys = (
        "ocr_confidence_threshold",
        "reading_spike_multiplier",
        "reading_min_history_count",
    )
    rows = (
        (await db.execute(select(SystemSetting).where(SystemSetting.key.in_(keys)))).scalars().all()
    )
    by_key = {row.key: row.value for row in rows}

    conf = _parse_decimal_setting(
        by_key.get("ocr_confidence_threshold"),
        DEFAULT_CONFIDENCE_THRESHOLD,
        min_val=Decimal("0"),
    )
    if conf > Decimal("1"):
        conf = DEFAULT_CONFIDENCE_THRESHOLD

    spike = _parse_decimal_setting(
        by_key.get("reading_spike_multiplier"),
        DEFAULT_SPIKE_MULTIPLIER,
        min_val=Decimal("1"),
    )
    min_hist = _parse_int_setting(
        by_key.get("reading_min_history_count"),
        DEFAULT_MIN_HISTORY_COUNT,
        min_val=1,
    )
    return ReadingValidationConfig(
        confidence_threshold=conf,
        spike_multiplier=spike,
        min_history_count=min_hist,
    )


def evaluate_reading(
    *,
    submitted_value: Decimal,
    ocr_extracted_value: Decimal | None,
    ocr_confidence: Decimal | None,
    expected_digit_count: int | None,
    prior_verified_readings: Sequence[Decimal],
    config: ReadingValidationConfig,
) -> tuple[ReadingValidationStatus, str | None]:
    """Evaluate a meter reading against OCR, digit count, monotonicity, and spike rules."""
    if ocr_confidence is None or ocr_confidence < config.confidence_threshold:
        return (
            ReadingValidationStatus.PENDING_REVIEW,
            "OCR confidence is below auto-approval threshold.",
        )

    if ocr_extracted_value is None or submitted_value != ocr_extracted_value:
        return (
            ReadingValidationStatus.PENDING_REVIEW,
            "Manual reading entry or OCR override requires review.",
        )

    if expected_digit_count is not None:
        integer_digits = str(int(submitted_value))
        if len(integer_digits) != expected_digit_count:
            return (
                ReadingValidationStatus.PENDING_REVIEW,
                "Reading digit count does not match expected meter digit count.",
            )

    if len(prior_verified_readings) < config.min_history_count:
        return (
            ReadingValidationStatus.PENDING_REVIEW,
            "Insufficient verified reading history for auto-approval.",
        )

    previous_reading = prior_verified_readings[-1]
    if submitted_value < previous_reading:
        return (
            ReadingValidationStatus.PENDING_REVIEW,
            "Submitted reading is lower than previous verified reading.",
        )
    if submitted_value == previous_reading:
        return (
            ReadingValidationStatus.PENDING_REVIEW,
            "Submitted reading is unchanged from previous verified reading.",
        )

    deltas = [
        prior_verified_readings[idx] - prior_verified_readings[idx - 1]
        for idx in range(1, len(prior_verified_readings))
        if prior_verified_readings[idx] > prior_verified_readings[idx - 1]
    ]
    if deltas:
        avg_delta = sum(deltas) / Decimal(len(deltas))
        current_delta = submitted_value - previous_reading
        if avg_delta > 0 and current_delta > (avg_delta * config.spike_multiplier):
            return (
                ReadingValidationStatus.PENDING_REVIEW,
                "Consumption spike exceeds configured threshold.",
            )

    return ReadingValidationStatus.AUTO_APPROVED, None
