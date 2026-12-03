# Project Memory & State (`MEMORY.md`)
## Utility Connect

**Last Updated:** 2026-12-03  

---

## 1. Project Identity
- **Project:** Utility Connect
- **Full Name:** Utility Connect — WhatsApp Meter-Reading & Billing Grievance Automation System
- **Nature:** Controlled-data demonstration and prototype platform

## 2. Project Objective
Automate utility consumer verification, meter reading photo submission, OCR extraction & validation, sample billing lookup, billing grievance registration & tracking, QR-based WhatsApp entry, notifications, operational analytics, and security audit logging via WhatsApp and a role-based React web dashboard.

## 3. Current Status
- **Current cycle / phase:** Cycle 0 `COMPLETED`; Phase 1 `COMPLETED`; Phase 2 `COMPLETED` (`P2-T1`–`P2-T10`); Phase 3 `IN PROGRESS` (`P3-T1`, `P3-T2`, `P3-T3.1`, and `P3-T3.2` completed; `P3-T3.2e` latest independent audit `PASS WITH LOW FINDINGS`; L1/L2 remediation applied, pending final independent verification)
- **Implementation status:** Phase 2 complete (`utility_connect` at `42fa4f402737`; initial **DEMO** Admin `admin@utilityconnect.demo` verified); Phase 3 `P3-T1`–`P3-T3.2` implemented (`Consumer` & `BillingRecord` models, separate migrations `2514de9e0f68` & `a3179ca42c00` on `utility_connect_test`, `NotFoundError`/`ConflictError` + `demo_pin` redaction, `CONSUMER_*` audit schemas, `CONSUMER_PHONE_REVEAL_POLICY` 30/min per Admin, and Consumer CRUD/lifecycle/phone-reveal APIs with unit and PostgreSQL integration tests). `P3-T3.2e` is not closed: the latest independent audit returned `PASS WITH LOW FINDINGS`, and the L1 (URL canonicalization) / L2 (documentation metadata) remediation is applied but pending final independent verification. Both test URL validators now reject raw C0/DEL control characters and literal `?`/`#` delimiters, then validate the effective SQLAlchemy URL components with `make_url()`; unknown non-empty `ALEMBIC_TEST_MODE` values remain fail-closed. Deferred: L3 integration marker/skip ergonomics, I1 Git provenance, I2 additional host identity checks.
- **Authorization:** Phase 3 `P3-T1`–`P3-T3.2` authorized and completed; `P3-T3.2e` L1/L2 remediation authorized and applied, pending final independent verification. No `P3-T3.2f` or later Phase 3 work is authorized.
- **Implementation work remains limited to the authorized Phase 2 and Phase 3 tasks; no deployment is authorized.**
- **No deployment is authorized.**
- **No production WhatsApp communication is authorized.**
- **No real utility integration is authorized.**

## 4. Approved Technology Decisions
- **Architecture Pattern:** Modular Monolith (avoiding unnecessary microservices).
- **Backend:** Python 3.12+ + FastAPI + SQLAlchemy 2.0 (async) + Alembic + Pydantic v2.
- **Frontend:** React 18+ (TypeScript) + Vite + Tailwind CSS + Design Tokens.
- **Database:** PostgreSQL 16.
- **OCR:** OpenCV (`opencv-python-headless`) + Tesseract OCR (`pytesseract`) behind an `OCRProvider` interface.
- **WhatsApp:** Official Meta WhatsApp Cloud API behind a `WhatsAppTransport` interface (`MockWhatsAppTransport` default).
- **API Documentation:** OpenAPI 3.1 (FastAPI auto-generated).
- **Authentication:** JWT (Access + Refresh) + Argon2id password hashing + RBAC (`ADMIN`, `STAFF`).

## 5. Pending Technology Decisions
- **Background Job Runner Upgrade:** Prototype starts with FastAPI `BackgroundTasks`; decision to introduce Redis + ARQ/Celery is deferred until load testing in Phase 12.
- **Cloud OCR Fallback:** Whether to add an optional Cloud Vision/VLM fallback adapter post-prototype.
- **Deployment Target:** Specific hosting provider / cloud environment (deferred to Phase 13).

