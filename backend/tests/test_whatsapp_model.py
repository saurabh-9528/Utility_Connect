"""Metadata unit tests for WhatsAppSession and WhatsAppMessage ORM models."""

from sqlalchemy import CheckConstraint, UniqueConstraint

from app.modules.whatsapp.models import WhatsAppMessage, WhatsAppSession


def test_whatsapp_session_model_metadata_and_fk() -> None:
    table = WhatsAppSession.__table__
    assert table.name == "whatsapp_sessions"
    assert {
        "id",
        "phone_number",
        "consumer_id",
        "current_state",
        "state_payload",
        "is_verified",
    }.issubset(table.columns.keys())

    fks = list(table.foreign_keys)
    assert len(fks) == 1
    assert fks[0].column.table.name == "consumers"
    assert fks[0].ondelete == "SET NULL"

    uq_cols = {
        tuple(c.columns.keys()) for c in table.constraints if isinstance(c, UniqueConstraint)
    }
    assert ("phone_number",) in uq_cols or table.c.phone_number.unique is True

    ck_names = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
    assert "ck_whatsapp_sessions_failed_attempts_non_negative" in ck_names


def test_whatsapp_message_model_metadata_and_constraints() -> None:
    table = WhatsAppMessage.__table__
    assert table.name == "whatsapp_messages"
    assert {
        "id",
        "wamid",
        "phone_number",
        "direction",
        "message_type",
        "content_summary",
        "status",
    }.issubset(table.columns.keys())
    assert table.c.wamid.nullable is True

    ck_names = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
    assert "ck_whatsapp_messages_direction_valid" in ck_names
    assert "ck_whatsapp_messages_message_type_valid" in ck_names
    assert "ck_whatsapp_messages_status_valid" in ck_names
