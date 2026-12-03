# Project Roadmap & Execution Tracking (`TASK.md`)
## Utility Connect

**Last Updated:** 2026-12-03  
**Current Authorized Phase:** Phase 14 — Final Verification and Project Completion (`COMPLETED`)  

> **Rule:** Do not start any phase marked `NOT STARTED` without explicit user authorization.

---

### Cycle 0: Documentation Foundation and Governance
- **Status:** `COMPLETED` (Approved by user; Cycle 0.1–0.3 verified)
- **Objective:** Establish complete product, architectural, UI/UX, governance, roadmap, and memory documentation before any code is written.
- **Scope:** Read-only workspace inspection and creation/remediation of `PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `RULES.md`, `TASK.md`, `MEMORY.md`.
- **Tasks:**
  1. Inspect workspace in read-only mode.
  2. Identify any conflicts with existing files.
  3. Author all six foundational documents.
  4. **Cycle 0.1:** Conduct independent strict read-only documentation audit (`ISS-01`–`ISS-11`).
  5. **Cycle 0.2:** Remediate all identified documentation issues (`ISS-01`–`ISS-11`) and verify cross-document consistency.
  6. **Cycle 0.3:** Final verification and user sign-off.
- **Dependencies:** None.
- **Deliverables:** `PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `RULES.md`, `TASK.md`, `MEMORY.md`.
- **Acceptance Criteria:** All 6 documents complete, mutually consistent, security-explicit, and free of application code.
- **Testing Requirements:** Cross-document consistency & quality audit.
- **Risks:** Ambiguous requirements or scope creep into future phases.

---

### Phase 1: Repository Foundation and Development Environment
- **Status:** `COMPLETED` (`P1-T1` through `P1-T7` completed; live PostgreSQL 16.16 connection on port `5433` verified)
- **Objective:** Initialize repository structure, `.gitignore`, `.env.example`, native PostgreSQL 16 setup (approved deviation from Docker Compose), backend/frontend skeletons, and linters.
- **Scope:** Folder scaffolding only; no business logic.
- **Tasks:** Initialize `backend/` (Python 3.12, FastAPI, pyproject.toml, ruff, pytest), `frontend/` (Vite + React + TypeScript + Tailwind), native PostgreSQL 16 connectivity, `.gitignore`, `.env.example`, local `git init`.
- **Dependencies:** Cycle 0 approved.
- **Deliverables:** Runnable empty healthcheck API, runnable blank Vite shell, local native PostgreSQL connectivity.
- **Acceptance Criteria:** `GET /api/v1/health` returns `200 OK`; frontend dev server builds cleanly; linters pass; PostgreSQL connectivity verified.
- **Testing Requirements:** Healthcheck endpoint test; frontend build check; PostgreSQL connection check.
- **Risks:** Local OS/PostgreSQL version mismatch (`postgresql-x64-19` / 19.0 installed locally; PostgreSQL 16 not installed).

---

