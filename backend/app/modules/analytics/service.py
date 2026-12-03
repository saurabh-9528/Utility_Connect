"""Analytics aggregations, formula-safe CSV exports, and paginated log queries."""

import csv
import io
import uuid
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.schemas import (
    AuditLogItem,
    AuditLogListResponse,
    OperationalKPIResponse,
    WhatsAppLogItem,
    WhatsAppLogListResponse,
)
from app.modules.audit.models import AuditLog
from app.modules.audit.schemas import AuditActorRole
from app.modules.audit.service import AuditService
from app.modules.consumers.models import BillingRecord, BillingStatus, Consumer
from app.modules.consumers.schemas import mask_phone_number
from app.modules.grievances.models import Grievance, GrievanceStatus
from app.modules.notifications.models import Notification, NotificationStatus
from app.modules.readings.models import MeterReading, ReadingValidationStatus
from app.modules.whatsapp.models import WhatsAppDirection, WhatsAppMessage, WhatsAppMessageStatus

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_MAX_PAGE_SIZE = 100


def sanitize_csv_cell(value: object) -> str:
    """Escape leading spreadsheet formula triggers (`=`, `+`, `-`, `@`, tab, CR)."""
    if value is None:
        return ""
    text = str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def _date_bounds(
    date_from: date | None,
    date_to: date | None,
) -> tuple[datetime | None, datetime | None]:
    start = datetime.combine(date_from, time.min, tzinfo=UTC) if date_from is not None else None
    end = (
        datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)
        if date_to is not None
        else None
    )
    return start, end