## 6. Approved Scope
- Cycle 0 documentation foundation (`PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `RULES.md`, `TASK.md`, `MEMORY.md`) is complete.
- Phase 1 foundation and Phase 2 backend/auth implementation are complete; Phase 3 `P3-T1`–`P3-T3.2` is implemented, and `P3-T3.2e` L1/L2 remediation awaits final independent verification.
- Planned prototype scope is strictly controlled synthetic/sample data, mock/sandboxed WhatsApp transport, local media storage, and 12 Admin + 5 Staff dashboard screens. No deployment, production WhatsApp communication, or real utility integration is authorized.

## 7. Important Restrictions
1. Zero application code, package installations, or service configurations in Cycle 0.
2. Zero real customer data or real utility billing system connections.
3. Zero real WhatsApp messages sent without explicit user approval.
4. Zero deployments or git pushes without explicit user approval.
5. All future agents must read all 6 foundational documents before starting work.

## 8. Completed Work
- **2026-12-01 (Cycle 0):** Inspected workspace (`c:\Users\karti\OneDrive\Documents\Utility Connect`) in read-only mode (empty directory, no conflicts) and authored `PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `RULES.md`, `TASK.md`, and `MEMORY.md`.
- **2026-12-01 (Cycle 0.1):** Completed strict read-only documentation audit; identified 11 issues (`ISS-01`–`ISS-11`: 0 Critical, 5 High, 4 Medium, 2 Low) and issued `PASS WITH ISSUES`.
- **2026-12-01 (Cycle 0.2):** Remediated all 11 audit issues (`ISS-01`–`ISS-11`) across all six foundational documents.
- **2026-12-01 (Cycle 0.3):** Completed final read-only documentation verification (`PASS`). User formally approved Cycle 0 and authorized Phase 1 (with approved deviation: native PostgreSQL instead of Docker Compose).
- **2026-12-01 (Phase 1 — Partial):** Completed `P1-T1` (`.gitignore`, `.env.example`), `P1-T3`/`P1-T4` (Python 3.12 `.venv`, FastAPI modular monolith skeleton, `/api/v1/health`, `ruff` & `pytest` pass), `P1-T5`/`P1-T6` (Vite + React + TS strict + Tailwind + `DESIGN.md` tokens, `npm run lint` & `npm run build` pass), and `P1-T7` (local `git init` without commits).
- **2026-12-01 (Documentation Organization):** Moved all six foundational documents (`PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `RULES.md`, `TASK.md`, `MEMORY.md`) from the project root into `doc/` and updated the pre-work reading path in `doc/RULES.md`.
- **2026-12-01 (Phase 1 — Completed):** Resolved `P1-T2` with native PostgreSQL 16.16 on `127.0.0.1:5433` (`utility_connect`). Added `backend/app/core/config.py` (`pydantic-settings`) and `backend/app/core/database.py` (`sqlalchemy[asyncio]` + `asyncpg`), configured gitignored `.env`, verified live SQL query (`PostgreSQL 16.16`, `utility_connect`, `5433`), FastAPI `/api/v1/health` (`200 OK`), `ruff`, and `pytest`.
- **2026-12-01 (Phase 2 — Planning Finalized):** Recorded all five approved Phase 2 planning decisions: (1) Initial migration creates `users`, `refresh_tokens`, and `audit_logs` only; (2) `system_settings` deferred to Phase 6; (3) Dedicated test database `utility_connect_test` on `127.0.0.1:5433` (never run destructive tests on `utility_connect`, not yet created); (4) Approved `alembic`, `argon2-cffi`, and `PyJWT` for Phase 2 implementation (not yet installed); (5) Corrected `whatsapp_sessions` ↔ `consumers` relationship to use `consumer_id` FK (`ON DELETE SET NULL`), with `phone_number UNIQUE` enforcing `BR-01`. Phase 2 implementation was `NOT STARTED` at that time.
- **2026-12-01 (Phase 2 — `P2-T1` Completed):** Implemented SQLAlchemy 2.0 `Base` (`AsyncAttrs`, `DeclarativeBase`, PostgreSQL `NAMING_CONVENTION`), `TimestampMixin` (UTC `TIMESTAMPTZ`), pooled async engine (`pool_pre_ping=True`, `pool_size=5`, `max_overflow=10`, `pool_recycle=1800`), `async_sessionmaker`, `get_db()` rollback/close lifecycle, and `dispose_engine()` in `backend/app/core/database.py`; verified with `ruff` and 8 passing `pytest` tests (including live read-only PostgreSQL 16.16 probe).
- **2026-12-01 (Phase 2 — `P2-T2` Completed):** Installed and pinned `alembic==1.20.1` in `backend/pyproject.toml`, initialized async Alembic (`backend/alembic.ini`, `backend/alembic/env.py`), wired `Base.metadata`, `create_db_engine()`, and `get_settings().database_url` (no hardcoded URL, offline SQL & `compare_type`/`compare_server_default` enabled), added `backend/tests/test_alembic.py`, and verified `ruff` + 11 passing `pytest` tests with zero DB tables created (`public_tables: []`).
- **2026-12-01 (Phase 2 — `P2-T3` Completed):** Implemented `User` ORM model and `UserRole` (`ADMIN`, `STAFF`) in `backend/app/modules/auth/models.py` (`users` table reusing `Base` and `TimestampMixin`), registered `app.modules.auth.models` in `backend/alembic/env.py` for metadata discovery, added `backend/tests/test_user_model.py`, and verified `ruff` + 15 passing `pytest` tests with zero DB schema changes.
- **2026-12-01 (Phase 2 — `P2-T4` Completed):** Implemented `RefreshToken` ORM model (`refresh_tokens` table with `user_id` FK `ON DELETE CASCADE`, `token_hash` unique `String(64)`, `family_id`, `expires_at`, nullable `revoked_at`, `created_at`) in `backend/app/modules/auth/models.py`, added `backend/tests/test_refresh_token_model.py`, and verified `ruff` + 19 passing `pytest` tests with zero DB schema changes.
- **2026-12-01 (Phase 2 — `P2-T5` Completed):** Implemented immutable `AuditLog` ORM model (`audit_logs` table with `JSONB` `metadata`, nullable `actor_id`, `actor_role`, `action`, `entity_type`, `entity_id`, `ip_address`, `created_at`, omitting `updated_at`) in `backend/app/modules/audit/models.py`, registered `app.modules.audit.models` in `backend/alembic/env.py`, added `backend/tests/test_audit_log_model.py`, and verified `ruff` + 23 passing `pytest` tests with zero DB schema changes.
- **2026-12-01 (Phase 2 — `P2-T6` Completed):** Generated and reviewed initial Alembic revision `42fa4f402737` (`backend/alembic/versions/42fa4f402737_create_initial_auth_and_audit_tables.py`) covering `users`, `refresh_tokens`, and `audit_logs` only. Verified offline SQL (`alembic upgrade head --sql`), `alembic heads` (`42fa4f402737 (head)`), `ruff`, and 23 passing `pytest` tests. Migration was generated but **NOT applied** to any database. Retained `email.strip().lower()` normalization as an auth-service acceptance criterion.
- **2026-12-02 (Phase 2 — `P2-T7.1`–`P2-T7.4d` Completed):** Implemented core security (`Argon2id`, `HS256` JWT, SHA-256 refresh hashing), `AuditService`, auth schemas, `InMemoryRateLimiter`, `AuthService` (including `AUTH_REFRESH_RATE_LIMITED` auditing), FastAPI dependencies (`get_current_user`, `require_roles`, `verify_csrf_origin`), `/api/v1/auth/*` router, `create_app()` wiring in `main.py`, and Stage 2 PostgreSQL 16 integration tests (`PostgreSQL 16.16`, `127.0.0.1:5433`, `utility_connect_test`, revision `42fa4f402737`). Verified 6 PostgreSQL integration tests, 146 total `pytest` tests passing (1 pre-existing warning), and `ruff` clean; `utility_connect` and PostgreSQL 19 remained untouched.
- **2026-12-02 (Phase 2 — `P2-T8.2` Completed):** Implemented interactive idempotent Admin bootstrap CLI (`backend/app/modules/auth/seed.py`) with `getpass` TTY-only password entry, `strip().lower()` email normalization, Argon2id hashing, `IntegrityError` race handling, and `dispose_engine()` cleanup; added 9 mocked unit tests (`backend/tests/test_auth_seed.py`). Verified `ruff` clean and 149 non-DB `pytest` tests passing (integration tests excluded to avoid DB access).
- **2026-12-02 (Phase 2 — `P2-T9.2` & `P2-T10` Completed):** Applied Alembic migration `42fa4f402737` to `utility_connect` (`PostgreSQL 16.16`, `127.0.0.1:5433`) after pre-migration `pg_dump` backup. Provisioned and verified the initial **DEMO** Admin account (`email`: `admin@utilityconnect.demo`, `full_name`: `Utility Connect Admin`, `role`: `ADMIN`, `is_active`: `True`, Argon2id hash) with password entered interactively and never stored in documentation. **Reminder:** `admin@utilityconnect.demo` is a **DEMO** account and must be replaced with an appropriate real administrative email before production use.
- **2026-12-02 (Phase 3 — `P3-T1` Completed):** Implemented `Consumer`, `BillingRecord`, and `BillingStatus` ORM models (`backend/app/modules/consumers/models.py`) per approved schema decisions (`Consumer.is_active`, `TimestampMixin`, no `email`, `is_sample_data` default `false`, `Numeric(12, 2)`, `DATE` `due_date`, `UNIQUE(consumer_id, billing_period)`, `ON DELETE RESTRICT`), registered in `backend/alembic/env.py`, and added 8 metadata unit tests (`backend/tests/test_consumer_model.py`, `backend/tests/test_billing_record_model.py`). Verified `ruff` clean and 157 non-DB `pytest` tests passing. **No migrations were generated or applied.**
- **2026-12-02 (Phase 3 — `P3-T2` Completed):** Generated two separate Alembic migrations (`2514de9e0f68` `create_consumers_table` -> `a3179ca42c00` `create_billing_records_table`, revising `42fa4f402737`), verified offline SQL and full `upgrade head` -> `downgrade -1` -> `downgrade 42fa4f402737` -> `upgrade head` cycle on `utility_connect_test` (PostgreSQL 16.16, `127.0.0.1:5433`), verified `alembic check` (`No new upgrade operations detected.`), updated `backend/tests/test_alembic.py`, and verified `ruff` clean + 158 non-DB `pytest` tests passing. `utility_connect` and PostgreSQL 19 remained untouched.
- **2026-12-02 (Phase 3 — `P3-T3.1` Completed):** Implemented `NotFoundError` (`404`), `ConflictError` (`409`), and `demo_pin`/`demo_pin_hash`/`pin` redaction (`backend/app/core/exceptions.py`), 5 `CONSUMER_*` audit metadata schemas (`backend/app/modules/audit/schemas.py`), and `CONSUMER_PHONE_REVEAL_POLICY` (30/60s) + `admin_key()` (`backend/app/core/rate_limit.py`); added unit tests in `test_exceptions.py`, `test_audit_service.py`, and `test_rate_limit.py`. Verified `ruff` clean and 161 non-DB `pytest` tests passing. `P3-T3.2` was `NOT STARTED` at that time.
- **2026-12-03 (Phase 3 — `P3-T3.2e` Audit & L1/L2 Remediation):** Latest independent audit returned `PASS WITH LOW FINDINGS` (L1 URL canonicalization; L2 documentation metadata). Applied L1 remediation in both test database URL validators: raw C0/DEL control characters and literal `?`/`#` delimiters (including empty delimiters) are rejected, then the effective SQLAlchemy URL components (`drivername`, host, port, database) are validated with `make_url()` before engine creation; added database-free regression tests covering both validators, credential non-disclosure, and rejection before engine creation. Applied L2 remediation to `TASK.md`, `MEMORY.md`, and `ARCHITECTURE.md`. Verification: `ruff` clean, 171 focused `test_database_safety.py` tests and 368 non-DB `pytest` tests pass; PostgreSQL integration tests were intentionally not run without authorized DB access. `P3-T3.2e` remains open pending final independent verification; L3, I1, and I2 remain deferred.

## 9. Known Issues
- None blocking current Phase 3 work. (Host also has `postgresql-x64-19` on port `5432`; Utility Connect is isolated to PostgreSQL 16.16 on port `5433`.)
- **Deferred (non-blocking):** L3 integration marker/skip ergonomics; I1 Git provenance (repository has no commits); I2 additional host identity checks.

## 10. Pending Approvals
- No new implementation approval is pending. Independent verification of the `P3-T3.2e` L1/L2 remediation is required before closure.

## 11. Current Next Step
Submit the `P3-T3.2e` L1/L2 remediation for independent audit. Do not start `P3-T3.2f` or later Phase 3 work until that audit passes and the user authorizes it.

## 12. Change History
| Date | Cycle/Phase | Summary |
|------|-------------|---------|
| 2026-12-01 | Cycle 0 | Initialized project documentation foundation (`PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `RULES.md`, `TASK.md`, `MEMORY.md`). |
| 2026-12-01 | Cycle 0.1 | Executed strict read-only audit; logged `ISS-01` through `ISS-11`. |
| 2026-12-01 | Cycle 0.2 | Remediated `ISS-01` through `ISS-11` across all six documents. |
| 2026-12-01 | Cycle 0.3 | Final read-only verification `PASS`; Cycle 0 approved by user. |
| 2026-12-01 | Phase 1 | Completed `P1-T1`, `P1-T3`–`P1-T7`; `P1-T2` blocked on missing PostgreSQL 16 (host has PostgreSQL 19.0). |
| 2026-12-01 | Doc Org | Moved all six foundational documents from project root into `doc/` and updated `doc/RULES.md` pre-work paths. |
| 2026-12-01 | Phase 1 | Completed `P1-T2` (PostgreSQL 16.16 on port `5433` via `sqlalchemy[asyncio]` + `asyncpg`); Phase 1 `COMPLETED`. |
| 2026-12-01 | Phase 2 Plan | Finalized Phase 2 Planning & Technical Design with all 5 approved decisions (no code/migrations executed; implementation `NOT STARTED`). |
| 2026-12-01 | Phase 2 (`P2-T1`) | Implemented SQLAlchemy `Base`, `TimestampMixin`, pooled async engine, and `get_db()` lifecycle; `ruff` & 8 `pytest` tests pass. |
| 2026-12-01 | Phase 2 (`P2-T2`) | Initialized async Alembic (`alembic==1.20.1`) wired to `Base.metadata` & `get_settings()`; `ruff` & 11 `pytest` tests pass; DB untouched. |
| 2026-12-01 | Phase 2 (`P2-T3`) | Implemented `User` SQLAlchemy model (`users`) & registered in `alembic/env.py`; `ruff` & 15 `pytest` tests pass; DB untouched. |
| 2026-12-01 | Phase 2 (`P2-T4`) | Implemented `RefreshToken` SQLAlchemy model (`refresh_tokens`); `ruff` & 19 `pytest` tests pass; DB untouched. |
| 2026-12-01 | Phase 2 (`P2-T5`) | Implemented `AuditLog` SQLAlchemy model (`audit_logs`) & registered in `alembic/env.py`; `ruff` & 23 `pytest` tests pass; DB untouched. |
| 2026-12-01 | Phase 2 (`P2-T6`) | Generated initial Alembic revision `42fa4f402737` (`users`, `refresh_tokens`, `audit_logs`); NOT applied; `ruff` & 23 `pytest` pass. |
| 2026-12-02 | Phase 2 (`P2-T7.1`–`P2-T7.4d`) | Completed auth/audit services, dependencies/RBAC/CSRF, `/api/v1/auth/*` router, `main.py` wiring, and 6 PostgreSQL 16 (`127.0.0.1:5433`, `utility_connect_test`) integration tests; `ruff` & 146 `pytest` pass. |
| 2026-12-02 | Phase 2 (`P2-T8.2`) | Implemented interactive idempotent Admin bootstrap CLI (`seed.py`) + 9 mocked unit tests (`test_auth_seed.py`); `ruff` & 149 non-DB `pytest` pass. |
| 2026-12-02 | Phase 2 (`P2-T9`–`P2-T10`) | Applied `42fa4f402737` to `utility_connect` (PostgreSQL 16, port `5433`); provisioned & verified initial **DEMO** Admin account `admin@utilityconnect.demo` (`ADMIN`, active, Argon2id). |
| 2026-12-02 | Phase 3 (`P3-T1`) | Implemented `Consumer`, `BillingRecord`, `BillingStatus` ORM models + Alembic discovery + 8 unit tests; `ruff` & 157 non-DB `pytest` pass; no migrations generated/applied. |
| 2026-12-02 | Phase 3 (`P3-T2`) | Generated & verified separate migrations `2514de9e0f68` (`consumers`) -> `a3179ca42c00` (`billing_records`) on `utility_connect_test` (`127.0.0.1:5433`); `alembic check`, `ruff` & 158 non-DB `pytest` pass. |
| 2026-12-02 | Phase 3 (`P3-T3.1`) | Added `NotFoundError`/`ConflictError` + `demo_pin` redaction, 5 `CONSUMER_*` audit schemas, and `CONSUMER_PHONE_REVEAL_POLICY` (30/min per Admin); `ruff` & 161 non-DB `pytest` pass. |
| 2026-12-03 | Phase 3 (`P3-T3.2e`) | Independent audit: `PASS WITH LOW FINDINGS` (L1 URL canonicalization; L2 documentation metadata). Applied L1/L2 remediation: control-character/delimiter rejection plus `make_url()` effective-target validation, database-free regression tests, and documentation metadata corrections. `ruff` clean, 171 focused + 368 non-DB `pytest` pass; final independent verification pending. L3/I1/I2 deferred. |
