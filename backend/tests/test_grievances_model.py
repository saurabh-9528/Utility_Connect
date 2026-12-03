"""Metadata unit tests for Grievance and GrievanceEvent ORM models."""

from sqlalchemy import CheckConstraint

from app.modules.grievances.models import Grievance, GrievanceEvent


def test_grievance_model_metadata_and_constraints() -> None:
    table = Grievance.__table__
    assert table.name == "grievances"
    assert {
        "id",
        "ticket_id",
        "consumer_id",
        "related_reading_id",
        "category",
        "description",
        "attachment_path",
        "status",
        "priority",
        "assigned_to",
        "resolved_at",
        "created_at",
        "updated_at",
    }.issubset(table.columns.keys())

    fk_targets = {(fk.column.table.name, fk.ondelete) for fk in table.foreign_keys}
    assert fk_targets == {
        ("consumers", "RESTRICT"),
        ("meter_readings", "SET NULL"),
        ("users", "SET NULL"),
    }

    ck_names = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
    assert {
        "ck_grievances_category_valid",
        "ck_grievances_status_valid",
        "ck_grievances_priority_valid",
    }.issubset(ck_names)


def test_grievance_event_model_metadata_and_constraints() -> None:
    table = GrievanceEvent.__table__
    assert table.name == "grievance_events"
    assert {
        "id",
        "grievance_id",
        "actor_type",
        "actor_id",
        "event_type",
        "old_value",
        "new_value",
        "note",
        "is_internal",
        "created_at",
    }.issubset(table.columns.keys())

    fks = list(table.foreign_keys)
    assert len(fks) == 1
    assert fks[0].column.table.name == "grievances"
    assert fks[0].ondelete == "CASCADE"

    ck_names = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
    assert {
        "ck_grievance_events_actor_type_valid",
        "ck_grievance_events_event_type_valid",
    }.issubset(ck_names)
