"""Metadata unit tests for MeterReading and SystemSetting ORM models."""

from sqlalchemy import CheckConstraint

from app.modules.readings.models import MeterReading, SystemSetting


def test_meter_reading_model_metadata_and_constraints() -> None:
    table = MeterReading.__table__
    assert table.name == "meter_readings"
    assert {
        "id",
        "consumer_id",
        "image_path",
        "ocr_extracted_value",
        "ocr_confidence",
        "consumer_confirmed_value",
        "final_verified_value",
        "validation_status",
        "flag_reason",
        "reviewed_by",
        "reviewed_at",
        "created_at",
    }.issubset(table.columns.keys())

    fk_targets = {(fk.column.table.name, fk.ondelete) for fk in table.foreign_keys}
    assert fk_targets == {("consumers", "RESTRICT"), ("users", "SET NULL")}

    ck_names = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
    assert {
        "ck_meter_readings_validation_status_valid",
        "ck_meter_readings_ocr_confidence_range",
        "ck_meter_readings_ocr_extracted_value_non_negative",
        "ck_meter_readings_consumer_confirmed_value_non_negative",
        "ck_meter_readings_final_verified_value_non_negative",
    }.issubset(ck_names)


def test_system_setting_model_metadata() -> None:
    table = SystemSetting.__table__
    assert table.name == "system_settings"
    assert {"key", "value", "description", "updated_by", "updated_at"}.issubset(
        table.columns.keys()
    )
    assert table.c.key.primary_key is True
    fks = list(table.foreign_keys)
    assert len(fks) == 1
    assert fks[0].column.table.name == "users"
    assert fks[0].ondelete == "SET NULL"
