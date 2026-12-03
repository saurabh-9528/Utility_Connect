"""PostgreSQL 16 integration tests for MeterReading validation, review, and RBAC."""

import uuid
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
from app.modules.readings.models import MeterReading, ReadingValidationStatus, SystemSetting
from app.modules.readings.schemas import MeterReadingSubmit
from app.modules.readings.service import ReadingService


async def _seed_staff_and_consumer(session: AsyncSession) -> tuple[User, Consumer]:
    staff = User(
        id=uuid.uuid4(),
        email="readings.staff@example.com",
        password_hash=hash_password("IntegrationStrongPassword!234"),
        full_name="Readings Staff",
        role=UserRole.STAFF.value,
        is_active=True,
    )
    consumer = Consumer(
        id=uuid.uuid4(),
        consumer_number="UC-770001",
        full_name="Reading Test Consumer",
        phone_number="+919876577001",
        address="100 Meter Lane",
        meter_serial="MTR-7701",
        tariff_category="DOMESTIC",
        expected_digit_count=6,
        is_active=True,
        is_sample_data=True,
    )
    session.add_all([staff, consumer])
    await session.commit()
    await session.refresh(staff)
    await session.refresh(consumer)
    return staff, consumer


async def test_integration_reading_validation_and_staff_review_lifecycle(
    pg_app: FastAPI,
    pg_session: AsyncSession,
    pg_test_env: Settings,
) -> None:
    """Validate cold-start/auto-approve/anomaly routing, Staff review actions, and audit logs."""
    staff, consumer = await _seed_staff_and_consumer(pg_session)

    # Seed two prior verified readings (100100, 100200) and a custom system_setting threshold
    pg_session.add_all(
        [
            MeterReading(
                id=uuid.uuid4(),
                consumer_id=consumer.id,
                image_path=f"{uuid.uuid4()}.jpg",
                ocr_extracted_value=Decimal("100100.00"),
                ocr_confidence=Decimal("0.95"),
                consumer_confirmed_value=Decimal("100100.00"),
                final_verified_value=Decimal("100100.00"),
                validation_status=ReadingValidationStatus.APPROVED.value,
                reviewed_by=staff.id,
            ),
            MeterReading(
                id=uuid.uuid4(),
                consumer_id=consumer.id,
                image_path=f"{uuid.uuid4()}.jpg",
                ocr_extracted_value=Decimal("100200.00"),
                ocr_confidence=Decimal("0.96"),
                consumer_confirmed_value=Decimal("100200.00"),
                final_verified_value=Decimal("100200.00"),
                validation_status=ReadingValidationStatus.AUTO_APPROVED.value,
            ),
            SystemSetting(
                key="ocr_confidence_threshold",
                value={"value": "0.85"},
                description="Minimum OCR confidence for auto-approval",
                updated_by=staff.id,
            ),
        ]
    )
    await pg_session.commit()

    session_factory = get_session_factory()
    async with session_factory() as s_sub:
        # 1. Clean monotonic reading -> AUTO_APPROVED
        auto_res = await ReadingService.submit_reading(
            s_sub,
            consumer.id,
            MeterReadingSubmit(
                image_path=f"{uuid.uuid4()}.jpg",
                consumer_confirmed_value=Decimal("100300.00"),
                ocr_extracted_value=Decimal("100300.00"),
                ocr_confidence=Decimal("0.92"),
            ),
        )
        assert auto_res.validation_status == ReadingValidationStatus.AUTO_APPROVED
        assert auto_res.final_verified_value == Decimal("100300.00")

        # 2. Decreasing reading -> PENDING_REVIEW
        dec_res = await ReadingService.submit_reading(
            s_sub,
            consumer.id,
            MeterReadingSubmit(
                image_path=f"{uuid.uuid4()}.jpg",
                consumer_confirmed_value=Decimal("100250.00"),
                ocr_extracted_value=Decimal("100250.00"),
                ocr_confidence=Decimal("0.95"),
            ),
        )
        assert dec_res.validation_status == ReadingValidationStatus.PENDING_REVIEW

        # 3. Low confidence reading -> PENDING_REVIEW
        low_res = await ReadingService.submit_reading(
            s_sub,
            consumer.id,
            MeterReadingSubmit(
                image_path=f"{uuid.uuid4()}.jpg",
                consumer_confirmed_value=Decimal("100390.00"),
                ocr_extracted_value=Decimal("100390.00"),
                ocr_confidence=Decimal("0.60"),
            ),
        )
        assert low_res.validation_status == ReadingValidationStatus.PENDING_REVIEW

        # 4. Another pending reading for rejection
        rej_res = await ReadingService.submit_reading(
            s_sub,
            consumer.id,
            MeterReadingSubmit(
                image_path=f"{uuid.uuid4()}.jpg",
                consumer_confirmed_value=Decimal("100395.00"),
                ocr_extracted_value=Decimal("100395.00"),
                ocr_confidence=Decimal("0.55"),
            ),
        )
        assert rej_res.validation_status == ReadingValidationStatus.PENDING_REVIEW

    staff_token = create_access_token(subject=staff.id, role=staff.role, settings=pg_test_env)
    headers = {"Authorization": f"Bearer {staff_token}"}

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        unauth = await client.get("/api/v1/readings")
        assert unauth.status_code == 401

        listed = await client.get(
            "/api/v1/readings",
            params={"status": "PENDING_REVIEW"},
            headers=headers,
        )
        assert listed.status_code == 200
        assert listed.json()["total"] == 3

        # Approve low_res as-is
        r_app = await client.post(f"/api/v1/readings/{low_res.id}/approve", headers=headers)
        assert r_app.status_code == 200
        assert r_app.json()["validation_status"] == "APPROVED"
        assert Decimal(r_app.json()["final_verified_value"]) == Decimal("100390.00")

        # Correct and approve dec_res
        r_cor = await client.post(
            f"/api/v1/readings/{dec_res.id}/correct",
            json={"final_verified_value": "100350.00", "note": "Corrected digit"},
            headers=headers,
        )
        assert r_cor.status_code == 200
        assert r_cor.json()["validation_status"] == "APPROVED"
        assert Decimal(r_cor.json()["final_verified_value"]) == Decimal("100350.00")

        # Reject rej_res
        r_rej = await client.post(
            f"/api/v1/readings/{rej_res.id}/reject",
            json={"reason": "Blurry meter display"},
            headers=headers,
        )
        assert r_rej.status_code == 200
        assert r_rej.json()["validation_status"] == "REJECTED"

        # Re-reviewing an already finalized reading returns 409 Conflict
        r_conflict = await client.post(f"/api/v1/readings/{auto_res.id}/approve", headers=headers)
        assert r_conflict.status_code == 409
        assert r_conflict.json()["error_code"] == "READING_NOT_PENDING"

    async with session_factory() as verify_db:
        for action in (
            "READING_SUBMITTED",
            "READING_APPROVED",
            "READING_CORRECTED",
            "READING_REJECTED",
        ):
            cnt = (
                await verify_db.execute(
                    select(func.count(AuditLog.id)).where(AuditLog.action == action)
                )
            ).scalar_one()
            assert cnt >= 1
