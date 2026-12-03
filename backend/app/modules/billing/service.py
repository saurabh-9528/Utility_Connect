"""Read-only BillingService for querying Consumer billing statements."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing.schemas import BillingRecordSummary
from app.modules.consumers.models import BillingRecord, BillingStatus

_MAX_BILL_LIST_LIMIT = 50


class BillingService:
    """Service interface for reading Consumer billing statements."""

    @staticmethod
    async def get_latest_bill_for_consumer(
        db: AsyncSession,
        consumer_id: uuid.UUID,
    ) -> BillingRecordSummary | None:
        """Return the most recent BillingRecord for `consumer_id`, or None if none exist."""
        row = (
            await db.execute(
                select(BillingRecord)
                .where(BillingRecord.consumer_id == consumer_id)
                .order_by(BillingRecord.billing_period.desc(), BillingRecord.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return BillingRecordSummary.model_validate(row)

    @staticmethod
    async def list_bills_for_consumer(
        db: AsyncSession,
        consumer_id: uuid.UUID,
        *,
        billing_period: str | None = None,
        status: BillingStatus | str | None = None,
        limit: int = 12,
    ) -> list[BillingRecordSummary]:
        """List BillingRecords for `consumer_id` filtered by optional period and status."""
        if limit < 1 or limit > _MAX_BILL_LIST_LIMIT:
            raise ValueError(f"limit must be between 1 and {_MAX_BILL_LIST_LIMIT}.")

        filters = [BillingRecord.consumer_id == consumer_id]
        if billing_period is not None:
            stripped_period = billing_period.strip()
            if not stripped_period:
                raise ValueError("billing_period must not be empty.")
            filters.append(BillingRecord.billing_period == stripped_period)

        if status is not None:
            normalized_status = (
                status.value if isinstance(status, BillingStatus) else BillingStatus(status).value
            )
            filters.append(BillingRecord.status == normalized_status)

        rows = (
            (
                await db.execute(
                    select(BillingRecord)
                    .where(*filters)
                    .order_by(
                        BillingRecord.billing_period.desc(),
                        BillingRecord.created_at.desc(),
                    )
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return [BillingRecordSummary.model_validate(row) for row in rows]
