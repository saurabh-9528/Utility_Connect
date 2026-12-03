"""Real PostgreSQL 16 integration tests for Consumer CRUD, lifecycle, and phone reveal."""

import asyncio
import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_session_factory
from app.core.exceptions import ConflictError
from app.core.security import create_access_token, hash_password, verify_password
from app.modules.audit.models import AuditLog
from app.modules.audit.service import AuditService
from app.modules.auth.models import User, UserRole
from app.modules.consumers.models import BillingRecord, BillingStatus, Consumer
from app.modules.consumers.service import ConsumerService


async def _seed_admin(
    session: AsyncSession,
    *,
    email: str = "consumer.int.admin@example.com",
) -> User:
    admin = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Integration Admin",
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    session.add(admin)
    await session.commit()
    await session.refresh(admin)
    return admin


def _admin_headers(admin: User, cfg: Settings, *, request_id: str | None = None) -> dict[str, str]:
    token = create_access_token(subject=admin.id, role=admin.role, settings=cfg)
    headers = {"Authorization": f"Bearer {token}"}
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return headers


def _consumer_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "consumer_number": "uc-500001",
        "full_name": "Aarav Sharma",
        "phone_number": "+91 98765-43210",
        "address": "12 MG Road, Bengaluru",
        "meter_serial": "MTR-5001",
        "tariff_category": "DOMESTIC",
        "expected_digit_count": 6,
    }
    data.update(overrides)
    return data


def _spy_audit_and_flush(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[str], list[str]]:
    """Record real audit completions and real AsyncSession.flush calls."""
    audit_actions: list[str] = []
    flush_calls: list[str] = []
    original_record_event = AuditService.record_event
    original_flush = AsyncSession.flush

    async def _spy_record_event(db: AsyncSession, **kwargs: object) -> AuditLog:
        entry = await original_record_event(db, **kwargs)
        audit_actions.append(str(kwargs["action"]))
        return entry

    async def _counting_flush(self: AsyncSession, *args: object, **kwargs: object) -> None:
        flush_calls.append("flush")
        await original_flush(self, *args, **kwargs)

    monkeypatch.setattr(AuditService, "record_event", _spy_record_event)
    monkeypatch.setattr(AsyncSession, "flush", _counting_flush)
    return audit_actions, flush_calls


