"""Application service for billing grievances, ticket ID generation, and timeline events."""

import re
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import AuthorizationError, ConflictError, NotFoundError
from app.modules.audit.schemas import REQUEST_ID_RE, AuditActorRole
from app.modules.audit.service import AuditService
from app.modules.auth.models import User, UserRole
from app.modules.consumers.models import Consumer
from app.modules.grievances.models import (
    Grievance,
    GrievanceActorType,
    GrievanceCategory,
    GrievanceEvent,
    GrievanceEventType,
    GrievanceStatus,
)
from app.modules.grievances.schemas import (
    GrievanceAssignRequest,
    GrievanceCommentRequest,
    GrievanceCreate,
    GrievanceDetailResponse,
    GrievanceListResponse,
    GrievanceResponse,
    GrievanceStatusUpdateRequest,
)
from app.modules.notifications.service import NotificationEventType, NotificationService
from app.modules.readings.models import MeterReading

_REQUEST_ID_PATTERN = re.compile(REQUEST_ID_RE)
_TICKET_ALPHABET = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_MAX_TICKET_RETRIES = 5
_MAX_PAGE_SIZE = 100
_TERMINAL_STATUSES = frozenset({GrievanceStatus.CLOSED.value, GrievanceStatus.REJECTED.value})


def _sanitize_request_id(raw_request_id: str | None) -> str | None:
    if raw_request_id is None:
        return None
    stripped = raw_request_id.strip()
    if not stripped or not _REQUEST_ID_PATTERN.fullmatch(stripped):
        return None
    return stripped


def generate_ticket_id(now: datetime | None = None) -> str:
    """Generate a `UC-GRV-YYYYMMDD-XXXX` ticket identifier using UTC date."""
    utc_now = (now if now is not None else datetime.now(UTC)).astimezone(UTC)
    suffix = "".join(secrets.choice(_TICKET_ALPHABET) for _ in range(4))
    return f"UC-GRV-{utc_now.strftime('%Y%m%d')}-{suffix}"


