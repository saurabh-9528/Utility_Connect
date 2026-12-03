"""PostgreSQL 16 integration tests for analytics KPIs, CSV exports, and log viewers."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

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
from app.modules.consumers.seed import seed_synthetic_data
from app.modules.grievances.models import (
    Grievance,
    GrievanceCategory,
    GrievancePriority,
    GrievanceStatus,
)
from app.modules.readings.models import MeterReading, ReadingValidationStatus
from app.modules.whatsapp.models import (
    WhatsAppDirection,
    WhatsAppMessage,
    WhatsAppMessageStatus,
    WhatsAppMessageType,
)


async def _seed_users(session: AsyncSession) -> tuple[User, User]:
    admin = User(
        id=uuid.uuid4(),
        email="analytics.admin@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Analytics Admin",
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    staff = User(
        id=uuid.uuid4(),
        email="analytics.staff@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Analytics Staff",
        role=UserRole.STAFF.value,
        is_active=True,
    )
    session.add_all([admin, staff])
    await session.commit()
    await session.refresh(admin)
    await session.refresh(staff)
    return admin, staff


async def test_integration_analytics_kpis_csv_export_and_logs(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Admin queries KPIs, formula-safe CSV exports, masked WhatsApp logs, and audit logs."""
    await seed_synthetic_data(pg_session)
    admin, staff = await _seed_users(pg_session)

    consumer = (
        await pg_session.execute(select(Consumer).where(Consumer.consumer_number == "UC-100001"))
    ).scalar_one()

    pg_session.add_all(
        [
            MeterReading(
                id=uuid.uuid4(),
                consumer_id=consumer.id,
                image_path=f"{uuid.uuid4()}.jpg",
                ocr_extracted_value=Decimal("1650.00"),
                ocr_confidence=Decimal("0.90"),
                consumer_confirmed_value=Decimal("1650.00"),
                final_verified_value=Decimal("1650.00"),
                validation_status=ReadingValidationStatus.AUTO_APPROVED.value,
            ),
            Grievance(
                id=uuid.uuid4(),
                ticket_id="UC-GRV-20261203-TEST",
                consumer_id=consumer.id,
                category=GrievanceCategory.HIGH_BILL.value,
                description="=SUM(A1:A2) potential formula payload",
                status=GrievanceStatus.RESOLVED.value,
                priority=GrievancePriority.HIGH.value,
                resolved_at=datetime.now(UTC),
            ),
            WhatsAppMessage(
                id=uuid.uuid4(),
                wamid="wamid-analytics-1",
                phone_number="+919000010001",
                direction=WhatsAppDirection.INBOUND.value,
                message_type=WhatsAppMessageType.TEXT.value,
                content_summary="CHECK_BILL",
                status=WhatsAppMessageStatus.RECEIVED.value,
            ),
        ]
    )
    await pg_session.commit()

    admin_headers = {
        "Authorization": f"Bearer {create_access_token(admin.id, admin.role, settings=pg_test_env)}"
    }
    staff_headers = {
        "Authorization": f"Bearer {create_access_token(staff.id, staff.role, settings=pg_test_env)}"
    }

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        assert (await client.get("/api/v1/analytics/kpis")).status_code == 401
        assert (
            await client.get("/api/v1/analytics/kpis", headers=staff_headers)
        ).status_code == 403
        assert (await client.get("/api/v1/logs/whatsapp", headers=staff_headers)).status_code == 403
        assert (await client.get("/api/v1/logs/audit", headers=staff_headers)).status_code == 403

        r_kpi = await client.get("/api/v1/analytics/kpis", headers=admin_headers)
        assert r_kpi.status_code == 200
        kpis = r_kpi.json()
        assert kpis["total_consumers"] == 6
        assert kpis["auto_approved_readings"] == 1
        assert kpis["resolved_or_closed_grievances"] == 1
        assert kpis["total_whatsapp_messages"] == 1

        r_csv = await client.get(
            "/api/v1/analytics/exports/grievances.csv",
            headers=admin_headers,
        )
        assert r_csv.status_code == 200
        assert r_csv.headers["content-type"].startswith("text/csv")
        assert "attachment" in r_csv.headers["content-disposition"]
        assert r_csv.headers["cache-control"] == "private, no-store"
        assert "'=SUM(A1:A2) potential formula payload" in r_csv.text

        r_r_csv = await client.get(
            "/api/v1/analytics/exports/readings.csv",
            headers=admin_headers,
        )
        assert r_r_csv.status_code == 200
        assert "UC-100001" in r_r_csv.text

        r_wa = await client.get("/api/v1/logs/whatsapp", headers=admin_headers)
        assert r_wa.status_code == 200
        wa_items = r_wa.json()["items"]
        assert len(wa_items) == 1
        assert wa_items[0]["phone_number"] == "+91******0001"

        r_audit = await client.get(
            "/api/v1/logs/audit",
            params={"action": "ANALYTICS_CSV_EXPORTED"},
            headers=admin_headers,
        )
        assert r_audit.status_code == 200
        assert r_audit.json()["total"] == 2

    session_factory = get_session_factory()
    async with session_factory() as verify_db:
        cnt = (
            await verify_db.execute(
                select(func.count(AuditLog.id)).where(AuditLog.action == "ANALYTICS_CSV_EXPORTED")
            )
        ).scalar_one()
        assert cnt == 2
