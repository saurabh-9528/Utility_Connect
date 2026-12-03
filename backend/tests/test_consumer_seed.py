"""Unit tests for the synthetic Consumer and BillingRecord seeder (mocked AsyncSession)."""

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import OperationalError

from app.core.security import verify_password
from app.modules.consumers.models import BillingRecord, BillingStatus, Consumer
from app.modules.consumers.schemas import normalize_consumer_number, normalize_phone_number
from app.modules.consumers.seed import (
    SYNTHETIC_CONSUMERS,
    SyntheticSeedSummary,
    main,
    seed_synthetic_data,
)


def _scalar_result(value: object) -> MagicMock:
    res = MagicMock()
    res.scalar_one_or_none.return_value = value
    return res


def test_synthetic_dataset_invariants() -> None:
    """Verify SYNTHETIC_CONSUMERS satisfies all schema, uniqueness, and status invariants."""
    assert len(SYNTHETIC_CONSUMERS) >= 5
    consumer_numbers = {normalize_consumer_number(c.consumer_number) for c in SYNTHETIC_CONSUMERS}
    phone_numbers = {normalize_phone_number(c.phone_number) for c in SYNTHETIC_CONSUMERS}
    assert len(consumer_numbers) == len(SYNTHETIC_CONSUMERS)
    assert len(phone_numbers) == len(SYNTHETIC_CONSUMERS)

    all_bill_numbers: set[str] = set()
    statuses_seen: set[BillingStatus] = set()
    total_bills = 0

    for spec in SYNTHETIC_CONSUMERS:
        assert 1 <= spec.expected_digit_count <= 12
        assert spec.demo_pin.isdigit() and 4 <= len(spec.demo_pin) <= 12
        periods_for_consumer: set[str] = set()
        for bill in spec.bills:
            total_bills += 1
            assert bill.bill_number not in all_bill_numbers
            all_bill_numbers.add(bill.bill_number)
            assert bill.billing_period not in periods_for_consumer
            periods_for_consumer.add(bill.billing_period)
            assert bill.previous_reading >= 0
            assert bill.current_reading >= bill.previous_reading
            assert bill.units_consumed == bill.current_reading - bill.previous_reading
            assert bill.amount_due >= 0
            statuses_seen.add(bill.status)

    assert total_bills >= len(SYNTHETIC_CONSUMERS)
    assert statuses_seen == {BillingStatus.PAID, BillingStatus.UNPAID, BillingStatus.OVERDUE}


async def test_seed_synthetic_data_fresh_database() -> None:
    """Fresh seed creates all Consumers and BillingRecords with is_sample_data=True."""
    db = AsyncMock()
    added_objects: list[object] = []

    def _add(obj: object) -> None:
        if isinstance(obj, Consumer) and obj.id is None:
            obj.id = uuid.uuid4()
        added_objects.append(obj)

    db.add = MagicMock(side_effect=_add)
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(side_effect=lambda *_args, **_kwargs: _scalar_result(None))

    summary = await seed_synthetic_data(db)

    expected_bills = sum(len(spec.bills) for spec in SYNTHETIC_CONSUMERS)
    assert summary == SyntheticSeedSummary(
        consumers_created=len(SYNTHETIC_CONSUMERS),
        consumers_skipped=0,
        bills_created=expected_bills,
        bills_skipped=0,
    )
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()

    added_consumers = [obj for obj in added_objects if isinstance(obj, Consumer)]
    added_bills = [obj for obj in added_objects if isinstance(obj, BillingRecord)]
    assert len(added_consumers) == len(SYNTHETIC_CONSUMERS)
    assert len(added_bills) == expected_bills

    for consumer, spec in zip(added_consumers, SYNTHETIC_CONSUMERS, strict=True):
        assert consumer.is_sample_data is True
        assert consumer.expected_digit_count == spec.expected_digit_count
        assert consumer.demo_pin_hash is not None
        assert consumer.demo_pin_hash.startswith("$argon2id$")
        assert verify_password(spec.demo_pin, consumer.demo_pin_hash) is True

    for bill in added_bills:
        assert bill.is_sample_data is True


