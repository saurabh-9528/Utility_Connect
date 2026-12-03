"""Unit tests for ConsumerService CRUD operations (mocked AsyncSession, no live DB)."""

import logging
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, RateLimitExceededError
from app.core.rate_limit import InMemoryRateLimiter, admin_key
from app.core.security import verify_password
from app.modules.audit.models import AuditLog
from app.modules.audit.schemas import AuditActorRole
from app.modules.consumers.models import Consumer
from app.modules.consumers.schemas import (
    ConsumerCreate,
    ConsumerPhoneRevealResponse,
    ConsumerUpdate,
)
from app.modules.consumers.service import (
    ConsumerService,
    _escape_like,
    _is_consumer_unique_violation,
)


def _scalar_result(value: object) -> MagicMock:
    res = MagicMock()
    res.scalar_one_or_none.return_value = value
    res.scalar_one.return_value = value
    return res


def _scalars_result(values: list[object]) -> MagicMock:
    scalars = MagicMock()
    scalars.all.return_value = values
    res = MagicMock()
    res.scalars.return_value = scalars
    return res


def _make_mock_db(execute_results: list[object] | None = None) -> AsyncMock:
    db = AsyncMock(spec=AsyncSession)
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.refresh = AsyncMock()
    if execute_results is not None:
        db.execute = AsyncMock(side_effect=execute_results)
    else:
        db.execute = AsyncMock(return_value=_scalar_result(None))
    return db


def _make_consumer(
    *,
    consumer_number: str = "UC-100045",
    phone_number: str = "+919876543210",
    demo_pin_hash: str | None = None,
    is_active: bool = True,
) -> Consumer:
    now = datetime.now(UTC)
    return Consumer(
        id=uuid.uuid4(),
        consumer_number=consumer_number,
        full_name="Aarav Sharma",
        phone_number=phone_number,
        demo_pin_hash=demo_pin_hash,
        expected_digit_count=6,
        address="12 MG Road",
        meter_serial="MTR-9001",
        tariff_category="DOMESTIC",
        is_active=is_active,
        is_sample_data=False,
        created_at=now,
        updated_at=now,
    )


def _create_payload(**overrides: object) -> ConsumerCreate:
    data: dict[str, object] = {
        "consumer_number": "uc-100045",
        "full_name": "Aarav Sharma",
        "phone_number": "+91 98765-43210",
        "address": "12 MG Road",
        "meter_serial": "MTR-9001",
        "tariff_category": "DOMESTIC",
    }
    data.update(overrides)
    return ConsumerCreate(**data)  # type: ignore[arg-type]


class _FakePgError(Exception):
    def __init__(self, msg: str, *, sqlstate: str, constraint_name: str | None = None) -> None:
        super().__init__(msg)
        self.sqlstate = sqlstate
        self.constraint_name = constraint_name


# ---------------------------------------------------------------------------
# Create tests
# ---------------------------------------------------------------------------