### Phase 2: Backend Foundation, Database and Authentication
- **Planning Status:** `COMPLETED` (Technical design, schema plan, and all five planning decisions approved)
- **Implementation Status:** `COMPLETED` (`P2-T1`–`P2-T10` completed; initial migration `42fa4f402737` applied on `utility_connect` & `utility_connect_test`; `utility_connect_test` later advanced to `a3179ca42c00` during Phase 3; initial **DEMO** Admin account provisioned and verified)
- **Objective:** Implement core config, PostgreSQL 16 SQLAlchemy 2.0 async data layer, Alembic migrations (`users`, `refresh_tokens`, `audit_logs`), and JWT + RBAC authentication.
- **Scope:** SQLAlchemy declarative base & session lifecycle, Alembic async migration setup (strictly 3 tables: `users`, `refresh_tokens`, `audit_logs`; `system_settings` deferred to Phase 6), Auth (`ADMIN`, `STAFF`), password hashing (Argon2id), login/refresh/logout with token family rotation & reuse detection, structured JSON logging with PII masking, and append-only `audit_logs` service.
- **Tasks:**
  1. `P2-T1` (`COMPLETED`): Implement SQLAlchemy 2.0 `Base` (`AsyncAttrs`, `DeclarativeBase`, naming conventions, `TimestampMixin`) and `async_sessionmaker` + `get_db()` lifecycle in `backend/app/core/database.py`.
  2. `P2-T2` (`COMPLETED`): Initialize Alembic (async template) in `backend/`, wire `Base.metadata` and `get_settings().database_url`, enable `compare_type`/`compare_server_default` and offline SQL generation (no migrations generated or applied yet).
  3. `P2-T3` (`COMPLETED`): Implement `User` SQLAlchemy model (`users` table, `UserRole` enum, constraints, indexes, `TimestampMixin`) in `backend/app/modules/auth/models.py`, register in `alembic/env.py`, and add unit metadata tests (no DB migrations or tables created).
  4. `P2-T4` (`COMPLETED`): Implement `RefreshToken` SQLAlchemy model (`refresh_tokens` table, `user_id` FK `ON DELETE CASCADE`, SHA-256 `token_hash`, `family_id`, `expires_at`, `revoked_at`, `created_at`) in `backend/app/modules/auth/models.py` and add unit metadata tests (no DB migrations or tables created).
  5. `P2-T5` (`COMPLETED`): Implement `AuditLog` SQLAlchemy model (`audit_logs` append-only table with `JSONB` metadata, nullable `actor_id`, `ip_address`, `created_at`) in `backend/app/modules/audit/models.py`, register in `alembic/env.py`, and add unit metadata tests (no DB migrations or tables created).
  6. `P2-T6` (`COMPLETED` — generated, then applied in `P2-T9`/`P2-T10`): Generated and reviewed initial Alembic revision `42fa4f402737` (`backend/alembic/versions/42fa4f402737_create_initial_auth_and_audit_tables.py`) for `users`, `refresh_tokens`, and `audit_logs`; verified offline SQL, `alembic heads`, `ruff`, and 23 `pytest` tests. Migration application was completed in `P2-T9`/`P2-T10`.
  7. `P2-T7` / `P2-T8.2` (`COMPLETED`): Implemented core security (`Argon2id` + `HS256` JWT), `AuditService`, auth schemas, `InMemoryRateLimiter`, `AuthService` (with `AUTH_REFRESH_RATE_LIMITED` auditing), FastAPI auth dependencies (`get_current_user`, `require_roles`, `verify_csrf_origin`), `/api/v1/auth/*` router, `create_app()` wiring, real PostgreSQL 16 integration tests (`127.0.0.1:5433`, `utility_connect_test`, `PostgreSQL 16.16`, revision `42fa4f402737`), and interactive idempotent Admin bootstrap CLI (`backend/app/modules/auth/seed.py`, 9 unit tests).
  8. `P2-T9` & `P2-T10` (`COMPLETED`): Applied Alembic migration `42fa4f402737` to `utility_connect` (PostgreSQL 16.16, `127.0.0.1:5433`) and provisioned & verified the initial **DEMO** Admin account (`email`: `admin@utilityconnect.demo`, `full_name`: `Utility Connect Admin`, `role`: `ADMIN`, `is_active`: `True`, Argon2id hash; password entered interactively and never stored in documentation). Note: `admin@utilityconnect.demo` is a **DEMO** account and must be replaced with an appropriate real administrative email before production use.
- **Dependencies:** Phase 1 (`COMPLETED`); Phase 2 implementation and migration application authorized and completed; isolated test database `utility_connect_test` created on `127.0.0.1:5433`.
- **Approved Dependencies:** `alembic`, `argon2-cffi`, `PyJWT` (installed and pinned).
- **Blockers:** None; Phase 2 is complete.
- **Deliverables:** SQLAlchemy core data layer, initial Alembic migration (`users`, `refresh_tokens`, `audit_logs`), working `/api/v1/auth/*` endpoints, `audit_logs` service, seed script for initial Admin user.
- **Acceptance Criteria:** Alembic `upgrade`/`downgrade` succeeds cleanly on `utility_connect_test` (never on `utility_connect`); Admin/Staff login, refresh rotation, reuse revocation, and logout work; auth service normalizes email with `strip().lower()` before persistence and lookup; unauthenticated/unauthorized requests return `401`/`403`; auth events recorded in `audit_logs`; `ruff` and `pytest` pass with zero credential leaks.
- **Testing Requirements:** `pytest` suite against `utility_connect_test` (`127.0.0.1:5433`) for DB connectivity, model constraints, FK integrity, session/rollback lifecycle, Alembic `upgrade`/`downgrade`, auth, token expiry/reuse detection, RBAC enforcement, and audit logging.
- **Risks:** Weak secret handling, improper token family invalidation, or running destructive migration tests against `utility_connect`.

