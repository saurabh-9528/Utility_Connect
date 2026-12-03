"""WhatsApp webhook verification, wamid idempotency, and conversational state machine."""

import hashlib
import hmac
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import RateLimitExceededError
from app.core.rate_limit import (
    WHATSAPP_VERIFY_FAIL_POLICY,
    WHATSAPP_WEBHOOK_PHONE_POLICY,
    RateLimiter,
    get_rate_limiter,
    phone_key,
)
from app.core.security import verify_password
from app.modules.audit.schemas import AuditActorRole
from app.modules.billing.service import BillingService
from app.modules.consumers.models import Consumer
from app.modules.consumers.schemas import normalize_consumer_number, normalize_phone_number
from app.modules.grievances.models import (
    Grievance,
    GrievanceActorType,
    GrievanceCategory,
)
from app.modules.grievances.schemas import GrievanceCreate
from app.modules.grievances.service import GrievanceService
from app.modules.readings.models import ReadingValidationStatus
from app.modules.readings.schemas import MeterReadingSubmit
from app.modules.readings.service import ReadingService
from app.modules.whatsapp.models import (
    WhatsAppDirection,
    WhatsAppMessage,
    WhatsAppMessageStatus,
    WhatsAppMessageType,
    WhatsAppSession,
    WhatsAppSessionState,
)
from app.modules.whatsapp.schemas import InboundWhatsAppMessage, WebhookProcessResponse
from app.modules.whatsapp.transport import WhatsAppTransport

_MAX_CONTENT_SUMMARY_LEN = 500
_MAX_FAILED_ATTEMPTS = 5
_LOCKOUT_MINUTES = 15
_LOGOUT_COMMANDS = frozenset({"LOGOUT", "EXIT"})
_CHECK_BILL_COMMANDS = frozenset({"CHECK_BILL", "BILL", "1"})
_SUBMIT_READING_COMMANDS = frozenset({"SUBMIT_READING", "READING", "2"})
_FILE_GRIEVANCE_COMMANDS = frozenset({"FILE_GRIEVANCE", "GRIEVANCE", "3"})
_TRACK_TICKET_COMMANDS = frozenset({"TRACK_TICKET", "TRACK", "4"})
_DIRECT_INTENTS = frozenset(
    {"MENU", "SUBMIT_READING", "CHECK_BILL", "FILE_GRIEVANCE", "TRACK_TICKET"}
)
_CONSUMER_NUMBER_HINT_RE = re.compile(r"^[A-Z0-9-]{3,32}$")
_NUMERIC_READING_RE = re.compile(r"^\d+(?:\.\d{1,2})?$")
_GRIEVANCE_CATEGORY_BY_CHOICE: dict[str, GrievanceCategory] = {
    "1": GrievanceCategory.HIGH_BILL,
    "HIGH_BILL": GrievanceCategory.HIGH_BILL,
    "2": GrievanceCategory.WRONG_READING,
    "WRONG_READING": GrievanceCategory.WRONG_READING,
    "3": GrievanceCategory.ESTIMATED_BILL,
    "ESTIMATED_BILL": GrievanceCategory.ESTIMATED_BILL,
    "4": GrievanceCategory.PAYMENT_NOT_REFLECTED,
    "PAYMENT_NOT_REFLECTED": GrievanceCategory.PAYMENT_NOT_REFLECTED,
    "5": GrievanceCategory.OTHER,
    "OTHER": GrievanceCategory.OTHER,
}
_VERIFIED_MENU_TEXT = (
    "Reply with:\n"
    "1 / CHECK_BILL - View latest sample bill\n"
    "2 / SUBMIT_READING - Submit meter reading\n"
    "3 / FILE_GRIEVANCE - Register billing grievance\n"
    "4 / TRACK_TICKET - Track grievance ticket\n"
    "LOGOUT - End session"
)


def _normalize_inbound_phone(raw_phone: str) -> str:
    """Normalize Meta webhook `from` digits into strict E.164 format."""
    cleaned = raw_phone.strip()
    if not cleaned.startswith("+"):
        cleaned = f"+{cleaned}"
    return normalize_phone_number(cleaned)