async def test_integration_create_consumer_pin_hashing_and_audit(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """POST /api/v1/consumers persists Consumer, Argon2id PIN hash, and CONSUMER_CREATED."""
    admin = await _seed_admin(pg_session)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app, client=("198.51.100.30", 5000)),
        base_url="http://test",
    ) as client:
        resp = await client.post(
            "/api/v1/consumers",
            json=_consumer_payload(demo_pin="482910", is_sample_data=True),
            headers=_admin_headers(admin, pg_test_env, request_id="req-pg-create-1"),
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["consumer_number"] == "UC-500001"
    assert body["phone_number"] == "+91******3210"
    assert body["has_demo_pin"] is True
    assert body["is_sample_data"] is True
    assert "demo_pin" not in body
    assert "demo_pin_hash" not in body
    assert "482910" not in resp.text

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        stored = (
            await verify_db.execute(select(Consumer).where(Consumer.id == uuid.UUID(body["id"])))
        ).scalar_one()
        assert stored.demo_pin_hash is not None
        assert stored.demo_pin_hash.startswith("$argon2id$")
        assert verify_password("482910", stored.demo_pin_hash) is True

        audit_row = (
            await verify_db.execute(
                select(AuditLog).where(
                    AuditLog.action == "CONSUMER_CREATED",
                    AuditLog.entity_id == str(stored.id),
                )
            )
        ).scalar_one()
        assert audit_row.actor_id == admin.id
        assert audit_row.metadata_ == {"request_id": "req-pg-create-1"}


async def test_integration_duplicate_constraints_and_concurrent_create_race(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Duplicate consumer_number/phone_number and concurrent creates return 409 safely."""
    admin = await _seed_admin(pg_session)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app),
        base_url="http://test",
    ) as client:
        r1 = await client.post(
            "/api/v1/consumers",
            json=_consumer_payload(consumer_number="UC-600001", phone_number="+919876500001"),
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r1.status_code == 201

        r_dup_num = await client.post(
            "/api/v1/consumers",
            json=_consumer_payload(consumer_number="UC-600001", phone_number="+919876500002"),
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_dup_num.status_code == 409
        assert r_dup_num.json()["error_code"] == "CONSUMER_DUPLICATE_IDENTIFIER"

        r_dup_phone = await client.post(
            "/api/v1/consumers",
            json=_consumer_payload(consumer_number="UC-600002", phone_number="+919876500001"),
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_dup_phone.status_code == 409
        assert r_dup_phone.json()["error_code"] == "CONSUMER_DUPLICATE_IDENTIFIER"

    # Concurrent race on separate sessions with the same consumer_number
    from app.modules.consumers.schemas import ConsumerCreate

    race_payload = ConsumerCreate(
        **_consumer_payload(
            consumer_number="UC-600099",
            phone_number="+919876500099",
        )
    )
    session_factory = get_session_factory()

    async def _create_worker() -> object:
        async with session_factory() as s:
            return await ConsumerService.create_consumer(s, race_payload, actor_id=admin.id)

    results = await asyncio.gather(_create_worker(), _create_worker(), return_exceptions=True)
    successes = [r for r in results if not isinstance(r, Exception)]
    conflicts = [r for r in results if isinstance(r, ConflictError)]
    assert len(successes) == 1
    assert len(conflicts) == 1
    assert conflicts[0].error_code == "CONSUMER_DUPLICATE_IDENTIFIER"

    async with session_factory() as verify_db:
        raced = (
            (
                await verify_db.execute(
                    select(Consumer).where(Consumer.consumer_number == "UC-600099")
                )
            )
            .scalars()
            .all()
        )
        assert len(raced) == 1
        raced_audits = (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(
                    AuditLog.action == "CONSUMER_CREATED",
                    AuditLog.entity_id == str(raced[0].id),
                )
            )
        ).scalar_one()
        assert raced_audits == 1
        total_created_audits = (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.action == "CONSUMER_CREATED")
            )
        ).scalar_one()
        assert total_created_audits == 2


async def test_integration_update_noop_and_nullable_field(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """PATCH updates fields, clears expected_digit_count=None, and skips audit on no-op."""
    admin = await _seed_admin(pg_session)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app),
        base_url="http://test",
    ) as client:
        r_create = await client.post(
            "/api/v1/consumers",
            json=_consumer_payload(consumer_number="UC-700001", phone_number="+919876511111"),
            headers=_admin_headers(admin, pg_test_env),
        )
        cid = r_create.json()["id"]

        r_upd = await client.patch(
            f"/api/v1/consumers/{cid}",
            json={"full_name": "Meera Nair", "expected_digit_count": None},
            headers=_admin_headers(admin, pg_test_env, request_id="req-pg-upd-1"),
        )
        assert r_upd.status_code == 200
        assert r_upd.json()["full_name"] == "Meera Nair"
        assert r_upd.json()["expected_digit_count"] is None

        # Identical no-op update
        r_noop = await client.patch(
            f"/api/v1/consumers/{cid}",
            json={"full_name": "Meera Nair"},
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_noop.status_code == 200

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        persisted = (
            await verify_db.execute(select(Consumer).where(Consumer.id == uuid.UUID(cid)))
        ).scalar_one()
        assert persisted.full_name == "Meera Nair"
        assert persisted.expected_digit_count is None

        audits = (
            (
                await verify_db.execute(
                    select(AuditLog).where(
                        AuditLog.action == "CONSUMER_UPDATED",
                        AuditLog.entity_id == cid,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audits) == 1
        assert audits[0].metadata_ == {
            "updated_fields": ["expected_digit_count", "full_name"],
            "request_id": "req-pg-upd-1",
        }


async def test_integration_list_ilike_escaping_pagination_and_active_filter(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """GET /api/v1/consumers escapes %, _, \\ in PostgreSQL ILIKE and paginates accurately."""
    admin = await _seed_admin(pg_session)

    c_special = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-800001",
        full_name="100%_\\Special",
        phone_number="+919876522221",
        address="Addr 1",
        meter_serial="MTR-8001",
        tariff_category="DOMESTIC",
        is_active=True,
    )
    c_other = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-800002",
        full_name="1000xNormal",
        phone_number="+919876522222",
        address="Addr 2",
        meter_serial="MTR-8002",
        tariff_category="DOMESTIC",
        is_active=True,
    )
    c_inactive = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-800003",
        full_name="Inactive User",
        phone_number="+919876522223",
        address="Addr 3",
        meter_serial="MTR-8003",
        tariff_category="DOMESTIC",
        is_active=False,
    )
    pg_session.add_all([c_special, c_other, c_inactive])
    await pg_session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=pg_app),
        base_url="http://test",
    ) as client:
        r_search = await client.get(
            "/api/v1/consumers",
            params={"search": "100%_\\"},
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_search.status_code == 200
        assert r_search.json()["total"] == 1
        assert r_search.json()["items"][0]["consumer_number"] == "UC-800001"

        r_inactive = await client.get(
            "/api/v1/consumers",
            params={"is_active": "false"},
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_inactive.status_code == 200
        assert r_inactive.json()["total"] == 1
        assert r_inactive.json()["items"][0]["consumer_number"] == "UC-800003"

        r_page2 = await client.get(
            "/api/v1/consumers",
            params={"page": 2, "page_size": 1, "is_active": "true"},
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_page2.status_code == 200
        assert r_page2.json()["total"] == 2
        assert len(r_page2.json()["items"]) == 1


async def test_integration_lifecycle_idempotency_and_concurrent_row_locking(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Lifecycle transitions, idempotency, and concurrent FOR UPDATE serialization."""
    admin = await _seed_admin(pg_session)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app),
        base_url="http://test",
    ) as client:
        r_create = await client.post(
            "/api/v1/consumers",
            json=_consumer_payload(consumer_number="UC-900001", phone_number="+919876533331"),
            headers=_admin_headers(admin, pg_test_env),
        )
        cid = uuid.UUID(r_create.json()["id"])

    # Concurrent deactivate on two independent AsyncSessions
    session_factory = get_session_factory()

    async def _deactivate_worker() -> object:
        async with session_factory() as s:
            return await ConsumerService.deactivate_consumer(s, cid, actor_id=admin.id)

    res1, res2 = await asyncio.gather(_deactivate_worker(), _deactivate_worker())
    assert res1.is_active is False
    assert res2.is_active is False

    async with session_factory() as verify_db:
        deactivated = (
            await verify_db.execute(select(Consumer).where(Consumer.id == cid))
        ).scalar_one()
        assert deactivated.is_active is False
        deact_count = (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(
                    AuditLog.action == "CONSUMER_DEACTIVATED",
                    AuditLog.entity_id == str(cid),
                )
            )
        ).scalar_one()
        assert deact_count == 1

    # Activate and verify idempotency via HTTP
    async with AsyncClient(
        transport=ASGITransport(app=pg_app),
        base_url="http://test",
    ) as client:
        r_act1 = await client.post(
            f"/api/v1/consumers/{cid}/activate",
            headers=_admin_headers(admin, pg_test_env),
        )
        r_act2 = await client.post(
            f"/api/v1/consumers/{cid}/activate",
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_act1.status_code == 200
        assert r_act1.json()["is_active"] is True
        assert r_act2.status_code == 200
        assert r_act2.json()["is_active"] is True

    async with session_factory() as verify_db:
        activated = (
            await verify_db.execute(select(Consumer).where(Consumer.id == cid))
        ).scalar_one()
        assert activated.is_active is True
        act_count = (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(
                    AuditLog.action == "CONSUMER_ACTIVATED",
                    AuditLog.entity_id == str(cid),
                )
            )
        ).scalar_one()
        assert act_count == 1


