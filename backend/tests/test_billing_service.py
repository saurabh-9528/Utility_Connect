"""Unit tests for read-only BillingService lookups (mocked AsyncSession)."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.modules.billing.service import BillingService
from app.modules.consumers.models import BillingRecord, BillingStatus


def _make_bill(
    *, period: str = "2026-11", status: BillingStatus = BillingStatus.UNPAID
) -> BillingRecord:
    return BillingRecord(
        id=uuid.uuid4(),
        consumer_id=uuid.uuid4(),
        bill_number=f"BILL-TEST-{period.replace('-', '')}",
        billing_period=period,
        previous_reading=Decimal("100.00"),
        current_reading=Decimal("150.00"),
        units_consumed=Decimal("50.00"),
        amount_due=Decimal("350.00"),
        due_date=date(2026, 12, 15),
        status=status.value,
        is_sample_data=True,
        created_at=datetime.now(UTC),
    )


async def test_get_latest_bill_for_consumer_returns_summary_or_none() -> None:
    bill = _make_bill()
    res_found = MagicMock()
    res_found.scalar_one_or_none.return_value = bill
    db = AsyncMock()
    db.execute = AsyncMock(return_value=res_found)

    summary = await BillingService.get_latest_bill_for_consumer(db, bill.consumer_id)
    assert summary is not None
    assert summary.bill_number == bill.bill_number
    assert summary.status == BillingStatus.UNPAID
    assert summary.is_sample_data is True

    res_empty = MagicMock()
    res_empty.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(return_value=res_empty)
    assert await BillingService.get_latest_bill_for_consumer(db, bill.consumer_id) is None


async def test_list_bills_for_consumer_filters_and_validates_bounds() -> None:
    bill = _make_bill(period="2026-10", status=BillingStatus.PAID)
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = [bill]
    res = MagicMock()
    res.scalars.return_value = scalars_mock

    db = AsyncMock()
    db.execute = AsyncMock(return_value=res)

    items = await BillingService.list_bills_for_consumer(
        db,
        bill.consumer_id,
        billing_period="2026-10",
        status=BillingStatus.PAID,
        limit=5,
    )
    assert len(items) == 1
    assert items[0].billing_period == "2026-10"
    assert items[0].status == BillingStatus.PAID

    with pytest.raises(ValueError, match="limit"):
        await BillingService.list_bills_for_consumer(db, bill.consumer_id, limit=0)

    with pytest.raises(ValueError, match="limit"):
        await BillingService.list_bills_for_consumer(db, bill.consumer_id, limit=51)

    with pytest.raises(ValueError, match="billing_period"):
        await BillingService.list_bills_for_consumer(db, bill.consumer_id, billing_period="   ")