---

### Phase 3: Consumer Management and Synthetic Data
- **Status:** `COMPLETED` (`P3-T1`, `P3-T2`, `P3-T3.1`, `P3-T3.2`, `P3-T3.2e`, and `P3-T3.2f` `COMPLETED`)
- **Objective:** Implement `consumers` and `billing_records` models, synthetic data seeder, and Admin Consumer CRUD APIs.
- **Scope:** Controlled sample data only (`is_sample_data = true` when seeded; ORM default `false`).
- **Tasks:**
  1. `P3-T1` (`COMPLETED`): Implemented `Consumer`, `BillingRecord`, and `BillingStatus` ORM models in `backend/app/modules/consumers/models.py`, registered in `backend/alembic/env.py`, and added 8 metadata unit tests (`test_consumer_model.py`, `test_billing_record_model.py`).
  2. `P3-T2` (`COMPLETED`): Generated two separate Alembic migrations (`2514de9e0f68_create_consumers_table.py` revising `42fa4f402737`, and `a3179ca42c00_create_billing_records_table.py` revising `2514de9e0f68`), verified offline SQL, full upgrade -> `downgrade -1` -> `downgrade 42fa4f402737` -> `upgrade head` cycle on `utility_connect_test` (PostgreSQL 16.16, `127.0.0.1:5433`), verified `alembic check` (`No new upgrade operations detected.`), updated `test_alembic.py`, and verified `ruff` + 158 non-DB `pytest` tests passing. `utility_connect` and PostgreSQL 19 remained untouched.
  3. `P3-T3.1` (`COMPLETED`): Added `NotFoundError` (`404`), `ConflictError` (`409`), and `demo_pin`/`demo_pin_hash`/`pin` redaction in `backend/app/core/exceptions.py`; added `CONSUMER_CREATED`, `CONSUMER_UPDATED`, `CONSUMER_ACTIVATED`, `CONSUMER_DEACTIVATED`, and `CONSUMER_PHONE_REVEALED` metadata schemas in `backend/app/modules/audit/schemas.py`; added `CONSUMER_PHONE_REVEAL_POLICY` (30/60s) and `admin_key()` in `backend/app/core/rate_limit.py`; verified `ruff` + 24 focused tests + 161 non-DB `pytest` tests passing.
  4. `P3-T3.2` (`COMPLETED`): Implemented Consumer schemas, `ConsumerService`, `/api/v1/consumers/*` router, `main.py` wiring, and unit/PostgreSQL integration tests.
  5. `P3-T3.2e` (`COMPLETED` — Final Independent Audit `PASS`): Final independent read-only security audit returned `PASS` with 0 Critical/High/Medium/Low findings. C1 URL bypass, Alembic isolation, cleanup safety, atomicity/concurrency, and documentation consistency verified. Deferred non-blocking items: L3 integration marker/skip ergonomics, I1 Git provenance, I2 additional host identity checks.
  6. `P3-T3.2f` (`COMPLETED`): Implemented idempotent, deterministic synthetic `Consumer` & `BillingRecord` seeder (`backend/app/modules/consumers/seed.py`) with `is_sample_data=True`, Argon2id-hashed `demo_pin`, valid `expected_digit_count`, and `PAID`/`UNPAID`/`OVERDUE` billing records across billing periods, plus non-overwrite protection for existing/non-sample records. Added 6 unit tests (`backend/tests/test_consumer_seed.py`) and 2 PostgreSQL 16 integration tests (`backend/tests/test_consumer_seed_integration.py`). Verification: `ruff check .` & `ruff format --check` clean; 374 non-DB `pytest` tests pass; 2 PostgreSQL 16 integration tests pass on `utility_connect_test` (`127.0.0.1:5433`).
