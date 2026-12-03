"""Idempotent, deterministic synthetic data seeder for Consumers and BillingRecords."""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import DatabaseConnectionError, dispose_engine, get_session_factory
from app.core.security import hash_password
from app.modules.consumers.models import BillingRecord, BillingStatus, Consumer
from app.modules.consumers.schemas import normalize_consumer_number, normalize_phone_number


@dataclass(frozen=True, slots=True)
class SyntheticBillingSpec:
    """Deterministic synthetic billing statement specification."""

    bill_number: str
    billing_period: str
    previous_reading: Decimal
    current_reading: Decimal
    amount_due: Decimal
    due_date: date
    status: BillingStatus

    @property
    def units_consumed(self) -> Decimal:
        """Compute non-negative units consumed from meter readings."""
        return self.current_reading - self.previous_reading


@dataclass(frozen=True, slots=True)
class SyntheticConsumerSpec:
    """Deterministic synthetic consumer profile specification."""

    consumer_number: str
    full_name: str
    phone_number: str
    demo_pin: str
    expected_digit_count: int
    address: str
    meter_serial: str
    tariff_category: str
    is_active: bool
    bills: tuple[SyntheticBillingSpec, ...]


@dataclass(frozen=True, slots=True)
class SyntheticSeedSummary:
    """Summary counts returned by `seed_synthetic_data`."""

    consumers_created: int
    consumers_skipped: int
    bills_created: int
    bills_skipped: int


