"""PostgreSQL 16 integration tests for Grievances lifecycle, RBAC, and BR-03 immutability."""

import re
import uuid

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.modules.audit.models import AuditLog
from app.modules.auth.models import User, UserRole
from app.modules.consumers.models import Consumer

_TICKET_RE = re.compile(r"^UC-GRV-\d{8}-[0-9A-HJ-NP-Z]{4}$")


async def _seed_users_and_consumer(session: AsyncSession) -> tuple[User, User, User, Consumer]:
    admin = User(
        id=uuid.uuid4(),
        email="grv.admin@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Grievance Admin",
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    staff1 = User(
        id=uuid.uuid4(),
        email="grv.staff1@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Staff One",
        role=UserRole.STAFF.value,
        is_active=True,
    )
    staff2 = User(
        id=uuid.uuid4(),
        email="grv.staff2@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Staff Two",
        role=UserRole.STAFF.value,
        is_active=True,
    )
    consumer = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-880001",
        full_name="Grievance Consumer",
        phone_number="+919876588001",
        address="50 Complaint Road",
        meter_serial="MTR-8801",
        tariff_category="DOMESTIC",
        is_active=True,
        is_sample_data=True,
    )
    session.add_all([admin, staff1, staff2, consumer])
    await session.commit()
    for obj in (admin, staff1, staff2, consumer):
        await session.refresh(obj)
    return admin, staff1, staff2, consumer


async def test_integration_grievance_lifecycle_rbac_and_terminal_immutability(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Create, assign, scope Staff access, transition to CLOSED, and block BR-03 reopen."""
    admin, staff1, staff2, consumer = await _seed_users_and_consumer(pg_session)

    admin_headers = {
        "Authorization": f"Bearer {create_access_token(admin.id, admin.role, settings=pg_test_env)}"
    }
    staff1_tok = create_access_token(staff1.id, staff1.role, settings=pg_test_env)
    staff1_headers = {"Authorization": f"Bearer {staff1_tok}"}
    staff2_tok = create_access_token(staff2.id, staff2.role, settings=pg_test_env)
    staff2_headers = {"Authorization": f"Bearer {staff2_tok}"}

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        unauth = await client.get("/api/v1/grievances")
        assert unauth.status_code == 401

        # Create grievance (auto_assign=False so we can test explicit assignment)
        r_create = await client.post(
            "/api/v1/grievances",
            json={
                "consumer_id": str(consumer.id),
                "category": "HIGH_BILL",
                "description": "Unexpected spike in November billing statement.",
                "priority": "HIGH",
                "auto_assign": False,
            },
            headers=admin_headers,
        )
        assert r_create.status_code == 201
        created = r_create.json()
        gid = created["id"]
        assert _TICKET_RE.fullmatch(created["ticket_id"])
        assert created["status"] == "OPEN"
        assert len(created["events"]) == 1

        # STAFF cannot assign tickets
        r_staff_assign = await client.post(
            f"/api/v1/grievances/{gid}/assign",
            json={"assigned_to": str(staff1.id)},
            headers=staff1_headers,
        )
        assert r_staff_assign.status_code == 403

        # ADMIN assigns ticket to staff1
        r_assign = await client.post(
            f"/api/v1/grievances/{gid}/assign",
            json={"assigned_to": str(staff1.id), "note": "Assigning to Staff One."},
            headers=admin_headers,
        )
        assert r_assign.status_code == 200
        assert r_assign.json()["assigned_to"] == str(staff1.id)

        # staff2 cannot view or update staff1's ticket
        r_s2_get = await client.get(f"/api/v1/grievances/{gid}", headers=staff2_headers)
        assert r_s2_get.status_code == 403
        assert r_s2_get.json()["error_code"] == "GRIEVANCE_ACCESS_DENIED"

        r_s2_list = await client.get("/api/v1/grievances", headers=staff2_headers)
        assert r_s2_list.status_code == 200
        assert r_s2_list.json()["total"] == 0

        # staff1 adds internal comment and transitions OPEN -> IN_PROGRESS -> RESOLVED -> CLOSED
        r_comment = await client.post(
            f"/api/v1/grievances/{gid}/comments",
            json={"note": "Checked meter photo against bill.", "is_internal": True},
            headers=staff1_headers,
        )
        assert r_comment.status_code == 200

        for next_status, note in (
            ("IN_PROGRESS", "Investigating meter reading."),
            ("RESOLVED", "Confirmed reading and issued adjustment note."),
            ("CLOSED", "Consumer confirmed resolution."),
        ):
            r_upd = await client.patch(
                f"/api/v1/grievances/{gid}/status",
                json={"status": next_status, "note": note},
                headers=staff1_headers,
            )
            assert r_upd.status_code == 200
            assert r_upd.json()["status"] == next_status

        assert r_upd.json()["resolved_at"] is not None
        assert len(r_upd.json()["events"]) == 6

        # BR-03: CLOSED grievance cannot be reopened or reassigned
        r_reopen = await client.patch(
            f"/api/v1/grievances/{gid}/status",
            json={"status": "OPEN", "note": "Attempt reopen"},
            headers=admin_headers,
        )
        assert r_reopen.status_code == 409
        assert r_reopen.json()["error_code"] == "GRIEVANCE_TERMINAL_STATE"

        r_reassign = await client.post(
            f"/api/v1/grievances/{gid}/assign",
            json={"assigned_to": str(staff2.id)},
            headers=admin_headers,
        )
        assert r_reassign.status_code == 409
        assert r_reassign.json()["error_code"] == "GRIEVANCE_TERMINAL_STATE"

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        for action in (
            "GRIEVANCE_CREATED",
            "GRIEVANCE_ASSIGNED",
            "GRIEVANCE_COMMENT_ADDED",
            "GRIEVANCE_STATUS_CHANGED",
        ):
            cnt = (
                await verify_db.execute(
                    select(func.count(AuditLog.id)).where(AuditLog.action == action)
                )
            ).scalar_one()
            assert cnt >= 1