- **Dependencies:** Phase 2.
- **Deliverables:** Consumer management APIs and deterministic demo dataset (consumers + sample bills).
- **Acceptance Criteria:** Admin can list, search, create, and inspect sample consumers and their billing history.
- **Testing Requirements:** `pytest` CRUD, pagination, and RBAC tests.
- **Risks:** Accidental use of non-synthetic/real PII.

---

### Phase 4: WhatsApp Cloud API and Webhook Integration
- **Status:** `COMPLETED` (`billing` read lookup + `whatsapp` models, migration `140fce087205`, HMAC-SHA256 webhook, `wamid` idempotency, `MockWhatsAppTransport`, and verification/bill-lookup state machine)
- **Objective:** Implement webhook verification, HMAC-SHA256 validation, `whatsapp_sessions`/`whatsapp_messages` tables, `MockWhatsAppTransport`, and consumer verification state machine.
- **Scope:** Mock transport active by default; real Meta Cloud API calls remain disabled.
- **Tasks:** Build `/api/v1/webhooks/whatsapp` (`GET` & `POST`), idempotency check (`wamid`), rate-limited consumer verification flow, bill-status lookup flow.
- **Dependencies:** Phase 3.
- **Deliverables:** Conversational bot state machine supporting Verification and Sample Bill Lookup via mock/webhook payloads.
- **Acceptance Criteria:** Invalid HMAC rejected (`403`); duplicate `wamid` ignored; verified consumer can view sample bill.
- **Testing Requirements:** `pytest` webhook signature, idempotency, rate-limit, and state-machine tests.
- **Risks:** Meta webhook payload schema edge cases.

---

### Phase 5: Meter Photo Upload and OCR
- **Status:** `COMPLETED` (`LocalStorageBackend` with `<= 5 MB` + magic-byte + EXIF/metadata stripping + UUID filenames, protected `GET /api/v1/media/{file_id}`, and `OpenCVTesseractOCRProvider` with graceful degradation)
- **Objective:** Implement secure media ingestion, OpenCV preprocessing, Tesseract OCR digit extraction, and confidence scoring.
- **Scope:** Local filesystem media storage + local OpenCV/Tesseract pipeline.
- **Tasks:** Build `StorageBackend` (magic-byte check, `<= 5 MB`, EXIF strip, UUID filename), `OCRProvider` (OpenCV + Tesseract), protected `/api/v1/media/{id}` endpoint, and WhatsApp photo intake flow.
- **Dependencies:** Phase 4.
- **Deliverables:** End-to-end photo upload -> OCR extraction -> consumer confirmation prompt.
- **Acceptance Criteria:** Valid meter images return numeric reading + confidence; invalid files rejected; EXIF stripped.
- **Testing Requirements:** `pytest` with sample synthetic meter images, blur/corrupt image edge cases, and upload security tests.
- **Risks:** Tesseract accuracy on low-contrast/skewed photos (mitigated by OpenCV preprocessing & confidence routing).

---

### Phase 6: Meter Reading Validation and Approval
- **Status:** `COMPLETED` (`meter_readings` & `system_settings` migration `d3928be83777`, validation engine, `ReadingService`, and `/api/v1/readings/*` Staff/Admin review APIs)
- **Objective:** Implement automated reading validation rules and Staff/Admin verification APIs.
- **Scope:** Auto-approval vs `PENDING_REVIEW` flagging, manual approve/correct/reject actions.
- **Tasks:** Create `meter_readings` and `system_settings` migrations, validation engine (confidence threshold, monotonicity, spike check), `/api/v1/readings/*` review endpoints.
- **Dependencies:** Phase 5.
- **Deliverables:** Reading validation service and Staff/Admin verification APIs.
- **Acceptance Criteria:** Low-confidence or anomalous readings route to `PENDING_REVIEW`; Staff/Admin actions update status and write `audit_logs`.
- **Testing Requirements:** `pytest` boundary tests for validation rules and review state transitions.
- **Risks:** Edge cases around meter rollover.