class GrievanceService:
    """Business logic for billing grievance lifecycle and RBAC enforcement."""

    @staticmethod
    async def _pick_least_loaded_staff(db: AsyncSession) -> uuid.UUID | None:
        """Select an active STAFF user with the fewest non-terminal assigned grievances."""
        open_count = func.count(Grievance.id).filter(
            Grievance.status.notin_(list(_TERMINAL_STATUSES))
        )
        row = (
            await db.execute(
                select(User.id)
                .outerjoin(Grievance, Grievance.assigned_to == User.id)
                .where(User.role == UserRole.STAFF.value, User.is_active.is_(True))
                .group_by(User.id)
                .order_by(open_count.asc(), User.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return row

    @staticmethod
    def _assert_staff_access(grievance: Grievance, current_user: User) -> None:
        if current_user.role == UserRole.STAFF.value and grievance.assigned_to != current_user.id:
            raise AuthorizationError(
                "Staff users may only access or update assigned grievances.",
                error_code="GRIEVANCE_ACCESS_DENIED",
            )

    @staticmethod
    async def create_grievance(
        db: AsyncSession,
        payload: GrievanceCreate,
        *,
        actor_id: uuid.UUID | None,
        actor_role: AuditActorRole | str,
        actor_type: GrievanceActorType = GrievanceActorType.ADMIN,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> GrievanceDetailResponse:
        """Create a grievance with collision-safe ticket_id, initial event, and audit log."""
        consumer = (
            await db.execute(
                select(Consumer).where(
                    Consumer.id == payload.consumer_id, Consumer.is_active.is_(True)
                )
            )
        ).scalar_one_or_none()
        if consumer is None:
            raise NotFoundError("Active consumer not found.", "CONSUMER_NOT_FOUND")

        if payload.related_reading_id is not None:
            reading_exists = (
                await db.execute(
                    select(MeterReading.id).where(
                        MeterReading.id == payload.related_reading_id,
                        MeterReading.consumer_id == payload.consumer_id,
                    )
                )
            ).scalar_one_or_none()
            if reading_exists is None:
                raise NotFoundError("Related meter reading not found.", "READING_NOT_FOUND")

        assigned_staff_id = (
            await GrievanceService._pick_least_loaded_staff(db) if payload.auto_assign else None
        )

        grievance: Grievance | None = None
        for _ in range(_MAX_TICKET_RETRIES):
            candidate = Grievance(
                ticket_id=generate_ticket_id(),
                consumer_id=payload.consumer_id,
                related_reading_id=payload.related_reading_id,
                category=payload.category.value,
                description=payload.description,
                attachment_path=payload.attachment_path,
                status=GrievanceStatus.OPEN.value,
                priority=payload.priority.value,
                assigned_to=assigned_staff_id,
            )
            try:
                async with db.begin_nested():
                    db.add(candidate)
                    await db.flush()
                grievance = candidate
                break
            except IntegrityError:
                continue

        if grievance is None:
            raise ConflictError(
                "Unable to allocate unique grievance ticket ID.",
                "GRIEVANCE_TICKET_COLLISION",
            )

        initial_event = GrievanceEvent(
            grievance_id=grievance.id,
            actor_type=actor_type.value,
            actor_id=actor_id,
            event_type=GrievanceEventType.STATUS_CHANGE.value,
            old_value=None,
            new_value=GrievanceStatus.OPEN.value,
            note="Grievance registered.",
            is_internal=False,
        )
        db.add(initial_event)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="GRIEVANCE_CREATED",
                entity_type="grievance",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=grievance.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await NotificationService.enqueue_and_dispatch(
                db,
                consumer_id=grievance.consumer_id,
                event_type=NotificationEventType.GRIEVANCE_CREATED,
                payload={"ticket_id": grievance.ticket_id},
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        return await GrievanceService.get_grievance_by_id_unscoped(db, grievance.id)

    @staticmethod
    async def get_grievance_by_id_unscoped(
        db: AsyncSession,
        grievance_id: uuid.UUID,
    ) -> GrievanceDetailResponse:
        row = (
            await db.execute(
                select(Grievance)
                .options(selectinload(Grievance.events))
                .where(Grievance.id == grievance_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Grievance not found.", "GRIEVANCE_NOT_FOUND")
        return GrievanceDetailResponse.model_validate(row)

    @staticmethod
    async def list_grievances(
        db: AsyncSession,
        *,
        current_user: User,
        page: int = 1,
        page_size: int = 20,
        status: GrievanceStatus | None = None,
        category: GrievanceCategory | None = None,
        assigned_to: uuid.UUID | None = None,
    ) -> GrievanceListResponse:
        """List grievances scoped by RBAC (STAFF sees assigned tickets only)."""
        if page < 1:
            raise ValueError("page must be >= 1.")
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {_MAX_PAGE_SIZE}.")

        filters = []
        if current_user.role == UserRole.STAFF.value:
            filters.append(Grievance.assigned_to == current_user.id)
        elif assigned_to is not None:
            filters.append(Grievance.assigned_to == assigned_to)

        if status is not None:
            filters.append(Grievance.status == status.value)
        if category is not None:
            filters.append(Grievance.category == category.value)

        total = int(
            (await db.execute(select(func.count(Grievance.id)).where(*filters))).scalar_one()
        )
        if total == 0:
            return GrievanceListResponse(items=[], total=0, page=page, page_size=page_size)

        offset = (page - 1) * page_size
        rows = (
            (
                await db.execute(
                    select(Grievance)
                    .where(*filters)
                    .order_by(Grievance.created_at.desc(), Grievance.id.desc())
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return GrievanceListResponse(
            items=[GrievanceResponse.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    @staticmethod
    async def get_grievance(
        db: AsyncSession,
        grievance_id: uuid.UUID,
        *,
        current_user: User,
    ) -> GrievanceDetailResponse:
        """Retrieve a grievance and its timeline events, enforcing Staff assignment scope."""
        row = (
            await db.execute(
                select(Grievance)
                .options(selectinload(Grievance.events))
                .where(Grievance.id == grievance_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Grievance not found.", "GRIEVANCE_NOT_FOUND")
        GrievanceService._assert_staff_access(row, current_user)
        return GrievanceDetailResponse.model_validate(row)

    @staticmethod
    async def assign_grievance(
        db: AsyncSession,
        grievance_id: uuid.UUID,
        payload: GrievanceAssignRequest,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> GrievanceDetailResponse:
        """Assign a non-terminal grievance to an active Staff/Admin user (Admin-only)."""
        assignee = (
            await db.execute(
                select(User).where(User.id == payload.assigned_to, User.is_active.is_(True))
            )
        ).scalar_one_or_none()
        if assignee is None:
            raise NotFoundError("Active assignee user not found.", "USER_NOT_FOUND")

        grievance = (
            await db.execute(
                select(Grievance).where(Grievance.id == grievance_id).with_for_update()
            )
        ).scalar_one_or_none()
        if grievance is None:
            raise NotFoundError("Grievance not found.", "GRIEVANCE_NOT_FOUND")
        if grievance.status in _TERMINAL_STATUSES:
            raise ConflictError(
                "Terminal grievances (CLOSED/REJECTED) cannot be reassigned.",
                "GRIEVANCE_TERMINAL_STATE",
            )

        old_assignee = str(grievance.assigned_to) if grievance.assigned_to is not None else None
        grievance.assigned_to = assignee.id
        event = GrievanceEvent(
            grievance_id=grievance.id,
            actor_type=GrievanceActorType.ADMIN.value,
            actor_id=actor_id,
            event_type=GrievanceEventType.ASSIGNMENT.value,
            old_value=old_assignee,
            new_value=str(assignee.id),
            note=payload.note,
            is_internal=True,
        )
        db.add(event)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="GRIEVANCE_ASSIGNED",
                entity_type="grievance",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=grievance.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        return await GrievanceService.get_grievance_by_id_unscoped(db, grievance.id)

    @staticmethod
    async def update_status(
        db: AsyncSession,
        grievance_id: uuid.UUID,
        payload: GrievanceStatusUpdateRequest,
        *,
        current_user: User,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> GrievanceDetailResponse:
        """Transition grievance status while enforcing BR-03 terminal immutability."""
        grievance = (
            await db.execute(
                select(Grievance).where(Grievance.id == grievance_id).with_for_update()
            )
        ).scalar_one_or_none()
        if grievance is None:
            raise NotFoundError("Grievance not found.", "GRIEVANCE_NOT_FOUND")

        GrievanceService._assert_staff_access(grievance, current_user)

        if grievance.status in _TERMINAL_STATUSES:
            raise ConflictError(
                "Closed or rejected grievances cannot be reopened or modified.",
                "GRIEVANCE_TERMINAL_STATE",
            )
        if grievance.status == payload.status.value:
            raise ConflictError(
                "Grievance is already in the requested status.",
                "GRIEVANCE_INVALID_TRANSITION",
            )

        old_status = grievance.status
        grievance.status = payload.status.value
        if payload.status in (GrievanceStatus.RESOLVED, GrievanceStatus.CLOSED):
            if grievance.resolved_at is None:
                grievance.resolved_at = datetime.now(UTC)

        actor_type = (
            GrievanceActorType.ADMIN.value
            if current_user.role == UserRole.ADMIN.value
            else GrievanceActorType.STAFF.value
        )
        event = GrievanceEvent(
            grievance_id=grievance.id,
            actor_type=actor_type,
            actor_id=current_user.id,
            event_type=GrievanceEventType.STATUS_CHANGE.value,
            old_value=old_status,
            new_value=payload.status.value,
            note=payload.note,
            is_internal=False,
        )
        db.add(event)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="GRIEVANCE_STATUS_CHANGED",
                entity_type="grievance",
                actor_id=current_user.id,
                actor_role=current_user.role,
                entity_id=grievance.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await NotificationService.enqueue_and_dispatch(
                db,
                consumer_id=grievance.consumer_id,
                event_type=NotificationEventType.GRIEVANCE_STATUS_CHANGED,
                payload={"ticket_id": grievance.ticket_id, "status": grievance.status},
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        return await GrievanceService.get_grievance_by_id_unscoped(db, grievance.id)

    @staticmethod
    async def add_comment(
        db: AsyncSession,
        grievance_id: uuid.UUID,
        payload: GrievanceCommentRequest,
        *,
        current_user: User,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> GrievanceDetailResponse:
        """Append an internal or external comment event to a grievance timeline."""
        grievance = (
            await db.execute(
                select(Grievance).where(Grievance.id == grievance_id).with_for_update()
            )
        ).scalar_one_or_none()
        if grievance is None:
            raise NotFoundError("Grievance not found.", "GRIEVANCE_NOT_FOUND")

        GrievanceService._assert_staff_access(grievance, current_user)

        actor_type = (
            GrievanceActorType.ADMIN.value
            if current_user.role == UserRole.ADMIN.value
            else GrievanceActorType.STAFF.value
        )
        event = GrievanceEvent(
            grievance_id=grievance.id,
            actor_type=actor_type,
            actor_id=current_user.id,
            event_type=GrievanceEventType.COMMENT.value,
            old_value=None,
            new_value=None,
            note=payload.note,
            is_internal=payload.is_internal,
        )
        db.add(event)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="GRIEVANCE_COMMENT_ADDED",
                entity_type="grievance",
                actor_id=current_user.id,
                actor_role=current_user.role,
                entity_id=grievance.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        return await GrievanceService.get_grievance_by_id_unscoped(db, grievance.id)