class AnalyticsService:
    """Service for Admin KPIs, CSV exports, and WhatsApp/Audit log queries."""

    @staticmethod
    async def get_kpis(db: AsyncSession) -> OperationalKPIResponse:
        """Compute operational KPIs using single-pass SQL aggregates per table."""
        c_row = (
            await db.execute(
                select(
                    func.count(Consumer.id),
                    func.count(Consumer.id).filter(Consumer.is_active.is_(True)),
                )
            )
        ).one()

        b_row = (
            await db.execute(
                select(
                    func.count(BillingRecord.id),
                    func.count(BillingRecord.id).filter(
                        BillingRecord.status.in_(
                            [BillingStatus.UNPAID.value, BillingStatus.OVERDUE.value]
                        )
                    ),
                )
            )
        ).one()

        r_row = (
            await db.execute(
                select(
                    func.count(MeterReading.id),
                    func.count(MeterReading.id).filter(
                        MeterReading.validation_status
                        == ReadingValidationStatus.AUTO_APPROVED.value
                    ),
                    func.count(MeterReading.id).filter(
                        MeterReading.validation_status
                        == ReadingValidationStatus.PENDING_REVIEW.value
                    ),
                    func.count(MeterReading.id).filter(
                        MeterReading.validation_status == ReadingValidationStatus.APPROVED.value
                    ),
                    func.count(MeterReading.id).filter(
                        MeterReading.validation_status == ReadingValidationStatus.REJECTED.value
                    ),
                    func.avg(MeterReading.ocr_confidence),
                )
            )
        ).one()

        res_seconds = func.extract("epoch", Grievance.resolved_at - Grievance.created_at)
        g_row = (
            await db.execute(
                select(
                    func.count(Grievance.id),
                    func.count(Grievance.id).filter(
                        Grievance.status.in_(
                            [
                                GrievanceStatus.OPEN.value,
                                GrievanceStatus.IN_PROGRESS.value,
                                GrievanceStatus.PENDING_CONSUMER.value,
                            ]
                        )
                    ),
                    func.count(Grievance.id).filter(
                        Grievance.status.in_(
                            [GrievanceStatus.RESOLVED.value, GrievanceStatus.CLOSED.value]
                        )
                    ),
                    func.avg(
                        case(
                            (Grievance.resolved_at.is_not(None), res_seconds / 3600.0),
                            else_=None,
                        )
                    ),
                )
            )
        ).one()

        wa_total = int((await db.execute(select(func.count(WhatsAppMessage.id)))).scalar_one())
        mocked_notif = int(
            (
                await db.execute(
                    select(func.count(Notification.id)).filter(
                        Notification.status == NotificationStatus.MOCKED.value
                    )
                )
            ).scalar_one()
        )

        return OperationalKPIResponse(
            total_consumers=int(c_row[0]),
            active_consumers=int(c_row[1]),
            total_bills=int(b_row[0]),
            unpaid_or_overdue_bills=int(b_row[1]),
            total_readings=int(r_row[0]),
            auto_approved_readings=int(r_row[1]),
            pending_review_readings=int(r_row[2]),
            approved_readings=int(r_row[3]),
            rejected_readings=int(r_row[4]),
            avg_ocr_confidence=round(float(r_row[5]), 4) if r_row[5] is not None else None,
            total_grievances=int(g_row[0]),
            open_grievances=int(g_row[1]),
            resolved_or_closed_grievances=int(g_row[2]),
            avg_resolution_hours=round(float(g_row[3]), 2) if g_row[3] is not None else None,
            total_whatsapp_messages=wa_total,
            mocked_notifications=mocked_notif,
        )

    @staticmethod
    async def export_readings_csv(
        db: AsyncSession,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        status: ReadingValidationStatus | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> str:
        """Export filtered meter readings as formula-safe CSV and record audit log."""
        start, end = _date_bounds(date_from, date_to)
        filters = []
        if status is not None:
            filters.append(MeterReading.validation_status == status.value)
        if start is not None:
            filters.append(MeterReading.created_at >= start)
        if end is not None:
            filters.append(MeterReading.created_at < end)

        rows = (
            await db.execute(
                select(MeterReading, Consumer.consumer_number)
                .join(Consumer, Consumer.id == MeterReading.consumer_id)
                .where(*filters)
                .order_by(MeterReading.created_at.desc(), MeterReading.id.desc())
            )
        ).all()

        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "reading_id",
                "consumer_number",
                "ocr_extracted_value",
                "ocr_confidence",
                "consumer_confirmed_value",
                "final_verified_value",
                "validation_status",
                "flag_reason",
                "created_at",
            ]
        )
        for reading, consumer_number in rows:
            writer.writerow(
                [
                    sanitize_csv_cell(reading.id),
                    sanitize_csv_cell(consumer_number),
                    sanitize_csv_cell(reading.ocr_extracted_value),
                    sanitize_csv_cell(reading.ocr_confidence),
                    sanitize_csv_cell(reading.consumer_confirmed_value),
                    sanitize_csv_cell(reading.final_verified_value),
                    sanitize_csv_cell(reading.validation_status),
                    sanitize_csv_cell(reading.flag_reason),
                    sanitize_csv_cell(reading.created_at.isoformat()),
                ]
            )

        await AuditService.record_event(
            db,
            action="ANALYTICS_CSV_EXPORTED",
            entity_type="meter_reading",
            actor_id=actor_id,
            actor_role=actor_role,
            entity_id="readings.csv",
            ip_address=ip_address,
            request_id=request_id,
        )
        await db.commit()
        return buf.getvalue()

    @staticmethod
    async def export_grievances_csv(
        db: AsyncSession,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        status: GrievanceStatus | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> str:
        """Export filtered grievances as formula-safe CSV and record audit log."""
        start, end = _date_bounds(date_from, date_to)
        filters = []
        if status is not None:
            filters.append(Grievance.status == status.value)
        if start is not None:
            filters.append(Grievance.created_at >= start)
        if end is not None:
            filters.append(Grievance.created_at < end)

        rows = (
            await db.execute(
                select(Grievance, Consumer.consumer_number)
                .join(Consumer, Consumer.id == Grievance.consumer_id)
                .where(*filters)
                .order_by(Grievance.created_at.desc(), Grievance.id.desc())
            )
        ).all()

        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "ticket_id",
                "consumer_number",
                "category",
                "priority",
                "status",
                "description",
                "created_at",
                "resolved_at",
            ]
        )
        for grv, consumer_number in rows:
            writer.writerow(
                [
                    sanitize_csv_cell(grv.ticket_id),
                    sanitize_csv_cell(consumer_number),
                    sanitize_csv_cell(grv.category),
                    sanitize_csv_cell(grv.priority),
                    sanitize_csv_cell(grv.status),
                    sanitize_csv_cell(grv.description),
                    sanitize_csv_cell(grv.created_at.isoformat()),
                    sanitize_csv_cell(grv.resolved_at.isoformat() if grv.resolved_at else ""),
                ]
            )

        await AuditService.record_event(
            db,
            action="ANALYTICS_CSV_EXPORTED",
            entity_type="grievance",
            actor_id=actor_id,
            actor_role=actor_role,
            entity_id="grievances.csv",
            ip_address=ip_address,
            request_id=request_id,
        )
        await db.commit()
        return buf.getvalue()

    @staticmethod
    async def list_whatsapp_logs(
        db: AsyncSession,
        *,
        page: int = 1,
        page_size: int = 20,
        direction: WhatsAppDirection | None = None,
        status: WhatsAppMessageStatus | None = None,
    ) -> WhatsAppLogListResponse:
        """List WhatsApp activity logs with phone numbers masked."""
        if page < 1:
            raise ValueError("page must be >= 1.")
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {_MAX_PAGE_SIZE}.")

        filters = []
        if direction is not None:
            filters.append(WhatsAppMessage.direction == direction.value)
        if status is not None:
            filters.append(WhatsAppMessage.status == status.value)

        total = int(
            (await db.execute(select(func.count(WhatsAppMessage.id)).where(*filters))).scalar_one()
        )
        if total == 0:
            return WhatsAppLogListResponse(items=[], total=0, page=page, page_size=page_size)

        offset = (page - 1) * page_size
        rows = (
            (
                await db.execute(
                    select(WhatsAppMessage)
                    .where(*filters)
                    .order_by(WhatsAppMessage.created_at.desc(), WhatsAppMessage.id.desc())
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        items = [
            WhatsAppLogItem(
                id=row.id,
                wamid=row.wamid,
                phone_number=mask_phone_number(row.phone_number),
                direction=row.direction,
                message_type=row.message_type,
                content_summary=row.content_summary,
                status=row.status,
                created_at=row.created_at,
            )
            for row in rows
        ]
        return WhatsAppLogListResponse(items=items, total=total, page=page, page_size=page_size)

    @staticmethod
    async def list_audit_logs(
        db: AsyncSession,
        *,
        page: int = 1,
        page_size: int = 20,
        action: str | None = None,
        entity_type: str | None = None,
    ) -> AuditLogListResponse:
        """List immutable audit log entries."""
        if page < 1:
            raise ValueError("page must be >= 1.")
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {_MAX_PAGE_SIZE}.")

        filters = []
        if action is not None and action.strip():
            filters.append(AuditLog.action == action.strip().upper())
        if entity_type is not None and entity_type.strip():
            filters.append(AuditLog.entity_type == entity_type.strip().lower())

        total = int(
            (await db.execute(select(func.count(AuditLog.id)).where(*filters))).scalar_one()
        )
        if total == 0:
            return AuditLogListResponse(items=[], total=0, page=page, page_size=page_size)

        offset = (page - 1) * page_size
        rows = (
            (
                await db.execute(
                    select(AuditLog)
                    .where(*filters)
                    .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return AuditLogListResponse(
            items=[AuditLogItem.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