SYNTHETIC_CONSUMERS: tuple[SyntheticConsumerSpec, ...] = (
    SyntheticConsumerSpec(
        consumer_number="UC-100001",
        full_name="Aarav Sharma",
        phone_number="+919000010001",
        demo_pin="112233",
        expected_digit_count=6,
        address="12 MG Road, Indiranagar, Bengaluru",
        meter_serial="MTR-SYN-1001",
        tariff_category="DOMESTIC",
        is_active=True,
        bills=(
            SyntheticBillingSpec(
                bill_number="BILL-100001-202609",
                billing_period="2026-09",
                previous_reading=Decimal("1200.00"),
                current_reading=Decimal("1340.00"),
                amount_due=Decimal("980.00"),
                due_date=date(2026, 10, 15),
                status=BillingStatus.PAID,
            ),
            SyntheticBillingSpec(
                bill_number="BILL-100001-202610",
                billing_period="2026-10",
                previous_reading=Decimal("1340.00"),
                current_reading=Decimal("1495.00"),
                amount_due=Decimal("1085.00"),
                due_date=date(2026, 11, 15),
                status=BillingStatus.OVERDUE,
            ),
            SyntheticBillingSpec(
                bill_number="BILL-100001-202611",
                billing_period="2026-11",
                previous_reading=Decimal("1495.00"),
                current_reading=Decimal("1640.00"),
                amount_due=Decimal("1015.00"),
                due_date=date(2026, 12, 20),
                status=BillingStatus.UNPAID,
            ),
        ),
    ),
    SyntheticConsumerSpec(
        consumer_number="UC-100002",
        full_name="Priya Nair",
        phone_number="+919000010002",
        demo_pin="223344",
        expected_digit_count=5,
        address="45 Anna Salai, Teynampet, Chennai",
        meter_serial="MTR-SYN-1002",
        tariff_category="DOMESTIC",
        is_active=True,
        bills=(
            SyntheticBillingSpec(
                bill_number="BILL-100002-202610",
                billing_period="2026-10",
                previous_reading=Decimal("820.00"),
                current_reading=Decimal("930.00"),
                amount_due=Decimal("770.00"),
                due_date=date(2026, 11, 12),
                status=BillingStatus.PAID,
            ),
            SyntheticBillingSpec(
                bill_number="BILL-100002-202611",
                billing_period="2026-11",
                previous_reading=Decimal("930.00"),
                current_reading=Decimal("1055.00"),
                amount_due=Decimal("875.00"),
                due_date=date(2026, 12, 18),
                status=BillingStatus.UNPAID,
            ),
        ),
    ),
    SyntheticConsumerSpec(
        consumer_number="UC-100003",
        full_name="Rohan Kulkarni",
        phone_number="+919000010003",
        demo_pin="334455",
        expected_digit_count=6,
        address="88 FC Road, Shivajinagar, Pune",
        meter_serial="MTR-SYN-1003",
        tariff_category="COMMERCIAL",
        is_active=True,
        bills=(
            SyntheticBillingSpec(
                bill_number="BILL-100003-202609",
                billing_period="2026-09",
                previous_reading=Decimal("4100.00"),
                current_reading=Decimal("4620.00"),
                amount_due=Decimal("4680.00"),
                due_date=date(2026, 10, 10),
                status=BillingStatus.OVERDUE,
            ),
            SyntheticBillingSpec(
                bill_number="BILL-100003-202610",
                billing_period="2026-10",
                previous_reading=Decimal("4620.00"),
                current_reading=Decimal("5110.00"),
                amount_due=Decimal("4410.00"),
                due_date=date(2026, 11, 10),
                status=BillingStatus.PAID,
            ),
        ),
    ),
    SyntheticConsumerSpec(
        consumer_number="UC-100004",
        full_name="Ananya Chatterjee",
        phone_number="+919000010004",
        demo_pin="445566",
        expected_digit_count=7,
        address="19 Park Street, Mullick Bazar, Kolkata",
        meter_serial="MTR-SYN-1004",
        tariff_category="DOMESTIC",
        is_active=True,
        bills=(
            SyntheticBillingSpec(
                bill_number="BILL-100004-202610",
                billing_period="2026-10",
                previous_reading=Decimal("2050.00"),
                current_reading=Decimal("2210.00"),
                amount_due=Decimal("1120.00"),
                due_date=date(2026, 11, 14),
                status=BillingStatus.PAID,
            ),
            SyntheticBillingSpec(
                bill_number="BILL-100004-202611",
                billing_period="2026-11",
                previous_reading=Decimal("2210.00"),
                current_reading=Decimal("2390.00"),
                amount_due=Decimal("1260.00"),
                due_date=date(2026, 12, 22),
                status=BillingStatus.UNPAID,
            ),
        ),
    ),
    SyntheticConsumerSpec(
        consumer_number="UC-100005",
        full_name="Vikram Singhania",
        phone_number="+919000010005",
        demo_pin="556677",
        expected_digit_count=8,
        address="7 Sector 18 Industrial Area, Gurugram",
        meter_serial="MTR-SYN-1005",
        tariff_category="INDUSTRIAL",
        is_active=True,
        bills=(
            SyntheticBillingSpec(
                bill_number="BILL-100005-202609",
                billing_period="2026-09",
                previous_reading=Decimal("12500.00"),
                current_reading=Decimal("13950.00"),
                amount_due=Decimal("15950.00"),
                due_date=date(2026, 10, 12),
                status=BillingStatus.PAID,
            ),
            SyntheticBillingSpec(
                bill_number="BILL-100005-202610",
                billing_period="2026-10",
                previous_reading=Decimal("13950.00"),
                current_reading=Decimal("15420.00"),
                amount_due=Decimal("16170.00"),
                due_date=date(2026, 11, 12),
                status=BillingStatus.OVERDUE,
            ),
        ),
    ),
    SyntheticConsumerSpec(
        consumer_number="UC-100006",
        full_name="Meera Deshmukh",
        phone_number="+919000010006",
        demo_pin="667788",
        expected_digit_count=6,
        address="304 Banjara Hills Road 12, Hyderabad",
        meter_serial="MTR-SYN-1006",
        tariff_category="DOMESTIC",
        is_active=False,
        bills=(
            SyntheticBillingSpec(
                bill_number="BILL-100006-202609",
                billing_period="2026-09",
                previous_reading=Decimal("640.00"),
                current_reading=Decimal("640.00"),
                amount_due=Decimal("150.00"),
                due_date=date(2026, 10, 18),
                status=BillingStatus.PAID,
            ),
        ),
    ),
)


