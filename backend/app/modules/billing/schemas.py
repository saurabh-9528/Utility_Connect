"""Pydantic schemas for read-only sample billing record lookups."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.modules.consumers.models import BillingStatus


class BillingRecordSummary(BaseModel):
    """Read-only summary of a Consumer's billing statement."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    consumer_id: uuid.UUID
    bill_number: str
    billing_period: str
    previous_reading: Decimal
    current_reading: Decimal
    units_consumed: Decimal
    amount_due: Decimal
    due_date: date
    status: BillingStatus
    is_sample_data: bool
    created_at: datetime