async def test_seed_synthetic_data_idempotent_rerun_skips_all() -> None:
    """Re-running seeder when all sample consumers and bills exist creates nothing."""
    existing_by_number = {
        spec.consumer_number: Consumer(
            id=uuid.uuid4(),
            consumer_number=spec.consumer_number,
            full_name="Manually Adjusted Name",
            phone_number=spec.phone_number,
            demo_pin_hash="existing-hash",
            expected_digit_count=spec.expected_digit_count,
            address=spec.address,
            meter_serial=spec.meter_serial,
            tariff_category=spec.tariff_category,
            is_active=spec.is_active,
            is_sample_data=True,
        )
        for spec in SYNTHETIC_CONSUMERS
    }
    responses: list[MagicMock] = []
    for spec in SYNTHETIC_CONSUMERS:
        responses.append(_scalar_result(existing_by_number[spec.consumer_number]))
        for _ in spec.bills:
            responses.append(_scalar_result(uuid.uuid4()))

    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(side_effect=responses)

    summary = await seed_synthetic_data(db)

    expected_bills = sum(len(spec.bills) for spec in SYNTHETIC_CONSUMERS)
    assert summary == SyntheticSeedSummary(
        consumers_created=0,
        consumers_skipped=len(SYNTHETIC_CONSUMERS),
        bills_created=0,
        bills_skipped=expected_bills,
    )
    db.add.assert_not_called()
    db.commit.assert_awaited_once()
    for spec in SYNTHETIC_CONSUMERS:
        assert existing_by_number[spec.consumer_number].full_name == "Manually Adjusted Name"


async def test_seed_synthetic_data_never_touches_non_sample_consumer() -> None:
    """A non-sample consumer (is_sample_data=False) is skipped and receives no synthetic bills."""
    spec = SYNTHETIC_CONSUMERS[0]
    non_sample = Consumer(
        id=uuid.uuid4(),
        consumer_number=spec.consumer_number,
        full_name="Real Protected Record",
        phone_number=spec.phone_number,
        demo_pin_hash=None,
        expected_digit_count=5,
        address="Protected Address",
        meter_serial="MTR-REAL-1",
        tariff_category="DOMESTIC",
        is_active=True,
        is_sample_data=False,
    )

    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(return_value=_scalar_result(non_sample))

    summary = await seed_synthetic_data(db, specs=(spec,))

    assert summary == SyntheticSeedSummary(
        consumers_created=0,
        consumers_skipped=1,
        bills_created=0,
        bills_skipped=len(spec.bills),
    )
    assert non_sample.full_name == "Real Protected Record"
    assert non_sample.is_sample_data is False
    db.add.assert_not_called()
    db.commit.assert_awaited_once()


async def test_seed_synthetic_data_rolls_back_on_error() -> None:
    """Database failure mid-seed triggers rollback and propagates the error."""
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock(side_effect=OperationalError("INSERT", {}, Exception("db down")))
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(return_value=_scalar_result(None))

    with pytest.raises(OperationalError):
        await seed_synthetic_data(db, specs=(SYNTHETIC_CONSUMERS[0],))

    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


def test_seed_cli_main_success_and_db_error_handling(capsys: pytest.CaptureFixture[str]) -> None:
    """CLI reports counts on success and sanitizes SQLAlchemy errors on failure."""
    mock_db = AsyncMock()

    @asynccontextmanager
    async def _session_cm() -> object:
        yield mock_db

    with (
        patch("app.modules.consumers.seed.get_settings"),
        patch("app.modules.consumers.seed.get_session_factory", return_value=_session_cm),
        patch("app.modules.consumers.seed.dispose_engine", new=AsyncMock()) as mock_dispose,
        patch(
            "app.modules.consumers.seed.seed_synthetic_data",
            new=AsyncMock(
                return_value=SyntheticSeedSummary(
                    consumers_created=6,
                    consumers_skipped=0,
                    bills_created=12,
                    bills_skipped=0,
                )
            ),
        ),
    ):
        exit_code = main([])

    assert exit_code == 0
    mock_dispose.assert_awaited_once()
    out = capsys.readouterr().out
    assert "consumers_created=6" in out
    assert "bills_created=12" in out

    with (
        patch("app.modules.consumers.seed.get_settings"),
        patch("app.modules.consumers.seed.get_session_factory", return_value=_session_cm),
        patch("app.modules.consumers.seed.dispose_engine", new=AsyncMock()),
        patch(
            "app.modules.consumers.seed.seed_synthetic_data",
            new=AsyncMock(
                side_effect=OperationalError(
                    "SELECT",
                    {},
                    Exception("postgresql+asyncpg://secret@127.0.0.1:5433/db"),
                )
            ),
        ),
    ):
        err_code = main([])

    assert err_code == 1
    err = capsys.readouterr().err
    assert "OperationalError" in err
    assert "secret" not in err