---

### Phase 7: Billing Grievances and Ticket Management
- **Status:** `COMPLETED` (`grievances` & `grievance_events` migration `7d767ef9380b`, `UC-GRV-YYYYMMDD-XXXX` ticket generator, `GrievanceService` with `BR-03` terminal immutability & Staff scoping, and `/api/v1/grievances/*` endpoints)
- **Objective:** Implement `grievances` & `grievance_events` models, unique ticket ID generator (`UC-GRV-YYYYMMDD-XXXX`), WhatsApp registration flow, and Staff/Admin management APIs.
- **Scope:** Full grievance lifecycle (`OPEN` -> `IN_PROGRESS` / `PENDING_CONSUMER` -> `RESOLVED` / `CLOSED` / `REJECTED`).
- **Tasks:** Alembic migration, ticket generator, WhatsApp grievance intake flow, `/api/v1/grievances/*` assignment, status transition, and comment endpoints.
- **Dependencies:** Phase 4, Phase 6.
- **Deliverables:** End-to-end grievance registration and back-office management APIs.
- **Acceptance Criteria:** Unique ticket IDs generated without collisions; invalid state transitions blocked; Staff only see/update assigned or permitted views.
- **Testing Requirements:** `pytest` lifecycle state-machine, concurrency/uniqueness, and RBAC tests.
- **Risks:** Race conditions on ticket sequence numbering.

---

### Phase 8: Complaint Tracking and WhatsApp Notifications
- **Status:** `COMPLETED` (`notifications` migration `e44d0a68fd48`, `NotificationService` via `MockWhatsAppTransport`, integrated reading/grievance notifications, and WhatsApp reading/grievance/ticket-tracking flows)
- **Objective:** Implement WhatsApp ticket tracking flow and event-driven outbound notification dispatcher.
- **Scope:** Notifications for reading review outcomes and grievance updates (routed through `MockWhatsAppTransport` unless explicitly authorized).
- **Tasks:** Build WhatsApp ticket-tracking intent, notification templates, async dispatch queue, and `whatsapp_messages` logging.
- **Dependencies:** Phase 6, Phase 7.
- **Deliverables:** Automated notification pipeline and conversational ticket tracker.
- **Acceptance Criteria:** Status changes trigger logged outbound notifications; consumers can query ticket status via WhatsApp.
- **Testing Requirements:** `pytest` notification trigger and WhatsApp tracking flow tests.
- **Risks:** Duplicate notifications on retry.

---

### Phase 9: React Admin and Staff Dashboard
- **Status:** `COMPLETED` (Typed API client with single-flight `/auth/refresh` retry, `AuthContext`, `ProtectedRoute`, `AppShell` using `tokens.css`, Login, Admin/Staff dashboards, Consumers + masked phone reveal, Split-Pane Reading Verification, Grievances + timeline/status/comments, and Phase 10–11 placeholders)
- **Objective:** Build the complete React + TypeScript + Vite web application implementing all 12 Admin screens and 5 Staff screens per `DESIGN.md`.
- **Scope:** Login, AppShell, RBAC routing, all Admin/Staff views, split-pane Reading Verification, and Grievance Timeline.
- **Tasks:** Implement design tokens, reusable components, AuthContext, Admin pages, Staff pages, and loading/empty/error states.
- **Dependencies:** Phase 2–8 APIs.
- **Deliverables:** Complete frontend dashboard matching `DESIGN.md`.
- **Acceptance Criteria:** All 12 Admin and 5 Staff screens functional, responsive, and WCAG 2.1 AA compliant.
- **Testing Requirements:** Vitest component tests + Playwright/E2E smoke tests for critical Admin & Staff flows.
- **Risks:** UI divergence from `DESIGN.md` tokens or state handling gaps.

---

