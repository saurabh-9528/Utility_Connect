"""Application service for Consumer CRUD operations."""

import re
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, RateLimitExceededError
from app.core.rate_limit import (
    CONSUMER_PHONE_REVEAL_POLICY,
    RateLimiter,
    admin_key,
    get_rate_limiter,
)
from app.core.security import hash_password
from app.modules.audit.schemas import REQUEST_ID_RE, AuditActorRole
from app.modules.audit.service import AuditService
from app.modules.consumers.models import Consumer
from app.modules.consumers.schemas import (
    ConsumerCreate,
    ConsumerListResponse,
    ConsumerPhoneRevealResponse,
    ConsumerResponse,
    ConsumerUpdate,
)

_REQUEST_ID_PATTERN = re.compile(REQUEST_ID_RE)
_CONSUMER_UNIQUE_CONSTRAINTS = frozenset(
    {
        "uq_consumers_consumer_number",
        "uq_consumers_phone_number",
    }
)
_CONSUMER_UNIQUE_CONSTRAINT_RE = re.compile(
    r"\b(?:uq_consumers_consumer_number|uq_consumers_phone_number)\b"
)
_MAX_PAGE_SIZE = 100
_MAX_SEARCH_LEN = 100


def _sanitize_request_id(raw_request_id: str | None) -> str | None:
    """Validate incoming request_id against REQUEST_ID_RE; return None if invalid."""
    if raw_request_id is None:
        return None
    stripped = raw_request_id.strip()
    if not stripped or not _REQUEST_ID_PATTERN.fullmatch(stripped):
        return None
    return stripped


