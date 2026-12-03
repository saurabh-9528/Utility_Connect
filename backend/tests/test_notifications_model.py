"""Metadata unit tests for Notification ORM model."""

from sqlalchemy import CheckConstraint

from app.modules.notifications.models import Notification


def test_notification_model_metadata_and_constraints() -> None:
    table = Notification.__table__
    assert table.name == "notifications"
    assert {
        "id",
        "consumer_id",
        "event_type",
        "payload",
        "status",
        "attempts",
        "last_error",
        "created_at",
        "sent_at",
    }.issubset(table.columns.keys())

    fks = list(table.foreign_keys)
    assert len(fks) == 1
    assert fks[0].column.table.name == "consumers"
    assert fks[0].ondelete == "RESTRICT"

    ck_names = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
    assert {
        "ck_notifications_status_valid",
        "ck_notifications_attempts_non_negative",
    }.issubset(ck_names)
