"""Application service for MeterReading submission, validation, and Staff/Admin review."""

import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.modules.audit.schemas import REQUEST_ID_RE, AuditActorRole
from app.modules.audit.service import AuditService
from app.modules.billing.service import BillingService
from app.modules.consumers.models import Consumer
from app.modules.notifications.service import NotificationEventType, NotificationService
from app.modules.readings.models import MeterReading, ReadingValidationStatus
from app.modules.readings.schemas import (
    MeterReadingCorrectRequest,
    MeterReadingListResponse,
    MeterReadingRejectRequest,
    MeterReadingResponse,
    MeterReadingSubmit,
)
from app.modules.readings.validation import evaluate_reading, load_validation_config

_REQUEST_ID_PATTERN = re.compile(REQUEST_ID_RE)
_MAX_PAGE_SIZE = 100
_VERIFIED_STATUSES = (
    ReadingValidationStatus.AUTO_APPROVED.value,
    ReadingValidationStatus.APPROVED.value,
)


def _sanitize_request_id(raw_request_id: str | None) -> str | None:
    if raw_request_id is None:
        return None
    stripped = raw_request_id.strip()
    if not stripped or not _REQUEST_ID_PATTERN.fullmatch(stripped):
        return None
    return stripped


class ReadingService:
    """Business logic for meter reading submission, validation, and review."""

    @staticmethod
    async def submit_reading(
        db: AsyncSession,
        consumer_id: uuid.UUID,
        payload: MeterReadingSubmit,
        *,
        actor_id: uuid.UUID | None = None,
        actor_role: AuditActorRole | str = AuditActorRole.SYSTEM,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> MeterReadingResponse:
        """Validate a submitted reading against history/thresholds and persist it."""
        consumer = (
            await db.execute(
                select(Consumer).where(Consumer.id == consumer_id, Consumer.is_active.is_(True))
            )
        ).scalar_one_or_none()
        if consumer is None:
            raise NotFoundError("Active consumer not found.", "CONSUMER_NOT_FOUND")

        prior_rows = (
            (
                await db.execute(
                    select(MeterReading.final_verified_value)
                    .where(
                        MeterReading.consumer_id == consumer_id,
                        MeterReading.validation_status.in_(_VERIFIED_STATUSES),
                        MeterReading.final_verified_value.is_not(None),
                    )
                    .order_by(MeterReading.created_at.asc(), MeterReading.id.asc())
                )
            )
            .scalars()
            .all()
        )
        prior_values: list[Decimal] = [val for val in prior_rows if val is not None]
        if not prior_values:
            latest_bill = await BillingService.get_latest_bill_for_consumer(db, consumer_id)
            if latest_bill is not None:
                prior_values.append(latest_bill.current_reading)

        config = await load_validation_config(db)
        status_out, flag_reason = evaluate_reading(
            submitted_value=payload.consumer_confirmed_value,
            ocr_extracted_value=payload.ocr_extracted_value,
            ocr_confidence=payload.ocr_confidence,
            expected_digit_count=consumer.expected_digit_count,
            prior_verified_readings=prior_values,
            config=config,
        )

        final_val = (
            payload.consumer_confirmed_value
            if status_out == ReadingValidationStatus.AUTO_APPROVED
            else None
        )
        reading = MeterReading(
            consumer_id=consumer_id,
            image_path=payload.image_path,
            ocr_extracted_value=payload.ocr_extracted_value,
            ocr_confidence=payload.ocr_confidence,
            consumer_confirmed_value=payload.consumer_confirmed_value,
            final_verified_value=final_val,
            validation_status=status_out.value,
            flag_reason=flag_reason,
        )
        db.add(reading)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="READING_SUBMITTED",
                entity_type="meter_reading",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=reading.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        await db.refresh(reading)
        return MeterReadingResponse.model_validate(reading)

    @staticmethod
    async def list_readings(
        db: AsyncSession,
        *,
        page: int = 1,
        page_size: int = 20,
        status: ReadingValidationStatus | None = None,
        consumer_id: uuid.UUID | None = None,
    ) -> MeterReadingListResponse:
        """Return paginated MeterReading rows filtered by optional status and consumer_id."""
        if page < 1:
            raise ValueError("page must be >= 1.")
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {_MAX_PAGE_SIZE}.")

        filters = []
        if status is not None:
            filters.append(MeterReading.validation_status == status.value)
        if consumer_id is not None:
            filters.append(MeterReading.consumer_id == consumer_id)

        total = int(
            (await db.execute(select(func.count(MeterReading.id)).where(*filters))).scalar_one()
        )
        if total == 0:
            return MeterReadingListResponse(items=[], total=0, page=page, page_size=page_size)

        offset = (page - 1) * page_size
        rows = (
            (
                await db.execute(
                    select(MeterReading)
                    .where(*filters)
                    .order_by(MeterReading.created_at.desc(), MeterReading.id.desc())
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return MeterReadingListResponse(
            items=[MeterReadingResponse.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    @staticmethod
    async def get_reading(db: AsyncSession, reading_id: uuid.UUID) -> MeterReadingResponse:
        """Retrieve a single MeterReading by UUID or raise NotFoundError."""
        row = (
            await db.execute(select(MeterReading).where(MeterReading.id == reading_id))
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Meter reading not found.", "READING_NOT_FOUND")
        return MeterReadingResponse.model_validate(row)

    @staticmethod
    async def _lock_pending_reading(
        db: AsyncSession,
        reading_id: uuid.UUID,
    ) -> MeterReading:
        reading = (
            await db.execute(
                select(MeterReading).where(MeterReading.id == reading_id).with_for_update()
            )
        ).scalar_one_or_none()
        if reading is None:
            raise NotFoundError("Meter reading not found.", "READING_NOT_FOUND")
        if reading.validation_status != ReadingValidationStatus.PENDING_REVIEW.value:
            raise ConflictError(
                "Only PENDING_REVIEW readings can be reviewed.",
                "READING_NOT_PENDING",
            )
        return reading

    @staticmethod
    async def approve_reading(
        db: AsyncSession,
        reading_id: uuid.UUID,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        note: str | None = None,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> MeterReadingResponse:
        """Approve a PENDING_REVIEW reading as-is and write READING_APPROVED audit."""
        reading = await ReadingService._lock_pending_reading(db, reading_id)
        chosen = reading.consumer_confirmed_value or reading.ocr_extracted_value
        if chosen is None:
            raise ConflictError(
                "Reading has no numeric value; use correct endpoint.",
                "READING_VALUE_REQUIRED",
            )

        reading.final_verified_value = chosen
        reading.validation_status = ReadingValidationStatus.APPROVED.value
        if note is not None:
            reading.flag_reason = note.strip() or reading.flag_reason
        reading.reviewed_by = actor_id
        reading.reviewed_at = datetime.now(UTC)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="READING_APPROVED",
                entity_type="meter_reading",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=reading.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await NotificationService.enqueue_and_dispatch(
                db,
                consumer_id=reading.consumer_id,
                event_type=NotificationEventType.READING_APPROVED,
                payload={"final_verified_value": str(chosen)},
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        await db.refresh(reading)
        return MeterReadingResponse.model_validate(reading)

    @staticmethod
    async def correct_and_approve_reading(
        db: AsyncSession,
        reading_id: uuid.UUID,
        payload: MeterReadingCorrectRequest,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> MeterReadingResponse:
        """Correct and approve a PENDING_REVIEW reading and write READING_CORRECTED audit."""
        reading = await ReadingService._lock_pending_reading(db, reading_id)
        reading.final_verified_value = payload.final_verified_value
        reading.validation_status = ReadingValidationStatus.APPROVED.value
        if payload.note is not None:
            reading.flag_reason = payload.note.strip() or reading.flag_reason
        reading.reviewed_by = actor_id
        reading.reviewed_at = datetime.now(UTC)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="READING_CORRECTED",
                entity_type="meter_reading",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=reading.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await NotificationService.enqueue_and_dispatch(
                db,
                consumer_id=reading.consumer_id,
                event_type=NotificationEventType.READING_CORRECTED,
                payload={"final_verified_value": str(payload.final_verified_value)},
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        await db.refresh(reading)
        return MeterReadingResponse.model_validate(reading)

    @staticmethod
    async def reject_reading(
        db: AsyncSession,
        reading_id: uuid.UUID,
        payload: MeterReadingRejectRequest,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> MeterReadingResponse:
        """Reject a PENDING_REVIEW reading with reason and write READING_REJECTED audit."""
        reading = await ReadingService._lock_pending_reading(db, reading_id)
        reading.validation_status = ReadingValidationStatus.REJECTED.value
        reading.flag_reason = payload.reason
        reading.reviewed_by = actor_id
        reading.reviewed_at = datetime.now(UTC)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="READING_REJECTED",
                entity_type="meter_reading",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=reading.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await NotificationService.enqueue_and_dispatch(
                db,
                consumer_id=reading.consumer_id,
                event_type=NotificationEventType.READING_REJECTED,
                payload={"reason": payload.reason},
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        await db.refresh(reading)
        return MeterReadingResponse.model_validate(reading)