def _escape_like(term: str) -> str:
    """Escape SQL LIKE/ILIKE wildcard characters using backslash."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_consumer_unique_violation(exc: IntegrityError) -> bool:
    """Return True if IntegrityError is a consumer_number or phone_number unique violation."""
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if sqlstate != "23505":
        return False

    constraint_name = getattr(orig, "constraint_name", None)
    if constraint_name is not None:
        return constraint_name in _CONSUMER_UNIQUE_CONSTRAINTS

    # Fallback only when driver does not expose constraint_name (word-bounded match)
    detail_text = f"{orig or ''} {exc}".lower()
    return _CONSUMER_UNIQUE_CONSTRAINT_RE.search(detail_text) is not None


class ConsumerService:
    """Business logic for Admin-managed consumer CRUD operations."""

    @staticmethod
    async def create_consumer(
        db: AsyncSession,
        payload: ConsumerCreate,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str = AuditActorRole.ADMIN,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> ConsumerResponse:
        """Create a Consumer, hash optional demo_pin, audit CONSUMER_CREATED, and commit."""
        existing = (
            await db.execute(
                select(Consumer.id)
                .where(
                    or_(
                        Consumer.consumer_number == payload.consumer_number,
                        Consumer.phone_number == payload.phone_number,
                    )
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError(
                "Consumer with this consumer number or phone number already exists.",
                "CONSUMER_DUPLICATE_IDENTIFIER",
            )

        pin_hash = hash_password(payload.demo_pin) if payload.demo_pin is not None else None
        consumer = Consumer(
            consumer_number=payload.consumer_number,
            full_name=payload.full_name,
            phone_number=payload.phone_number,
            demo_pin_hash=pin_hash,
            expected_digit_count=payload.expected_digit_count,
            address=payload.address,
            meter_serial=payload.meter_serial,
            tariff_category=payload.tariff_category,
            is_active=True,
            is_sample_data=payload.is_sample_data,
        )
        db.add(consumer)

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="CONSUMER_CREATED",
                entity_type="consumer",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=consumer.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            if _is_consumer_unique_violation(exc):
                raise ConflictError(
                    "Consumer with this consumer number or phone number already exists.",
                    "CONSUMER_DUPLICATE_IDENTIFIER",
                ) from None
            raise
        except Exception:
            await db.rollback()
            raise

        await db.refresh(consumer)
        return ConsumerResponse.model_validate(consumer)

    @staticmethod
    async def list_consumers(
        db: AsyncSession,
        *,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        is_active: bool | None = None,
    ) -> ConsumerListResponse:
        """Return a bounded, deterministically ordered page of masked ConsumerResponse items."""
        if page < 1:
            raise ValueError("page must be >= 1.")
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {_MAX_PAGE_SIZE}.")

        filters = []
        if is_active is not None:
            filters.append(Consumer.is_active == is_active)

        if search is not None:
            stripped_search = search.strip()
            if len(stripped_search) > _MAX_SEARCH_LEN:
                raise ValueError(f"search must not exceed {_MAX_SEARCH_LEN} characters.")
            if stripped_search:
                pattern = f"%{_escape_like(stripped_search)}%"
                filters.append(
                    or_(
                        Consumer.consumer_number.ilike(pattern, escape="\\"),
                        Consumer.full_name.ilike(pattern, escape="\\"),
                        Consumer.phone_number.ilike(pattern, escape="\\"),
                        Consumer.meter_serial.ilike(pattern, escape="\\"),
                    )
                )

        total = int(
            (await db.execute(select(func.count(Consumer.id)).where(*filters))).scalar_one()
        )
        if total == 0:
            return ConsumerListResponse(items=[], total=0, page=page, page_size=page_size)

        offset = (page - 1) * page_size
        rows = (
            (
                await db.execute(
                    select(Consumer)
                    .where(*filters)
                    .order_by(Consumer.created_at.desc(), Consumer.id.desc())
                    .offset(offset)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return ConsumerListResponse(
            items=[ConsumerResponse.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    @staticmethod
    async def get_consumer(db: AsyncSession, consumer_id: uuid.UUID) -> ConsumerResponse:
        """Retrieve a single Consumer by UUID or raise NotFoundError."""
        consumer = (
            await db.execute(select(Consumer).where(Consumer.id == consumer_id))
        ).scalar_one_or_none()
        if consumer is None:
            raise NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")
        return ConsumerResponse.model_validate(consumer)

    @staticmethod
    async def update_consumer(
        db: AsyncSession,
        consumer_id: uuid.UUID,
        payload: ConsumerUpdate,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str = AuditActorRole.ADMIN,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> ConsumerResponse:
        """Apply partial ConsumerUpdate, audit changed field names only, and commit."""
        consumer = (
            await db.execute(select(Consumer).where(Consumer.id == consumer_id))
        ).scalar_one_or_none()
        if consumer is None:
            raise NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")

        updates = payload.model_dump(exclude_unset=True)
        if "phone_number" in updates and updates["phone_number"] != consumer.phone_number:
            duplicate = (
                await db.execute(
                    select(Consumer.id)
                    .where(
                        Consumer.phone_number == updates["phone_number"],
                        Consumer.id != consumer_id,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if duplicate is not None:
                raise ConflictError(
                    "Consumer with this consumer number or phone number already exists.",
                    "CONSUMER_DUPLICATE_IDENTIFIER",
                )

        changed_fields = sorted(
            field for field, value in updates.items() if getattr(consumer, field) != value
        )
        if not changed_fields:
            return ConsumerResponse.model_validate(consumer)

        for field in changed_fields:
            setattr(consumer, field, updates[field])

        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action="CONSUMER_UPDATED",
                entity_type="consumer",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=consumer.id,
                metadata={"updated_fields": changed_fields},
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            if _is_consumer_unique_violation(exc):
                raise ConflictError(
                    "Consumer with this consumer number or phone number already exists.",
                    "CONSUMER_DUPLICATE_IDENTIFIER",
                ) from None
            raise
        except Exception:
            await db.rollback()
            raise

        await db.refresh(consumer)
        return ConsumerResponse.model_validate(consumer)

    @staticmethod
    async def _set_active_state(
        db: AsyncSession,
        consumer_id: uuid.UUID,
        *,
        is_active: bool,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str = AuditActorRole.ADMIN,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> ConsumerResponse:
        """Idempotently transition Consumer.is_active under a row lock with atomic auditing."""
        consumer = (
            await db.execute(
                select(Consumer).where(Consumer.id == consumer_id).with_for_update()
            )
        ).scalar_one_or_none()
        if consumer is None:
            raise NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")

        if consumer.is_active is is_active:
            response = ConsumerResponse.model_validate(consumer)
            await db.rollback()
            return response

        consumer.is_active = is_active
        action = "CONSUMER_ACTIVATED" if is_active else "CONSUMER_DEACTIVATED"
        try:
            await db.flush()
            await AuditService.record_event(
                db,
                action=action,
                entity_type="consumer",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=consumer.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await db.commit()
            await db.refresh(consumer)
        except Exception:
            await db.rollback()
            raise

        return ConsumerResponse.model_validate(consumer)

    @staticmethod
    async def activate_consumer(
        db: AsyncSession,
        consumer_id: uuid.UUID,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str = AuditActorRole.ADMIN,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> ConsumerResponse:
        """Activate a Consumer and record CONSUMER_ACTIVATED when state changes."""
        return await ConsumerService._set_active_state(
            db,
            consumer_id,
            is_active=True,
            actor_id=actor_id,
            actor_role=actor_role,
            ip_address=ip_address,
            request_id=request_id,
        )

    @staticmethod
    async def deactivate_consumer(
        db: AsyncSession,
        consumer_id: uuid.UUID,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str = AuditActorRole.ADMIN,
        ip_address: str | None = None,
        request_id: str | None = None,
    ) -> ConsumerResponse:
        """Deactivate a Consumer and record CONSUMER_DEACTIVATED when state changes."""
        return await ConsumerService._set_active_state(
            db,
            consumer_id,
            is_active=False,
            actor_id=actor_id,
            actor_role=actor_role,
            ip_address=ip_address,
            request_id=request_id,
        )

    @staticmethod
    async def reveal_consumer_phone(
        db: AsyncSession,
        consumer_id: uuid.UUID,
        *,
        actor_id: uuid.UUID,
        actor_role: AuditActorRole | str = AuditActorRole.ADMIN,
        ip_address: str | None = None,
        request_id: str | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> ConsumerPhoneRevealResponse:
        """Rate-limit and audit Admin phone-number reveal, returning unmasked phone_number."""
        limiter = rate_limiter if rate_limiter is not None else get_rate_limiter()
        limit_result = await limiter.check(
            admin_key("consumer_phone_reveal", actor_id),
            CONSUMER_PHONE_REVEAL_POLICY,
        )
        if not limit_result.allowed:
            raise RateLimitExceededError(
                limit_result.retry_after_seconds,
                error_code="CONSUMER_PHONE_REVEAL_RATE_LIMITED",
            )

        consumer = (
            await db.execute(select(Consumer).where(Consumer.id == consumer_id))
        ).scalar_one_or_none()
        if consumer is None:
            raise NotFoundError("Consumer not found.", "CONSUMER_NOT_FOUND")

        try:
            await AuditService.record_event(
                db,
                action="CONSUMER_PHONE_REVEALED",
                entity_type="consumer",
                actor_id=actor_id,
                actor_role=actor_role,
                entity_id=consumer.id,
                ip_address=ip_address,
                request_id=_sanitize_request_id(request_id),
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        return ConsumerPhoneRevealResponse(
            consumer_id=consumer.id,
            phone_number=consumer.phone_number,
        )