### Phase 10: QR Code and Consumer Entry Workflow
- **Status:** `COMPLETED` (Pure-Python SVG/PNG QR encoder, `QRService` `wa.me` deep-link builder with unsafe prefill rejection & `QR_GENERATED` audit logging, `ADMIN`-only `/api/v1/qr/preview` & `/download`, and frontend `SettingsQrPage`)
- **Objective:** Implement QR code generator API and Settings UI integration for `wa.me` deep-linked intents.
- **Scope:** PNG/SVG QR generation and bot deep-link intent routing.
- **Tasks:** Build `/api/v1/qr/*` generator, integrate into Admin Settings screen, wire bot pre-filled command parser.
- **Dependencies:** Phase 4, Phase 9.
- **Deliverables:** Downloadable QR codes and direct-intent WhatsApp entry.
- **Acceptance Criteria:** Scanning/invoking pre-filled command routes directly to target workflow post-verification.
- **Testing Requirements:** `pytest` QR generation & intent routing tests.
- **Risks:** URL encoding issues with pre-filled WhatsApp text.

---

### Phase 11: Reports, Analytics and Audit Logs
- **Status:** `COMPLETED` (`AnalyticsService` KPIs, formula-safe CSV exports with `ANALYTICS_CSV_EXPORTED` audit logging, masked `/api/v1/logs/whatsapp`, immutable `/api/v1/logs/audit`, and frontend `ReportsAnalyticsPage`, `WhatsAppLogsPage`, `AuditLogsPage`)
- **Objective:** Implement operational KPIs, CSV report exports, WhatsApp activity log viewer, and immutable Audit log viewer.
- **Scope:** Admin analytics, CSV export, and log inspection APIs/UI.
- **Tasks:** Build `/api/v1/analytics/*` and `/api/v1/logs/*`, connect Admin Reports, WhatsApp Logs, and Audit Logs screens.
- **Dependencies:** Phase 9.
- **Deliverables:** Working analytics charts, CSV exports, and searchable log tables.
- **Acceptance Criteria:** CSV exports match filtered DB records; PII remains masked in logs; audit logs cannot be modified.
- **Testing Requirements:** `pytest` aggregation accuracy and CSV format tests.
- **Risks:** Slow aggregation queries on large datasets (mitigate with DB indexes).

---

### Phase 12: Security, Regression and Integration Testing
- **Status:** `COMPLETED`
- **Objective:** Execute full end-to-end integration tests, security hardening checks, and regression suite.
- **Scope:** RBAC bypass checks, HMAC spoofing checks, file-upload fuzzing, rate-limit verification, full E2E user journeys.
- **Tasks:** Run full `pytest`, `ruff`, `eslint`, `vitest`, Playwright E2E, and OWASP-aligned security checklist.
- **Dependencies:** Phase 11.
- **Deliverables:** Passing test suite report and security verification summary.
- **Acceptance Criteria:** Zero critical/high security findings; >= 80% backend coverage; all E2E journeys pass.
- **Testing Requirements:** Full automated regression + security test suite.
- **Risks:** Flaky E2E tests or uncovered edge cases.

---

### Phase 13: Deployment Preparation
- **Status:** `COMPLETED`
- **Objective:** Prepare production-ready Dockerfiles, reverse-proxy config, and deployment runbooks (without executing deployment).
- **Scope:** Packaging and documentation only; no live deployment without explicit approval.
- **Tasks:** Create multi-stage Dockerfiles, production `docker-compose.prod.yml` template, Nginx config, backup/restore runbook.
- **Dependencies:** Phase 12.
- **Deliverables:** Containerized build artifacts and deployment runbook.
- **Acceptance Criteria:** Containers build cleanly and pass local smoke test in staging-like compose stack.
- **Testing Requirements:** Container build & startup healthcheck verification.
- **Risks:** Environment variable misconfiguration.

---

### Phase 14: Final Verification and Project Completion
- **Status:** `COMPLETED`
- **Objective:** Conduct final acceptance audit against `PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, and `RULES.md`, and finalize `MEMORY.md`.
- **Scope:** Final verification and handover report.
- **Tasks:** Verify all acceptance criteria, confirm zero real PII/production leaks, update `TASK.md` and `MEMORY.md`.
- **Dependencies:** Phase 13.
- **Deliverables:** Final Project Completion Report.
- **Acceptance Criteria:** 100% of prototype acceptance criteria verified and documented.
- **Testing Requirements:** Final clean-room test run.
- **Risks:** Unresolved documentation drift.