async def test_integration_phone_reveal_rate_limit_and_audit_privacy(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """30 phone reveals succeed, 31st returns 429 Retry-After, and audit excludes phone."""
    admin = await _seed_admin(pg_session)

    async with AsyncClient(
        transport=ASGITransport(app=pg_app),
        base_url="http://test",
    ) as client:
        r_create = await client.post(
            "/api/v1/consumers",
            json=_consumer_payload(consumer_number="UC-910001", phone_number="+919876544441"),
            headers=_admin_headers(admin, pg_test_env),
        )
        cid = r_create.json()["id"]

        for _ in range(30):
            r_rev = await client.post(
                f"/api/v1/consumers/{cid}/phone-reveal",
                headers=_admin_headers(admin, pg_test_env),
            )
            assert r_rev.status_code == 200
            assert r_rev.json() == {"consumer_id": cid, "phone_number": "+919876544441"}

        r_blocked = await client.post(
            f"/api/v1/consumers/{cid}/phone-reveal",
            headers=_admin_headers(admin, pg_test_env),
        )
        assert r_blocked.status_code == 429
        assert r_blocked.json()["error_code"] == "CONSUMER_PHONE_REVEAL_RATE_LIMITED"
        assert int(r_blocked.headers["Retry-After"]) >= 1

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        audits = (
            (
                await verify_db.execute(
                    select(AuditLog).where(
                        AuditLog.action == "CONSUMER_PHONE_REVEALED",
                        AuditLog.entity_id == cid,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audits) == 30
        for row in audits:
            assert "+919876544441" not in str(row.metadata_)


async def test_integration_audit_commit_failure_rolls_back_atomically(
    pg_session: AsyncSession,
    pg_test_env: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failure after AuditService flush and before commit rolls back Consumer + AuditLog."""
    from app.modules.consumers.schemas import ConsumerCreate, ConsumerUpdate

    admin = await _seed_admin(pg_session)
    session_factory = get_session_factory()

    async def _failing_commit(_self: AsyncSession) -> None:
        raise RuntimeError("injected post-audit commit failure")

    # 1. Create rollback atomicity
    with monkeypatch.context() as m:
        audit_actions, flush_calls = _spy_audit_and_flush(m)
        m.setattr(AsyncSession, "commit", _failing_commit)
        async with session_factory() as s_create:
            with pytest.raises(RuntimeError, match="injected post-audit commit failure"):
                await ConsumerService.create_consumer(
                    s_create,
                    ConsumerCreate(
                        **_consumer_payload(
                            consumer_number="UC-920001",
                            phone_number="+919876555551",
                        )
                    ),
                    actor_id=admin.id,
                )
        assert audit_actions == ["CONSUMER_CREATED"]
        assert len(flush_calls) >= 2

    async with session_factory() as verify_db:
        assert (
            await verify_db.execute(select(Consumer).where(Consumer.consumer_number == "UC-920001"))
        ).scalar_one_or_none() is None
        assert (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.action == "CONSUMER_CREATED")
            )
        ).scalar_one() == 0

    # 2. Existing-record update rollback atomicity
    async with session_factory() as s_seed:
        created = await ConsumerService.create_consumer(
            s_seed,
            ConsumerCreate(
                **_consumer_payload(
                    consumer_number="UC-920002",
                    phone_number="+919876555552",
                )
            ),
            actor_id=admin.id,
        )

    with monkeypatch.context() as m:
        audit_actions, flush_calls = _spy_audit_and_flush(m)
        m.setattr(AsyncSession, "commit", _failing_commit)
        async with session_factory() as s_upd:
            with pytest.raises(RuntimeError, match="injected post-audit commit failure"):
                await ConsumerService.update_consumer(
                    s_upd,
                    created.id,
                    ConsumerUpdate(full_name="Should Not Persist"),
                    actor_id=admin.id,
                )
        assert audit_actions == ["CONSUMER_UPDATED"]
        assert len(flush_calls) >= 2

    async with session_factory() as verify_db:
        persisted = (
            await verify_db.execute(select(Consumer).where(Consumer.id == created.id))
        ).scalar_one()
        assert persisted.full_name == "Aarav Sharma"
        assert (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.action == "CONSUMER_UPDATED")
            )
        ).scalar_one() == 0


async def test_integration_billing_record_fk_on_delete_restrict(
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Deleting a Consumer referenced by BillingRecord fails with FK RESTRICT (23503)."""
    consumer = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-930001",
        full_name="Billing Linked",
        phone_number="+919876566661",
        address="10 Main St",
        meter_serial="MTR-9301",
        tariff_category="DOMESTIC",
    )
    pg_session.add(consumer)
    await pg_session.flush()

    bill = BillingRecord(
        id=uuid.uuid4(),
        consumer_id=consumer.id,
        bill_number="BILL-930001",
        billing_period="2026-11",
        previous_reading=Decimal("100.00"),
        current_reading=Decimal("150.00"),
        units_consumed=Decimal("50.00"),
        amount_due=Decimal("350.00"),
        due_date=date(2026, 12, 15),
        status=BillingStatus.UNPAID.value,
    )
    pg_session.add(bill)
    await pg_session.commit()
    consumer_id = consumer.id
    bill_id = bill.id

    await pg_session.delete(consumer)
    with pytest.raises(IntegrityError) as exc_fk:
        await pg_session.commit()
    orig = exc_fk.value.orig
    assert getattr(orig, "sqlstate", None) == "23503"
    constraint = getattr(orig, "constraint_name", None) or str(orig)
    assert "fk_billing_records_consumer_id_consumers" in constraint
    await pg_session.rollback()

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        assert (
            await verify_db.execute(select(Consumer).where(Consumer.id == consumer_id))
        ).scalar_one_or_none() is not None
        assert (
            await verify_db.execute(select(BillingRecord).where(BillingRecord.id == bill_id))
        ).scalar_one_or_none() is not None
