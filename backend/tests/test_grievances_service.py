"""Unit tests for ticket ID generator and grievance schemas."""

import re
import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.modules.grievances.models import GrievanceCategory, GrievanceStatus
from app.modules.grievances.schemas import (
    GrievanceCreate,
    GrievanceStatusUpdateRequest,
)
from app.modules.grievances.service import generate_ticket_id

_TICKET_RE = re.compile(r"^UC-GRV-\d{8}-[0-9A-HJ-NP-Z]{4}$")


def test_generate_ticket_id_format_and_utc_date() -> None:
    fixed = datetime(2026, 12, 3, 23, 30, 0, tzinfo=UTC)
    tickets = {generate_ticket_id(fixed) for _ in range(25)}
    for ticket in tickets:
        assert _TICKET_RE.fullmatch(ticket)
        assert ticket.startswith("UC-GRV-20261203-")
    assert len(tickets) > 1


def test_grievance_schemas_enforce_bounds() -> None:
    valid = GrievanceCreate(
        consumer_id=uuid.uuid4(),
        category=GrievanceCategory.HIGH_BILL,
        description="  Bill is double my normal usage.  ",
    )
    assert valid.description == "Bill is double my normal usage."

    with pytest.raises(ValidationError):
        GrievanceCreate(
            consumer_id=uuid.uuid4(),
            category=GrievanceCategory.HIGH_BILL,
            description="   ",
        )

    with pytest.raises(ValidationError):
        GrievanceStatusUpdateRequest(
            status=GrievanceStatus.RESOLVED,
            note="ok",
        )