async def seed_synthetic_data(
    db: AsyncSession,
    *,
    specs: Sequence[SyntheticConsumerSpec] = SYNTHETIC_CONSUMERS,
) -> SyntheticSeedSummary:
    """Idempotently seed synthetic Consumers and BillingRecords without overwriting rows."""
    consumers_created = 0
    consumers_skipped = 0
    bills_created = 0
    bills_skipped = 0

    try:
        for spec in specs:
            normalized_number = normalize_consumer_number(spec.consumer_number)
            normalized_phone = normalize_phone_number(spec.phone_number)

            existing_consumer = (
                await db.execute(
                    select(Consumer).where(
                        or_(
                            Consumer.consumer_number == normalized_number,
                            Consumer.phone_number == normalized_phone,
                        )
                    )
                )
            ).scalar_one_or_none()

            if existing_consumer is not None:
                consumers_skipped += 1
                # Never mutate or attach synthetic bills to non-sample or mismatched records.
                if (
                    not existing_consumer.is_sample_data
                    or existing_consumer.consumer_number != normalized_number
                ):
                    bills_skipped += len(spec.bills)
                    continue
                target_consumer_id = existing_consumer.id
            else:
                consumer = Consumer(
                    consumer_number=normalized_number,
                    full_name=spec.full_name,
                    phone_number=normalized_phone,
                    demo_pin_hash=hash_password(spec.demo_pin),
                    expected_digit_count=spec.expected_digit_count,
                    address=spec.address,
                    meter_serial=spec.meter_serial,
                    tariff_category=spec.tariff_category,
                    is_active=spec.is_active,
                    is_sample_data=True,
                )
                db.add(consumer)
                await db.flush()
                target_consumer_id = consumer.id
                consumers_created += 1

            for bill_spec in spec.bills:
                existing_bill = (
                    await db.execute(
                        select(BillingRecord.id).where(
                            or_(
                                and_(
                                    BillingRecord.consumer_id == target_consumer_id,
                                    BillingRecord.billing_period == bill_spec.billing_period,
                                ),
                                BillingRecord.bill_number == bill_spec.bill_number,
                            )
                        )
                    )
                ).scalar_one_or_none()

                if existing_bill is not None:
                    bills_skipped += 1
                    continue

                bill = BillingRecord(
                    consumer_id=target_consumer_id,
                    bill_number=bill_spec.bill_number,
                    billing_period=bill_spec.billing_period,
                    previous_reading=bill_spec.previous_reading,
                    current_reading=bill_spec.current_reading,
                    units_consumed=bill_spec.units_consumed,
                    amount_due=bill_spec.amount_due,
                    due_date=bill_spec.due_date,
                    status=bill_spec.status.value,
                    is_sample_data=True,
                )
                db.add(bill)
                await db.flush()
                bills_created += 1

        await db.commit()
    except Exception:
        await db.rollback()
        raise

    return SyntheticSeedSummary(
        consumers_created=consumers_created,
        consumers_skipped=consumers_skipped,
        bills_created=bills_created,
        bills_skipped=bills_skipped,
    )


async def _execute_seed() -> SyntheticSeedSummary:
    """Validate settings, open an AsyncSession, run `seed_synthetic_data`, and dispose engine."""
    get_settings()
    session_factory = get_session_factory()
    try:
        async with session_factory() as db:
            return await seed_synthetic_data(db)
    finally:
        await dispose_engine()


def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="python -m app.modules.consumers.seed",
        description="Idempotently seed synthetic demo Consumers and BillingRecords.",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for synthetic Consumer and BillingRecord seeding."""
    _build_parser().parse_args(argv)
    try:
        summary = asyncio.run(_execute_seed())
    except (ValueError, RuntimeError) as exc:
        print(f"Synthetic seed aborted: {exc}", file=sys.stderr)
        return 1
    except ValidationError:
        print("Synthetic seed failed: invalid application configuration.", file=sys.stderr)
        return 1
    except DatabaseConnectionError as exc:
        print(f"Synthetic seed failed: {exc}", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError) as exc:
        print(
            f"Synthetic seed failed due to database error ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return 1

    print(
        "Synthetic seed complete: "
        f"consumers_created={summary.consumers_created}, "
        f"consumers_skipped={summary.consumers_skipped}, "
        f"bills_created={summary.bills_created}, "
        f"bills_skipped={summary.bills_skipped}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
