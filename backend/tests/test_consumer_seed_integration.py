"""Real PostgreSQL 16 integration tests for synthetic Consumer and BillingRecord seeding."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session_factory
from app.core.security import verify_password
from app.modules.consumers.models import BillingRecord, BillingStatus, Consumer
from app.modules.consumers.seed import (
    SYNTHETIC_CONSUMERS,
    SyntheticSeedSummary,
    seed_synthetic_data,
)


async def test_integration_synthetic_seed_fresh_and_idempotent_rerun(
    pg_session: AsyncSession,
) -> None:
    """Seeding creates all sample records, covers all bill statuses, and is idempotent."""
    summary_1 = await seed_synthetic_data(pg_session)
    expected_bills = sum(len(spec.bills) for spec in SYNTHETIC_CONSUMERS)

    assert summary_1 == SyntheticSeedSummary(
        consumers_created=len(SYNTHETIC_CONSUMERS),
        consumers_skipped=0,
        bills_created=expected_bills,
        bills_skipped=0,
    )

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        consumers = (
            (await verify_db.execute(select(Consumer).order_by(Consumer.consumer_number)))
            .scalars()
            .all()
        )
        assert len(consumers) == len(SYNTHETIC_CONSUMERS)
        by_num = {c.consumer_number: c for c in consumers}
        for spec in SYNTHETIC_CONSUMERS:
            row = by_num[spec.consumer_number]
            assert row.is_sample_data is True
            assert row.expected_digit_count == spec.expected_digit_count
            assert row.demo_pin_hash is not None
            assert row.demo_pin_hash.startswith("$argon2id$")
            assert verify_password(spec.demo_pin, row.demo_pin_hash) is True

        bills = (await verify_db.execute(select(BillingRecord))).scalars().all()
        assert len(bills) == expected_bills
        assert all(bill.is_sample_data is True for bill in bills)
        assert {bill.status for bill in bills} == {
            BillingStatus.PAID.value,
            BillingStatus.UNPAID.value,
            BillingStatus.OVERDUE.value,
        }

        # Simulate a manual edit to a sample consumer; re-running must not overwrite it.
        first = by_num[SYNTHETIC_CONSUMERS[0].consumer_number]
        first.full_name = "Manually Edited Sample Name"
        await verify_db.commit()

    async with session_factory() as rerun_db:
        summary_2 = await seed_synthetic_data(rerun_db)
        assert summary_2 == SyntheticSeedSummary(
            consumers_created=0,
            consumers_skipped=len(SYNTHETIC_CONSUMERS),
            bills_created=0,
            bills_skipped=expected_bills,
        )

    async with session_factory() as check_db:
        preserved = (
            await check_db.execute(
                select(Consumer).where(
                    Consumer.consumer_number == SYNTHETIC_CONSUMERS[0].consumer_number
                )
            )
        ).scalar_one()
        assert preserved.full_name == "Manually Edited Sample Name"
        assert (
            await check_db.execute(select(func.count(BillingRecord.id)))
        ).scalar_one() == expected_bills


async def test_integration_synthetic_seed_preserves_non_sample_records(
    pg_session: AsyncSession,
) -> None:
    """Pre-existing non-sample consumers are never overwritten or given synthetic bills."""
    colliding_spec = SYNTHETIC_CONSUMERS[0]
    non_sample = Consumer(
        id=uuid.uuid4(),
        consumer_number=colliding_spec.consumer_number,
        full_name="Non-Sample Existing Consumer",
        phone_number=colliding_spec.phone_number,
        demo_pin_hash=None,
        expected_digit_count=4,
        address="Original Non-Sample Address",
        meter_serial="MTR-ORIG-001",
        tariff_category="DOMESTIC",
        is_active=True,
        is_sample_data=False,
    )
    pg_session.add(non_sample)
    await pg_session.commit()

    session_factory = get_session_factory()
    async with session_factory() as seed_db:
        summary = await seed_synthetic_data(seed_db)

    expected_other_consumers = len(SYNTHETIC_CONSUMERS) - 1
    expected_other_bills = sum(len(spec.bills) for spec in SYNTHETIC_CONSUMERS[1:])
    assert summary == SyntheticSeedSummary(
        consumers_created=expected_other_consumers,
        consumers_skipped=1,
        bills_created=expected_other_bills,
        bills_skipped=len(colliding_spec.bills),
    )

    async with session_factory() as verify_db:
        persisted = (
            await verify_db.execute(select(Consumer).where(Consumer.id == non_sample.id))
        ).scalar_one()
        assert persisted.full_name == "Non-Sample Existing Consumer"
        assert persisted.is_sample_data is False
        assert persisted.demo_pin_hash is None
        attached_bills = (
            await verify_db.execute(
                select(func.count(BillingRecord.id)).where(
                    BillingRecord.consumer_id == non_sample.id
                )
            )
        ).scalar_one()
        assert attached_bills == 0