def _format_bill_reply(bill: Any) -> str:
    """Format a BillingRecordSummary into a concise demo-labeled WhatsApp message."""
    sample_tag = " [Sample/Demo Data]" if bill.is_sample_data else ""
    return (
        f"Latest Bill Summary{sample_tag}:\n"
        f"Bill No: {bill.bill_number}\n"
        f"Period: {bill.billing_period}\n"
        f"Readings: {bill.previous_reading} -> {bill.current_reading} "
        f"({bill.units_consumed} units)\n"
        f"Amount Due: {bill.amount_due}\n"
        f"Due Date: {bill.due_date.isoformat()}\n"
        f"Status: {bill.status}"
    )


class WhatsAppService:
    """Business logic for WhatsApp webhook security, idempotency, and consumer flows."""

    @staticmethod
    def verify_webhook_signature(
        raw_body: bytes,
        signature_header: str | None,
        app_secret: str,
    ) -> bool:
        """Verify Meta `X-Hub-Signature-256` (`sha256=<hex>`) in constant time."""
        if not app_secret or not signature_header:
            return False
        prefix = "sha256="
        if not signature_header.startswith(prefix):
            return False
        provided_sig = signature_header[len(prefix) :].strip().lower()
        if len(provided_sig) != 64:
            return False
        expected_sig = hmac.new(
            app_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(provided_sig, expected_sig)

    @staticmethod
    def extract_inbound_messages(payload: dict[str, Any]) -> list[InboundWhatsAppMessage]:
        """Extract normalized inbound messages from a Meta Cloud API webhook payload."""
        extracted: list[InboundWhatsAppMessage] = []
        entries = payload.get("entry")
        if not isinstance(entries, list):
            return extracted

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            changes = entry.get("changes")
            if not isinstance(changes, list):
                continue
            for change in changes:
                if not isinstance(change, dict):
                    continue
                value = change.get("value")
                if not isinstance(value, dict):
                    continue
                messages = value.get("messages")
                if not isinstance(messages, list):
                    continue
                for msg in messages:
                    if not isinstance(msg, dict):
                        continue
                    wamid = str(msg.get("id") or "").strip()
                    raw_from = str(msg.get("from") or "").strip()
                    if not wamid or not raw_from:
                        continue
                    phone_number = _normalize_inbound_phone(raw_from)
                    raw_type = str(msg.get("type") or "text").strip().lower()

                    if raw_type == "image":
                        msg_type = WhatsAppMessageType.IMAGE
                        caption = ""
                        image_obj = msg.get("image")
                        if isinstance(image_obj, dict):
                            caption = str(image_obj.get("caption") or "").strip()
                        text_body = caption or "[IMAGE]"
                    elif raw_type == "interactive":
                        msg_type = WhatsAppMessageType.INTERACTIVE
                        text_body = ""
                        interactive = msg.get("interactive")
                        if isinstance(interactive, dict):
                            for key in ("button_reply", "list_reply"):
                                reply = interactive.get(key)
                                if isinstance(reply, dict):
                                    text_body = str(
                                        reply.get("id") or reply.get("title") or ""
                                    ).strip()
                                    break
                    else:
                        msg_type = WhatsAppMessageType.TEXT
                        text_obj = msg.get("text")
                        text_body = (
                            str(text_obj.get("body") or "").strip()
                            if isinstance(text_obj, dict)
                            else ""
                        )

                    extracted.append(
                        InboundWhatsAppMessage(
                            wamid=wamid,
                            phone_number=phone_number,
                            message_type=msg_type,
                            text_body=text_body,
                        )
                    )
        return extracted

    @staticmethod
    async def _get_or_create_session(
        db: AsyncSession,
        phone_number: str,
    ) -> WhatsAppSession:
        """Fetch existing WhatsAppSession with FOR UPDATE lock, or create a new IDLE session."""
        session = (
            await db.execute(
                select(WhatsAppSession)
                .where(WhatsAppSession.phone_number == phone_number)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if session is not None:
            return session

        session = WhatsAppSession(
            phone_number=phone_number,
            current_state=WhatsAppSessionState.IDLE.value,
            state_payload={},
            is_verified=False,
            failed_attempts=0,
        )
        db.add(session)
        await db.flush()
        return session

    @staticmethod
    def _reset_session(session: WhatsAppSession) -> None:
        session.consumer_id = None
        session.current_state = WhatsAppSessionState.IDLE.value
        session.state_payload = {}
        session.is_verified = False
        session.expires_at = None

    @staticmethod
    async def _record_verification_failure(
        session: WhatsAppSession,
        *,
        rate_limiter: RateLimiter,
        now: datetime,
    ) -> bool:
        """Increment failure counters and lock session when limit is reached.

        Returns True if the session is now locked.
        """
        session.failed_attempts += 1
        limit_result = await rate_limiter.check(
            phone_key("wa_verify_fail", session.phone_number),
            WHATSAPP_VERIFY_FAIL_POLICY,
        )
        if session.failed_attempts >= _MAX_FAILED_ATTEMPTS or not limit_result.allowed:
            session.locked_until = now + timedelta(minutes=_LOCKOUT_MINUTES)
            return True
        return False

    @staticmethod
    async def _complete_verification(
        db: AsyncSession,
        session: WhatsAppSession,
        consumer: Consumer,
        *,
        now: datetime,
        ttl_minutes: int,
    ) -> str:
        """Mark session verified and dispatch any pending post-verification intent."""
        pending_intent = str((session.state_payload or {}).get("pending_intent") or "")
        session.consumer_id = consumer.id
        session.current_state = WhatsAppSessionState.VERIFIED.value
        session.is_verified = True
        session.failed_attempts = 0
        session.locked_until = None
        session.expires_at = now + timedelta(minutes=ttl_minutes)
        session.state_payload = {}

        if pending_intent == "CHECK_BILL":
            bill = await BillingService.get_latest_bill_for_consumer(db, consumer.id)
            if bill is None:
                return (
                    f"Verified {consumer.consumer_number}. "
                    "No sample billing records were found. Send LOGOUT to exit."
                )
            return f"Verified {consumer.consumer_number}.\n{_format_bill_reply(bill)}"

        if pending_intent == "SUBMIT_READING":
            session.current_state = WhatsAppSessionState.AWAITING_READING_INPUT.value
            return (
                f"Verified {consumer.consumer_number}. "
                "Please send your meter reading value (or meter photo)."
            )

        if pending_intent == "FILE_GRIEVANCE":
            session.current_state = WhatsAppSessionState.AWAITING_GRIEVANCE_CATEGORY.value
            return (
                f"Verified {consumer.consumer_number}. Select grievance category:\n"
                "1: HIGH_BILL, 2: WRONG_READING, 3: ESTIMATED_BILL, "
                "4: PAYMENT_NOT_REFLECTED, 5: OTHER"
            )

        if pending_intent == "TRACK_TICKET":
            session.current_state = WhatsAppSessionState.AWAITING_TICKET_ID.value
            return (
                f"Verified {consumer.consumer_number}. "
                "Please enter your Ticket ID (e.g., UC-GRV-20261203-XXXX)."
            )

        return f"Verified {consumer.consumer_number}.\n{_VERIFIED_MENU_TEXT}"

    @staticmethod
    async def _process_state_machine(
        db: AsyncSession,
        session: WhatsAppSession,
        inbound: InboundWhatsAppMessage,
        *,
        rate_limiter: RateLimiter,
        settings: Settings,
        now: datetime,
    ) -> str:
        """Advance the conversational state machine and return the outbound reply text."""
        text = inbound.text_body.strip()
        upper = text.upper()

        # Expire stale verified sessions before processing.
        if session.is_verified and session.expires_at is not None and session.expires_at <= now:
            WhatsAppService._reset_session(session)

        if session.locked_until is not None and session.locked_until > now:
            return (
                "Too many failed verification attempts. "
                "Please wait 15 minutes before trying again."
            )
        if session.locked_until is not None and session.locked_until <= now:
            session.locked_until = None
            session.failed_attempts = 0

        if upper in _LOGOUT_COMMANDS:
            WhatsAppService._reset_session(session)
            return "You have been logged out. Send MENU or your Consumer Number to start again."

        if session.is_verified and session.consumer_id is not None:
            session.expires_at = now + timedelta(minutes=settings.whatsapp_session_ttl_minutes)
            state = session.current_state

            if upper == "CANCEL" and state != WhatsAppSessionState.VERIFIED.value:
                session.current_state = WhatsAppSessionState.VERIFIED.value
                session.state_payload = {}
                return f"Cancelled.\n{_VERIFIED_MENU_TEXT}"

            if state == WhatsAppSessionState.AWAITING_READING_INPUT.value:
                if not _NUMERIC_READING_RE.fullmatch(text):
                    return (
                        "Please enter a numeric meter reading value (e.g., 1680 or 1680.50), "
                        "or send CANCEL."
                    )
                session.state_payload = {
                    "reading_value": text,
                    "image_path": f"whatsapp-{inbound.wamid}.jpg",
                }
                session.current_state = WhatsAppSessionState.AWAITING_READING_CONFIRM.value
                return (
                    f"Confirm meter reading {text}? " "Reply CONFIRM to submit or CANCEL to abort."
                )

            if state == WhatsAppSessionState.AWAITING_READING_CONFIRM.value:
                if upper in {"CONFIRM", "YES"}:
                    payload_data = session.state_payload or {}
                    try:
                        val = Decimal(str(payload_data.get("reading_value", "")))
                    except InvalidOperation:
                        session.current_state = WhatsAppSessionState.VERIFIED.value
                        session.state_payload = {}
                        return f"Invalid reading state reset.\n{_VERIFIED_MENU_TEXT}"

                    image_path = str(
                        payload_data.get("image_path") or f"whatsapp-{inbound.wamid}.jpg"
                    )
                    reading = await ReadingService.submit_reading(
                        db,
                        session.consumer_id,
                        MeterReadingSubmit(
                            image_path=image_path,
                            consumer_confirmed_value=val,
                            ocr_extracted_value=None,
                            ocr_confidence=None,
                        ),
                        actor_id=None,
                        actor_role=AuditActorRole.SYSTEM,
                    )
                    session.current_state = WhatsAppSessionState.VERIFIED.value
                    session.state_payload = {}
                    if reading.validation_status == ReadingValidationStatus.AUTO_APPROVED:
                        return f"Meter reading {val} submitted and auto-approved."
                    return (
                        f"Meter reading {val} submitted and routed for staff review "
                        "(PENDING_REVIEW)."
                    )
                return "Reply CONFIRM to submit your reading or CANCEL to abort."

            if state == WhatsAppSessionState.AWAITING_GRIEVANCE_CATEGORY.value:
                category = _GRIEVANCE_CATEGORY_BY_CHOICE.get(upper)
                if category is None:
                    return (
                        "Invalid category. Reply 1 (HIGH_BILL), 2 (WRONG_READING), "
                        "3 (ESTIMATED_BILL), 4 (PAYMENT_NOT_REFLECTED), or 5 (OTHER)."
                    )
                session.state_payload = {"category": category.value}
                session.current_state = WhatsAppSessionState.AWAITING_GRIEVANCE_DESCRIPTION.value
                return (
                    f"Category {category.value} selected. "
                    "Please describe your billing issue (at least 5 characters)."
                )

            if state == WhatsAppSessionState.AWAITING_GRIEVANCE_DESCRIPTION.value:
                if len(text) < 5:
                    return "Description must be at least 5 characters. Please try again or CANCEL."
                cat_val = str((session.state_payload or {}).get("category") or "OTHER")
                created_grv = await GrievanceService.create_grievance(
                    db,
                    GrievanceCreate(
                        consumer_id=session.consumer_id,
                        category=GrievanceCategory(cat_val),
                        description=text,
                    ),
                    actor_id=None,
                    actor_role=AuditActorRole.SYSTEM,
                    actor_type=GrievanceActorType.CONSUMER,
                )
                session.current_state = WhatsAppSessionState.VERIFIED.value
                session.state_payload = {}
                return (
                    f"Grievance registered! Your Ticket ID is {created_grv.ticket_id} "
                    f"(Status: {created_grv.status})."
                )

            if state == WhatsAppSessionState.AWAITING_TICKET_ID.value:
                ticket_row = (
                    await db.execute(
                        select(Grievance).where(
                            Grievance.ticket_id == upper,
                            Grievance.consumer_id == session.consumer_id,
                        )
                    )
                ).scalar_one_or_none()
                session.current_state = WhatsAppSessionState.VERIFIED.value
                session.state_payload = {}
                if ticket_row is None:
                    return f"No matching ticket {upper} was found for your account."
                return (
                    f"Ticket {ticket_row.ticket_id}: Status is {ticket_row.status} "
                    f"(Category: {ticket_row.category})."
                )

            if upper in _CHECK_BILL_COMMANDS:
                bill = await BillingService.get_latest_bill_for_consumer(db, session.consumer_id)
                if bill is None:
                    return "No sample billing records found for your account."
                return _format_bill_reply(bill)

            if upper in _SUBMIT_READING_COMMANDS:
                session.current_state = WhatsAppSessionState.AWAITING_READING_INPUT.value
                session.state_payload = {}
                return "Please enter your numeric meter reading value (e.g., 1680)."

            if upper in _FILE_GRIEVANCE_COMMANDS:
                session.current_state = WhatsAppSessionState.AWAITING_GRIEVANCE_CATEGORY.value
                session.state_payload = {}
                return (
                    "Select grievance category:\n"
                    "1: HIGH_BILL, 2: WRONG_READING, 3: ESTIMATED_BILL, "
                    "4: PAYMENT_NOT_REFLECTED, 5: OTHER"
                )

            if upper in _TRACK_TICKET_COMMANDS:
                recent = (
                    await db.execute(
                        select(Grievance.ticket_id, Grievance.status)
                        .where(Grievance.consumer_id == session.consumer_id)
                        .order_by(Grievance.created_at.desc())
                        .limit(3)
                    )
                ).all()
                session.current_state = WhatsAppSessionState.AWAITING_TICKET_ID.value
                session.state_payload = {}
                if recent:
                    listing = ", ".join(f"{t} ({s})" for t, s in recent)
                    return f"Recent tickets: {listing}. Enter a Ticket ID to inspect."
                return "Please enter your Ticket ID (e.g., UC-GRV-20261203-XXXX)."

            return f"You are verified.\n{_VERIFIED_MENU_TEXT}"

        # Unverified flow
        if session.current_state == WhatsAppSessionState.IDLE.value:
            if upper in _DIRECT_INTENTS and upper != "MENU":
                session.state_payload = {"pending_intent": upper}
                session.current_state = WhatsAppSessionState.AWAITING_CONSUMER_NUMBER.value
                return (
                    "Welcome to Utility Connect. "
                    "Please reply with your Consumer Number (e.g., UC-100001)."
                )

            if upper not in {
                "",
                "HI",
                "HELLO",
                "MENU",
                "START",
            } and _CONSUMER_NUMBER_HINT_RE.fullmatch(upper):
                session.current_state = WhatsAppSessionState.AWAITING_CONSUMER_NUMBER.value
            else:
                session.current_state = WhatsAppSessionState.AWAITING_CONSUMER_NUMBER.value
                return (
                    "Welcome to Utility Connect. "
                    "Please reply with your Consumer Number (e.g., UC-100001)."
                )

        if session.current_state == WhatsAppSessionState.AWAITING_CONSUMER_NUMBER.value:
            try:
                normalized_num = normalize_consumer_number(text)
            except ValueError:
                return (
                    "Invalid Consumer Number format. "
                    "Please enter a valid Consumer Number (e.g., UC-100001)."
                )

            consumer = (
                await db.execute(
                    select(Consumer).where(
                        Consumer.consumer_number == normalized_num,
                        Consumer.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()

            if consumer is None:
                locked = await WhatsAppService._record_verification_failure(
                    session, rate_limiter=rate_limiter, now=now
                )
                if locked:
                    return (
                        "Too many failed verification attempts. "
                        "Please wait 15 minutes before trying again."
                    )
                return "Consumer number not found or inactive. Please check and try again."

            if consumer.phone_number == session.phone_number:
                return await WhatsAppService._complete_verification(
                    db,
                    session,
                    consumer,
                    now=now,
                    ttl_minutes=settings.whatsapp_session_ttl_minutes,
                )

            if consumer.demo_pin_hash is None:
                locked = await WhatsAppService._record_verification_failure(
                    session, rate_limiter=rate_limiter, now=now
                )
                if locked:
                    return (
                        "Too many failed verification attempts. "
                        "Please wait 15 minutes before trying again."
                    )
                return (
                    "Your WhatsApp phone number does not match this consumer record "
                    "and no demo PIN is configured."
                )

            payload_copy = dict(session.state_payload or {})
            payload_copy["pending_consumer_id"] = str(consumer.id)
            session.state_payload = payload_copy
            session.current_state = WhatsAppSessionState.AWAITING_PIN.value
            return (
                f"Consumer {consumer.consumer_number} found. "
                "Please enter your demo PIN to verify access."
            )

        if session.current_state == WhatsAppSessionState.AWAITING_PIN.value:
            pending_id_raw = (session.state_payload or {}).get("pending_consumer_id")
            consumer: Consumer | None = None
            if pending_id_raw:
                try:
                    consumer_uuid = uuid.UUID(str(pending_id_raw))
                    consumer = (
                        await db.execute(
                            select(Consumer).where(
                                Consumer.id == consumer_uuid,
                                Consumer.is_active.is_(True),
                            )
                        )
                    ).scalar_one_or_none()
                except ValueError:
                    consumer = None

            if consumer is None or consumer.demo_pin_hash is None:
                WhatsAppService._reset_session(session)
                return "Session reset. Please reply with your Consumer Number (e.g., UC-100001)."

            if not verify_password(text, consumer.demo_pin_hash):
                locked = await WhatsAppService._record_verification_failure(
                    session, rate_limiter=rate_limiter, now=now
                )
                if locked:
                    WhatsAppService._reset_session(session)
                    session.locked_until = now + timedelta(minutes=_LOCKOUT_MINUTES)
                    return (
                        "Too many failed verification attempts. "
                        "Please wait 15 minutes before trying again."
                    )
                return "Invalid demo PIN. Please try again or send EXIT to cancel."

            return await WhatsAppService._complete_verification(
                db,
                session,
                consumer,
                now=now,
                ttl_minutes=settings.whatsapp_session_ttl_minutes,
            )

        WhatsAppService._reset_session(session)
        return (
            "Welcome to Utility Connect. "
            "Please reply with your Consumer Number (e.g., UC-100001)."
        )

    @staticmethod
    async def handle_webhook_payload(
        db: AsyncSession,
        payload: dict[str, Any],
        *,
        transport: WhatsAppTransport,
        rate_limiter: RateLimiter | None = None,
        settings: Settings | None = None,
    ) -> WebhookProcessResponse:
        """Process inbound webhook messages with rate limiting and `wamid` idempotency."""
        cfg = settings if settings is not None else get_settings()
        limiter = rate_limiter if rate_limiter is not None else get_rate_limiter()
        messages = WhatsAppService.extract_inbound_messages(payload)

        processed = 0
        duplicates_ignored = 0
        now = datetime.now(UTC)

        try:
            for inbound in messages:
                limit_res = await limiter.check(
                    phone_key("wa_webhook", inbound.phone_number),
                    WHATSAPP_WEBHOOK_PHONE_POLICY,
                )
                if not limit_res.allowed:
                    raise RateLimitExceededError(
                        limit_res.retry_after_seconds,
                        error_code="WHATSAPP_WEBHOOK_RATE_LIMITED",
                    )

                existing_msg = (
                    await db.execute(
                        select(WhatsAppMessage.id).where(WhatsAppMessage.wamid == inbound.wamid)
                    )
                ).scalar_one_or_none()
                if existing_msg is not None:
                    duplicates_ignored += 1
                    continue

                inbound_row = WhatsAppMessage(
                    wamid=inbound.wamid,
                    phone_number=inbound.phone_number,
                    direction=WhatsAppDirection.INBOUND.value,
                    message_type=inbound.message_type.value,
                    content_summary=inbound.text_body[:_MAX_CONTENT_SUMMARY_LEN] or "[EMPTY]",
                    status=WhatsAppMessageStatus.RECEIVED.value,
                )
                try:
                    async with db.begin_nested():
                        db.add(inbound_row)
                        await db.flush()
                except IntegrityError:
                    duplicates_ignored += 1
                    continue

                session = await WhatsAppService._get_or_create_session(db, inbound.phone_number)
                reply_text = await WhatsAppService._process_state_machine(
                    db,
                    session,
                    inbound,
                    rate_limiter=limiter,
                    settings=cfg,
                    now=now,
                )
                await transport.send_text(
                    db,
                    phone_number=inbound.phone_number,
                    text=reply_text,
                )
                processed += 1

            await db.commit()
        except Exception:
            await db.rollback()
            raise

        return WebhookProcessResponse(
            status="ok",
            processed=processed,
            duplicates_ignored=duplicates_ignored,
        )