async def test_create_consumer_without_and_with_demo_pin(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Create hashes optional demo_pin with Argon2id, audits CONSUMER_CREATED, and commits."""
    admin_id = uuid.uuid4()
    now = datetime.now(UTC)

    # 1. Without demo_pin
    db_no_pin = _make_mock_db([_scalar_result(None)])

    async def _refresh_no_pin(obj: Consumer) -> None:
        obj.id = obj.id or uuid.uuid4()
        obj.created_at = now
        obj.updated_at = now

    db_no_pin.refresh.side_effect = _refresh_no_pin

    resp_no_pin = await ConsumerService.create_consumer(
        db_no_pin,
        _create_payload(),
        actor_id=admin_id,
        ip_address="198.51.100.1",
        request_id="req-c-1",
    )
    assert resp_no_pin.consumer_number == "UC-100045"
    assert resp_no_pin.phone_number == "+91******3210"
    assert resp_no_pin.has_demo_pin is False
    added_consumer = db_no_pin.add.call_args_list[0].args[0]
    assert isinstance(added_consumer, Consumer)
    assert added_consumer.demo_pin_hash is None
    added_audit = db_no_pin.add.call_args_list[1].args[0]
    assert isinstance(added_audit, AuditLog)
    assert added_audit.action == "CONSUMER_CREATED"
    assert added_audit.actor_id == admin_id
    assert added_audit.actor_role == AuditActorRole.ADMIN.value
    db_no_pin.commit.assert_awaited_once()

    # 2. With demo_pin
    db_with_pin = _make_mock_db([_scalar_result(None)])
    db_with_pin.refresh.side_effect = _refresh_no_pin
    raw_pin = "482910"

    with caplog.at_level(logging.DEBUG):
        resp_pin = await ConsumerService.create_consumer(
            db_with_pin,
            _create_payload(demo_pin=raw_pin, is_sample_data=True),
            actor_id=admin_id,
            request_id="bad\nreq",
        )

    assert resp_pin.has_demo_pin is True
    assert resp_pin.is_sample_data is True
    assert raw_pin not in resp_pin.model_dump_json()
    assert raw_pin not in caplog.text
    stored_consumer = db_with_pin.add.call_args_list[0].args[0]
    assert stored_consumer.demo_pin_hash is not None
    assert stored_consumer.demo_pin_hash.startswith("$argon2id$")
    assert verify_password(raw_pin, stored_consumer.demo_pin_hash) is True
    stored_audit = db_with_pin.add.call_args_list[1].args[0]
    assert stored_audit.metadata_ == {}
    assert raw_pin not in str(stored_audit.metadata_)


async def test_create_consumer_duplicate_and_integrity_error_handling() -> None:
    """Pre-checks and unique IntegrityError raise ConflictError; other IntegrityError bubbles."""
    admin_id = uuid.uuid4()

    # 1. Pre-check duplicate
    db_dup = _make_mock_db([_scalar_result(uuid.uuid4())])
    with pytest.raises(ConflictError) as exc_dup:
        await ConsumerService.create_consumer(db_dup, _create_payload(), actor_id=admin_id)
    assert exc_dup.value.status_code == 409
    assert exc_dup.value.error_code == "CONSUMER_DUPLICATE_IDENTIFIER"
    db_dup.add.assert_not_called()

    # 2. Concurrent unique constraint violation (23505 on uq_consumers_phone_number)
    db_race = _make_mock_db([_scalar_result(None)])
    db_race.flush.side_effect = IntegrityError(
        "INSERT INTO consumers ...",
        {},
        _FakePgError(
            "duplicate key",
            sqlstate="23505",
            constraint_name="uq_consumers_phone_number",
        ),
    )
    with pytest.raises(ConflictError) as exc_race:
        await ConsumerService.create_consumer(db_race, _create_payload(), actor_id=admin_id)
    assert exc_race.value.error_code == "CONSUMER_DUPLICATE_IDENTIFIER"
    assert "uq_consumers_phone_number" not in exc_race.value.detail
    db_race.rollback.assert_awaited_once()
    db_race.commit.assert_not_awaited()

    # 3. Unrelated IntegrityError (e.g. CHECK constraint 23514) rolls back and propagates
    db_other = _make_mock_db([_scalar_result(None)])
    db_other.flush.side_effect = IntegrityError(
        "INSERT INTO consumers ...",
        {},
        _FakePgError(
            "check violation",
            sqlstate="23514",
            constraint_name="ck_consumers_expected_digit_count_range",
        ),
    )
    with pytest.raises(IntegrityError):
        await ConsumerService.create_consumer(db_other, _create_payload(), actor_id=admin_id)
    db_other.rollback.assert_awaited_once()
    db_other.commit.assert_not_awaited()

    # 4. Unrelated SQLSTATE 23505 unique violation rolls back and propagates IntegrityError
    db_unrelated_uq = _make_mock_db([_scalar_result(None)])
    db_unrelated_uq.flush.side_effect = IntegrityError(
        "INSERT INTO audit_logs ...",
        {},
        _FakePgError(
            "duplicate key",
            sqlstate="23505",
            constraint_name="uq_other_table_col",
        ),
    )
    with pytest.raises(IntegrityError):
        await ConsumerService.create_consumer(db_unrelated_uq, _create_payload(), actor_id=admin_id)
    db_unrelated_uq.rollback.assert_awaited_once()
    db_unrelated_uq.commit.assert_not_awaited()

    # 5. Commit-time IntegrityError on uq_consumers_consumer_number -> rollback + ConflictError
    db_commit_race = _make_mock_db([_scalar_result(None)])
    db_commit_race.commit.side_effect = IntegrityError(
        "COMMIT ...",
        {},
        _FakePgError(
            "duplicate key",
            sqlstate="23505",
            constraint_name="uq_consumers_consumer_number",
        ),
    )
    with pytest.raises(ConflictError) as exc_commit_race:
        await ConsumerService.create_consumer(db_commit_race, _create_payload(), actor_id=admin_id)
    assert exc_commit_race.value.status_code == 409
    assert exc_commit_race.value.error_code == "CONSUMER_DUPLICATE_IDENTIFIER"
    assert "uq_consumers_consumer_number" not in exc_commit_race.value.detail
    assert "COMMIT" not in exc_commit_race.value.detail
    db_commit_race.rollback.assert_awaited_once()


async def test_create_and_update_audit_failure_rolls_back() -> None:
    """AuditService failure rolls back and never commits on create or update."""
    admin_id = uuid.uuid4()
    db_create = _make_mock_db([_scalar_result(None)])
    with patch(
        "app.modules.consumers.service.AuditService.record_event",
        new=AsyncMock(side_effect=RuntimeError("audit boom")),
    ):
        with pytest.raises(RuntimeError, match="audit boom"):
            await ConsumerService.create_consumer(db_create, _create_payload(), actor_id=admin_id)
    db_create.rollback.assert_awaited_once()
    db_create.commit.assert_not_awaited()

    existing = _make_consumer()
    db_update = _make_mock_db([_scalar_result(existing)])
    with patch(
        "app.modules.consumers.service.AuditService.record_event",
        new=AsyncMock(side_effect=RuntimeError("audit update boom")),
    ):
        with pytest.raises(RuntimeError, match="audit update boom"):
            await ConsumerService.update_consumer(
                db_update,
                existing.id,
                ConsumerUpdate(full_name="Updated Name"),
                actor_id=admin_id,
            )
    db_update.rollback.assert_awaited_once()
    db_update.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# List and Get tests
# ---------------------------------------------------------------------------


async def test_list_consumers_pagination_filtering_and_wildcard_escaping() -> None:
    """list_consumers handles empty short-circuit, pagination, masked phones, and LIKE escaping."""
    # Empty short-circuit: only COUNT(*) executes
    db_empty = _make_mock_db([_scalar_result(0)])
    empty_resp = await ConsumerService.list_consumers(db_empty, page=1, page_size=20)
    assert empty_resp.total == 0
    assert empty_resp.items == []
    assert db_empty.execute.await_count == 1

    # Populated page with search containing %, _, and \
    c1 = _make_consumer(consumer_number="UC-100", phone_number="+919876543210")
    db_list = _make_mock_db([_scalar_result(1), _scalars_result([c1])])
    resp = await ConsumerService.list_consumers(
        db_list,
        page=1,
        page_size=20,
        search="100%_\\",
        is_active=True,
    )
    assert resp.total == 1
    assert len(resp.items) == 1
    assert resp.items[0].phone_number == "+91******3210"

    # Verify compiled SQL escapes LIKE wildcards properly
    assert _escape_like("100%_\\") == "100\\%\\_\\\\"
    count_stmt = db_list.execute.call_args_list[0].args[0]
    compiled = str(
        count_stmt.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "100\\%%\\_\\\\" in compiled
    assert "ESCAPE '\\'" in compiled

    with pytest.raises(ValueError, match="page"):
        await ConsumerService.list_consumers(_make_mock_db(), page=0)
    with pytest.raises(ValueError, match="page_size"):
        await ConsumerService.list_consumers(_make_mock_db(), page_size=0)
    with pytest.raises(ValueError, match="page_size"):
        await ConsumerService.list_consumers(_make_mock_db(), page_size=101)
    with pytest.raises(ValueError, match="search"):
        await ConsumerService.list_consumers(_make_mock_db(), search="x" * 101)

    # Page > 1, whitespace-only search (no ILIKE), and is_active=False filtering
    c2 = _make_consumer(consumer_number="UC-200", is_active=False)
    db_page2 = _make_mock_db([_scalar_result(25), _scalars_result([c2])])
    resp_page2 = await ConsumerService.list_consumers(
        db_page2,
        page=2,
        page_size=20,
        search="   ",
        is_active=False,
    )
    assert resp_page2.total == 25
    assert resp_page2.page == 2
    assert resp_page2.page_size == 20
    assert len(resp_page2.items) == 1
    assert resp_page2.items[0].is_active is False
    data_stmt = db_page2.execute.call_args_list[1].args[0]
    compiled_data = str(
        data_stmt.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "ILIKE" not in compiled_data
    assert "consumers.is_active = false" in compiled_data
    assert "ORDER BY consumers.created_at DESC, consumers.id DESC" in compiled_data
    assert "LIMIT 20 OFFSET 20" in compiled_data


async def test_get_consumer_success_and_not_found() -> None:
    """get_consumer returns masked ConsumerResponse or raises NotFoundError."""
    consumer = _make_consumer(demo_pin_hash="$argon2id$secret")
    db_ok = _make_mock_db([_scalar_result(consumer)])
    resp = await ConsumerService.get_consumer(db_ok, consumer.id)
    assert resp.id == consumer.id
    assert resp.phone_number == "+91******3210"
    assert resp.has_demo_pin is True
    assert "$argon2id$" not in resp.model_dump_json()

    db_missing = _make_mock_db([_scalar_result(None)])
    with pytest.raises(NotFoundError) as exc_nf:
        await ConsumerService.get_consumer(db_missing, uuid.uuid4())
    assert exc_nf.value.status_code == 404
    assert exc_nf.value.error_code == "CONSUMER_NOT_FOUND"


# ---------------------------------------------------------------------------
# Update tests
# ---------------------------------------------------------------------------


async def test_update_consumer_partial_noop_and_conflicts() -> None:
    """update_consumer audits sorted changed fields, skips no-ops, and handles conflicts."""
    admin_id = uuid.uuid4()
    consumer = _make_consumer(phone_number="+919876543210")

    # 1. Partial update with actual changes
    db_ok = _make_mock_db([_scalar_result(consumer), _scalar_result(None)])
    resp = await ConsumerService.update_consumer(
        db_ok,
        consumer.id,
        ConsumerUpdate(full_name="New Name", phone_number="+919876500001"),
        actor_id=admin_id,
        request_id="req-upd-1",
    )
    assert resp.full_name == "New Name"
    assert resp.phone_number == "+91******0001"
    audit_entry = db_ok.add.call_args.args[0]
    assert isinstance(audit_entry, AuditLog)
    assert audit_entry.action == "CONSUMER_UPDATED"
    assert audit_entry.metadata_ == {
        "updated_fields": ["full_name", "phone_number"],
        "request_id": "req-upd-1",
    }
    assert "+919876500001" not in str(audit_entry.metadata_)
    assert "New Name" not in str(audit_entry.metadata_)
    db_ok.commit.assert_awaited_once()

    # 2. No-op update skips flush, audit, and commit
    db_noop = _make_mock_db([_scalar_result(consumer)])
    resp_noop = await ConsumerService.update_consumer(
        db_noop,
        consumer.id,
        ConsumerUpdate(full_name="New Name"),
        actor_id=admin_id,
    )
    assert resp_noop.full_name == "New Name"
    db_noop.flush.assert_not_awaited()
    db_noop.add.assert_not_called()
    db_noop.commit.assert_not_awaited()

    # 3. Duplicate phone pre-check -> ConflictError
    db_dup = _make_mock_db([_scalar_result(consumer), _scalar_result(uuid.uuid4())])
    with pytest.raises(ConflictError) as exc_dup:
        await ConsumerService.update_consumer(
            db_dup,
            consumer.id,
            ConsumerUpdate(phone_number="+919999988888"),
            actor_id=admin_id,
        )
    assert exc_dup.value.error_code == "CONSUMER_DUPLICATE_IDENTIFIER"
    db_dup.commit.assert_not_awaited()

    # 4. Concurrent IntegrityError on update -> rollback + ConflictError
    db_race = _make_mock_db([_scalar_result(consumer), _scalar_result(None)])
    db_race.flush.side_effect = IntegrityError(
        "UPDATE consumers ...",
        {},
        _FakePgError(
            "duplicate key",
            sqlstate="23505",
            constraint_name="uq_consumers_phone_number",
        ),
    )
    with pytest.raises(ConflictError):
        await ConsumerService.update_consumer(
            db_race,
            consumer.id,
            ConsumerUpdate(phone_number="+919999977777"),
            actor_id=admin_id,
        )
    db_race.rollback.assert_awaited_once()

    # 5. Not found on update -> NotFoundError
    db_missing = _make_mock_db([_scalar_result(None)])
    with pytest.raises(NotFoundError):
        await ConsumerService.update_consumer(
            db_missing,
            uuid.uuid4(),
            ConsumerUpdate(full_name="Ghost"),
            actor_id=admin_id,
        )

    # 6. Clearing nullable field (expected_digit_count=None) and supplying same phone_number
    consumer_with_digits = _make_consumer(phone_number="+919876543210")
    db_clear = _make_mock_db([_scalar_result(consumer_with_digits)])
    resp_clear = await ConsumerService.update_consumer(
        db_clear,
        consumer_with_digits.id,
        ConsumerUpdate(expected_digit_count=None, phone_number="+919876543210"),
        actor_id=admin_id,
    )
    assert resp_clear.expected_digit_count is None
    assert db_clear.execute.await_count == 1  # Only initial fetch; no duplicate phone lookup
    clear_audit = db_clear.add.call_args.args[0]
    assert clear_audit.metadata_ == {"updated_fields": ["expected_digit_count"]}
    db_clear.commit.assert_awaited_once()


async def test_is_consumer_unique_violation_classification_and_rollback() -> None:
    """_is_consumer_unique_violation requires exact SQLSTATE 23505 and approved constraints."""

    class _PgCodeError(Exception):
        def __init__(
            self,
            msg: str,
            *,
            pgcode: str | None = None,
            constraint_name: str | None = None,
        ) -> None:
            super().__init__(msg)
            self.pgcode = pgcode
            self.constraint_name = constraint_name

    # 1. Missing sqlstate and pgcode with matching detail text -> False
    missing_sqlstate_exc = IntegrityError(
        "INSERT INTO consumers ...",
        {},
        _PgCodeError("duplicate key uq_consumers_phone_number"),
    )
    assert _is_consumer_unique_violation(missing_sqlstate_exc) is False

    # Service-level: missing SQLSTATE rolls back and propagates IntegrityError
    db_missing_sqlstate = _make_mock_db([_scalar_result(None)])
    db_missing_sqlstate.flush.side_effect = missing_sqlstate_exc
    with pytest.raises(IntegrityError):
        await ConsumerService.create_consumer(
            db_missing_sqlstate,
            _create_payload(),
            actor_id=uuid.uuid4(),
        )
    db_missing_sqlstate.rollback.assert_awaited_once()
    db_missing_sqlstate.commit.assert_not_awaited()

    # 2. pgcode="23505" with approved constraint -> True
    pgcode_exc = IntegrityError(
        "INSERT INTO consumers ...",
        {},
        _PgCodeError(
            "duplicate key",
            pgcode="23505",
            constraint_name="uq_consumers_consumer_number",
        ),
    )
    assert _is_consumer_unique_violation(pgcode_exc) is True

    # 3. sqlstate="23505", missing constraint_name, matching exact detail text -> True
    fallback_exc = IntegrityError(
        "INSERT INTO consumers ...",
        {},
        _FakePgError(
            'duplicate key value violates unique constraint "uq_consumers_phone_number"',
            sqlstate="23505",
            constraint_name=None,
        ),
    )
    assert _is_consumer_unique_violation(fallback_exc) is True

    # 4. Unrelated constraint_name with matching detail text -> False
    unrelated_with_text_exc = IntegrityError(
        "INSERT INTO consumers ...",
        {},
        _FakePgError(
            "duplicate key mentioning uq_consumers_phone_number",
            sqlstate="23505",
            constraint_name="uq_other_table_col",
        ),
    )
    assert _is_consumer_unique_violation(unrelated_with_text_exc) is False

    # 5. Non-23505 SQLSTATE with approved constraint name -> False
    non_23505_exc = IntegrityError(
        "INSERT INTO consumers ...",
        {},
        _FakePgError(
            "check violation",
            sqlstate="23514",
            constraint_name="uq_consumers_phone_number",
        ),
    )
    assert _is_consumer_unique_violation(non_23505_exc) is False


# ---------------------------------------------------------------------------
# Lifecycle tests (activate / deactivate)
# ---------------------------------------------------------------------------


async def test_activate_and_deactivate_consumer_transitions_and_idempotency() -> None:
    """Lifecycle transitions lock row, audit changes, commit once, and release on no-op."""
    admin_id = uuid.uuid4()

    # 1. Inactive -> active
    inactive = _make_consumer(is_active=False, phone_number="+919876543210")
    db_act = _make_mock_db([_scalar_result(inactive)])
    resp_act = await ConsumerService.activate_consumer(
        db_act,
        inactive.id,
        actor_id=admin_id,
        ip_address="198.51.100.10",
        request_id="req-act-1",
    )
    assert resp_act.is_active is True
    assert resp_act.phone_number == "+91******3210"
    act_stmt = db_act.execute.call_args.args[0]
    compiled_act = str(act_stmt.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in compiled_act
    act_audit = db_act.add.call_args.args[0]
    assert isinstance(act_audit, AuditLog)
    assert act_audit.action == "CONSUMER_ACTIVATED"
    assert act_audit.metadata_ == {"request_id": "req-act-1"}
    assert db_act.flush.await_count == 2
    db_act.commit.assert_awaited_once()
    db_act.refresh.assert_awaited_once()

    # 2. Active -> inactive
    active = _make_consumer(is_active=True, phone_number="+919876543210")
    db_deact = _make_mock_db([_scalar_result(active)])
    resp_deact = await ConsumerService.deactivate_consumer(
        db_deact,
        active.id,
        actor_id=admin_id,
        request_id="req-deact-1",
    )
    assert resp_deact.is_active is False
    assert resp_deact.phone_number == "+91******3210"
    deact_audit = db_deact.add.call_args.args[0]
    assert isinstance(deact_audit, AuditLog)
    assert deact_audit.action == "CONSUMER_DEACTIVATED"
    assert deact_audit.metadata_ == {"request_id": "req-deact-1"}
    db_deact.commit.assert_awaited_once()

    # 3. Already active -> activate (idempotent, releases transaction/row lock)
    already_active = _make_consumer(is_active=True)
    db_idem_act = _make_mock_db([_scalar_result(already_active)])
    resp_idem_act = await ConsumerService.activate_consumer(
        db_idem_act,
        already_active.id,
        actor_id=admin_id,
    )
    assert resp_idem_act.is_active is True
    db_idem_act.flush.assert_not_awaited()
    db_idem_act.add.assert_not_called()
    db_idem_act.commit.assert_not_awaited()
    db_idem_act.rollback.assert_awaited_once()

    # 4. Already inactive -> deactivate (idempotent, releases transaction/row lock)
    already_inactive = _make_consumer(is_active=False)
    db_idem_deact = _make_mock_db([_scalar_result(already_inactive)])
    resp_idem_deact = await ConsumerService.deactivate_consumer(
        db_idem_deact,
        already_inactive.id,
        actor_id=admin_id,
    )
    assert resp_idem_deact.is_active is False
    db_idem_deact.flush.assert_not_awaited()
    db_idem_deact.add.assert_not_called()
    db_idem_deact.commit.assert_not_awaited()
    db_idem_deact.rollback.assert_awaited_once()


async def test_lifecycle_not_found_and_failure_rollbacks() -> None:
    """Lifecycle methods raise NotFoundError on missing row and roll back on audit/commit errors."""
    admin_id = uuid.uuid4()

    db_missing = _make_mock_db([_scalar_result(None)])
    with pytest.raises(NotFoundError) as exc_nf:
        await ConsumerService.activate_consumer(db_missing, uuid.uuid4(), actor_id=admin_id)
    assert exc_nf.value.status_code == 404
    assert exc_nf.value.error_code == "CONSUMER_NOT_FOUND"

    # Audit failure rolls back and never commits
    inactive = _make_consumer(is_active=False)
    db_audit_fail = _make_mock_db([_scalar_result(inactive)])
    with patch(
        "app.modules.consumers.service.AuditService.record_event",
        new=AsyncMock(side_effect=RuntimeError("audit lifecycle boom")),
    ):
        with pytest.raises(RuntimeError, match="audit lifecycle boom"):
            await ConsumerService.activate_consumer(
                db_audit_fail,
                inactive.id,
                actor_id=admin_id,
            )
    db_audit_fail.rollback.assert_awaited_once()
    db_audit_fail.commit.assert_not_awaited()

    # Commit failure rolls back and propagates
    active = _make_consumer(is_active=True)
    db_commit_fail = _make_mock_db([_scalar_result(active)])
    db_commit_fail.commit.side_effect = RuntimeError("commit lifecycle boom")
    with pytest.raises(RuntimeError, match="commit lifecycle boom"):
        await ConsumerService.deactivate_consumer(
            db_commit_fail,
            active.id,
            actor_id=admin_id,
        )
    db_commit_fail.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# Phone reveal tests
# ---------------------------------------------------------------------------


async def test_reveal_consumer_phone_success_privacy_and_sanitization() -> None:
    """reveal_consumer_phone returns unmasked phone, audits safely, and sanitizes request_id."""
    admin_id = uuid.uuid4()
    consumer = _make_consumer(phone_number="+919876543210")
    limiter = InMemoryRateLimiter(clock=lambda: 100.0)

    db_ok = _make_mock_db([_scalar_result(consumer)])
    resp = await ConsumerService.reveal_consumer_phone(
        db_ok,
        consumer.id,
        actor_id=admin_id,
        ip_address="198.51.100.20",
        request_id="req-rev-1",
        rate_limiter=limiter,
    )
    assert isinstance(resp, ConsumerPhoneRevealResponse)
    assert resp.consumer_id == consumer.id
    assert resp.phone_number == "+919876543210"
    audit_entry = db_ok.add.call_args.args[0]
    assert isinstance(audit_entry, AuditLog)
    assert audit_entry.action == "CONSUMER_PHONE_REVEALED"
    assert audit_entry.metadata_ == {"request_id": "req-rev-1"}
    assert "+919876543210" not in str(audit_entry.metadata_)
    db_ok.commit.assert_awaited_once()

    # Invalid request_id is sanitized out
    db_bad_req = _make_mock_db([_scalar_result(consumer)])
    await ConsumerService.reveal_consumer_phone(
        db_bad_req,
        consumer.id,
        actor_id=admin_id,
        request_id="bad\nreq",
        rate_limiter=limiter,
    )
    assert db_bad_req.add.call_args.args[0].metadata_ == {}


async def test_reveal_consumer_phone_rate_limit_and_error_paths() -> None:
    """reveal_consumer_phone enforces 30/60s per-Admin limit, 404, and rollback on errors."""
    admin_a = uuid.uuid4()
    admin_b = uuid.uuid4()
    consumer = _make_consumer(phone_number="+919876543210")
    now = 1_000.0
    limiter = InMemoryRateLimiter(clock=lambda: now)

    # 30 requests allowed for admin_a under CONSUMER_PHONE_REVEAL_POLICY
    for _ in range(30):
        db_loop = _make_mock_db([_scalar_result(consumer)])
        await ConsumerService.reveal_consumer_phone(
            db_loop,
            consumer.id,
            actor_id=admin_a,
            rate_limiter=limiter,
        )

    # 31st request for admin_a is blocked before DB query or audit
    db_blocked = _make_mock_db([_scalar_result(consumer)])
    with pytest.raises(RateLimitExceededError) as exc_rl:
        await ConsumerService.reveal_consumer_phone(
            db_blocked,
            consumer.id,
            actor_id=admin_a,
            rate_limiter=limiter,
        )
    assert exc_rl.value.status_code == 429
    assert exc_rl.value.error_code == "CONSUMER_PHONE_REVEAL_RATE_LIMITED"
    assert exc_rl.value.headers is not None
    assert int(exc_rl.value.headers["Retry-After"]) >= 1
    db_blocked.execute.assert_not_awaited()
    db_blocked.add.assert_not_called()

    # Different Admin UUID (admin_b) has an independent quota
    db_other_admin = _make_mock_db([_scalar_result(consumer)])
    resp_b = await ConsumerService.reveal_consumer_phone(
        db_other_admin,
        consumer.id,
        actor_id=admin_b,
        rate_limiter=limiter,
    )
    assert resp_b.phone_number == "+919876543210"

    # Invalid Admin UUID rejected by admin_key()
    with pytest.raises(ValueError):
        admin_key("consumer_phone_reveal", "not-a-valid-uuid")
    with pytest.raises(ValueError):
        await ConsumerService.reveal_consumer_phone(
            _make_mock_db(),
            consumer.id,
            actor_id="not-a-valid-uuid",  # type: ignore[arg-type]
            rate_limiter=limiter,
        )

    # Missing Consumer -> NotFoundError
    db_missing = _make_mock_db([_scalar_result(None)])
    with pytest.raises(NotFoundError) as exc_nf:
        await ConsumerService.reveal_consumer_phone(
            db_missing,
            uuid.uuid4(),
            actor_id=admin_b,
            rate_limiter=limiter,
        )
    assert exc_nf.value.status_code == 404
    assert exc_nf.value.error_code == "CONSUMER_NOT_FOUND"

    # Audit failure -> rollback and no commit
    db_audit_fail = _make_mock_db([_scalar_result(consumer)])
    with patch(
        "app.modules.consumers.service.AuditService.record_event",
        new=AsyncMock(side_effect=RuntimeError("audit reveal boom")),
    ):
        with pytest.raises(RuntimeError, match="audit reveal boom"):
            await ConsumerService.reveal_consumer_phone(
                db_audit_fail,
                consumer.id,
                actor_id=admin_b,
                rate_limiter=limiter,
            )
    db_audit_fail.rollback.assert_awaited_once()
    db_audit_fail.commit.assert_not_awaited()

    # Commit failure -> rollback
    db_commit_fail = _make_mock_db([_scalar_result(consumer)])
    db_commit_fail.commit.side_effect = RuntimeError("commit reveal boom")
    with pytest.raises(RuntimeError, match="commit reveal boom"):
        await ConsumerService.reveal_consumer_phone(
            db_commit_fail,
            consumer.id,
            actor_id=admin_b,
            rate_limiter=limiter,
        )
    db_commit_fail.rollback.assert_awaited_once()
