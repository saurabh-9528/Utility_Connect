"""Unit tests for the meter-reading validation engine and system_settings loader."""

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from app.modules.readings.models import ReadingValidationStatus, SystemSetting
from app.modules.readings.validation import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    DEFAULT_MIN_HISTORY_COUNT,
    DEFAULT_SPIKE_MULTIPLIER,
    ReadingValidationConfig,
    evaluate_reading,
    load_validation_config,
)


def test_evaluate_reading_auto_approved_happy_path() -> None:
    status, reason = evaluate_reading(
        submitted_value=Decimal("100300"),
        ocr_extracted_value=Decimal("100300"),
        ocr_confidence=Decimal("0.92"),
        expected_digit_count=6,
        prior_verified_readings=[Decimal("100100"), Decimal("100200")],
        config=ReadingValidationConfig(),
    )
    assert status == ReadingValidationStatus.AUTO_APPROVED
    assert reason is None


def test_evaluate_reading_flags_all_anomalies() -> None:
    cfg = ReadingValidationConfig()
    priors = [Decimal("100100"), Decimal("100200")]

    # 1. Low OCR confidence
    s1, r1 = evaluate_reading(
        submitted_value=Decimal("100300"),
        ocr_extracted_value=Decimal("100300"),
        ocr_confidence=Decimal("0.84"),
        expected_digit_count=6,
        prior_verified_readings=priors,
        config=cfg,
    )
    assert s1 == ReadingValidationStatus.PENDING_REVIEW
    assert "confidence" in (r1 or "").lower()

    # 2. Manual override
    s2, _ = evaluate_reading(
        submitted_value=Decimal("100301"),
        ocr_extracted_value=Decimal("100300"),
        ocr_confidence=Decimal("0.95"),
        expected_digit_count=6,
        prior_verified_readings=priors,
        config=cfg,
    )
    assert s2 == ReadingValidationStatus.PENDING_REVIEW

    # 3. Unexpected digit count
    s3, _ = evaluate_reading(
        submitted_value=Decimal("12345"),
        ocr_extracted_value=Decimal("12345"),
        ocr_confidence=Decimal("0.95"),
        expected_digit_count=6,
        prior_verified_readings=priors,
        config=cfg,
    )
    assert s3 == ReadingValidationStatus.PENDING_REVIEW

    # 4. Cold-start (< 2 prior verified readings)
    s4, _ = evaluate_reading(
        submitted_value=Decimal("100300"),
        ocr_extracted_value=Decimal("100300"),
        ocr_confidence=Decimal("0.95"),
        expected_digit_count=6,
        prior_verified_readings=[Decimal("100200")],
        config=cfg,
    )
    assert s4 == ReadingValidationStatus.PENDING_REVIEW

    # 5. Decreasing / unchanged reading (monotonicity)
    s5_dec, _ = evaluate_reading(
        submitted_value=Decimal("100150"),
        ocr_extracted_value=Decimal("100150"),
        ocr_confidence=Decimal("0.95"),
        expected_digit_count=6,
        prior_verified_readings=priors,
        config=cfg,
    )
    s5_eq, _ = evaluate_reading(
        submitted_value=Decimal("100200"),
        ocr_extracted_value=Decimal("100200"),
        ocr_confidence=Decimal("0.95"),
        expected_digit_count=6,
        prior_verified_readings=priors,
        config=cfg,
    )
    assert s5_dec == ReadingValidationStatus.PENDING_REVIEW
    assert s5_eq == ReadingValidationStatus.PENDING_REVIEW

    # 6. Consumption spike (> 3x avg delta of 100 -> 301)
    s6, r6 = evaluate_reading(
        submitted_value=Decimal("100501"),
        ocr_extracted_value=Decimal("100501"),
        ocr_confidence=Decimal("0.95"),
        expected_digit_count=6,
        prior_verified_readings=priors,
        config=cfg,
    )
    assert s6 == ReadingValidationStatus.PENDING_REVIEW
    assert "spike" in (r6 or "").lower()


async def test_load_validation_config_uses_system_settings_with_safe_fallback() -> None:
    rows = [
        SystemSetting(
            key="ocr_confidence_threshold",
            value={"value": "0.90"},
            description="Min OCR confidence",
        ),
        SystemSetting(
            key="reading_spike_multiplier",
            value={"value": "2.5"},
            description="Max spike multiplier",
        ),
        SystemSetting(
            key="reading_min_history_count",
            value={"value": 3},
            description="Min history count",
        ),
    ]
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = rows
    res = MagicMock()
    res.scalars.return_value = scalars_mock
    db = AsyncMock()
    db.execute = AsyncMock(return_value=res)

    cfg = await load_validation_config(db)
    assert cfg.confidence_threshold == Decimal("0.90")
    assert cfg.spike_multiplier == Decimal("2.5")
    assert cfg.min_history_count == 3

    # Corrupt values fall back safely to defaults
    bad_rows = [
        SystemSetting(key="ocr_confidence_threshold", value={"value": "1.5"}, description="bad"),
        SystemSetting(key="reading_spike_multiplier", value={"value": "notnum"}, description="bad"),
        SystemSetting(key="reading_min_history_count", value={"value": 0}, description="bad"),
    ]
    scalars_mock.all.return_value = bad_rows
    cfg_fallback = await load_validation_config(db)
    assert cfg_fallback.confidence_threshold == DEFAULT_CONFIDENCE_THRESHOLD
    assert cfg_fallback.spike_multiplier == DEFAULT_SPIKE_MULTIPLIER
    assert cfg_fallback.min_history_count == DEFAULT_MIN_HISTORY_COUNT
