# System Architecture Specification
## Utility Connect — WhatsApp Meter-Reading & Billing Grievance Automation System

**Document Status:** Active — Phase 3 Implementation (`P3-T3.2e` L1/L2 remediation pending final verification)  
**Version:** 1.1.0  
**Last Updated:** 2026-12-03  
**Authorization Scope:** Implementation authorized through Phase 3 (`P3-T1`–`P3-T3.2`); `P3-T3.2e` remediation applied, pending final independent verification. No deployment or later-phase work is authorized.

---

## 1. System Architecture Overview

Utility Connect is designed as a **Modular Monolith** with a decoupled **React SPA** frontend and a **PostgreSQL** relational database.

### 1.1 Architectural Style Decision: Modular Monolith
- **Decision:** Adopt a **Modular Monolith** in Python/FastAPI rather than microservices.
- **Reasoning:**
  - The platform is a prototype/demonstration system operated by a small engineering team.
  - Microservices introduce distributed-transaction complexity, network latency, service discovery, and deployment overhead without delivering proportional value at prototype scale.
  - Clear internal module boundaries (`auth`, `consumers`, `whatsapp`, `ocr`, `readings`, `billing`, `grievances`, `notifications`, `analytics`, `audit`) enforce separation of concerns and allow future extraction (e.g., isolating OCR into a dedicated worker service) if horizontal scaling demands it.

### 1.2 High-Level Component Diagram

```
+-------------------+       HTTPS / REST + JSON        +-----------------------------------+
|  Admin & Staff    | <------------------------------> |        FastAPI Backend            |
|  React + Vite SPA |                                  |        (Modular Monolith)         |
+-------------------+                                  |                                   |
                                                       |  [Auth & RBAC]    [Audit Log]     |
+-------------------+    HTTPS Webhook (HMAC-SHA256)   |  [Consumers]      [Billing (Demo)]|
|  Meta WhatsApp    | -------------------------------> |  [WhatsApp Bot]   [Grievances]    |
|  Cloud API        | <------------------------------- |  [OCR Pipeline]   [Notifications] |
|  (or Mock Mode)   |    Graph API Outbound (Gated)    |  [Readings]       [Analytics]     |
+-------------------+                                  +-----------------------------------+
         ^                                                   |                   |
         | QR Deep Link                                      v                   v
+-------------------+                                  +------------+    +---------------+
|     Consumer      |                                  | PostgreSQL |    | Local Media   |
|  (WhatsApp App)   |                                  |     16     |    | Storage       |
+-------------------+                                  +------------+    +---------------+
```

---

## 2. Technology Stack & Decision Rationale

| Layer | Selected Technology | Reasoning |
|-------|---------------------|-----------|
| **Backend** | Python 3.12+ & FastAPI | High developer velocity, native `async/await`, automatic OpenAPI 3.1 docs, strict Pydantic v2 validation, and seamless integration with Python CV/OCR libraries (OpenCV). |
| **Frontend** | React 18+ (TypeScript) + Vite | Industry-standard component ecosystem, fast HMR builds via Vite, strong type safety with TypeScript, and rich dashboard/table/charting support. |
| **Styling** | Tailwind CSS + CSS Design Tokens | Rapid, consistent implementation of `DESIGN.md` tokens, zero runtime CSS-in-JS overhead, and clean responsive utilities. |
| **Database** | PostgreSQL 16 | ACID compliance for financial/grievance/audit integrity, strong foreign-key constraints, JSONB support for OCR metadata and audit diffs. |
| **ORM & Migrations** | SQLAlchemy 2.0 (async) + Alembic | Mature, type-safe ORM with deterministic schema migrations. |
| **OCR Engine** | OpenCV (`opencv-python-headless`) + Tesseract OCR (`pytesseract`) | Zero external API cost, runs locally without sending prototype images to third-party clouds, deterministic preprocessing pipeline. Wrapped behind an `OCRProvider` interface for future Cloud Vision/VLM upgrades. |
| **WhatsApp Integration** | Official Meta WhatsApp Cloud API (Graph API) | Official, supported, webhook-based API without unofficial browser-scraping risks. Abstracted behind `WhatsAppTransport` (`MockTransport` default in prototype). |
| **Authentication** | JWT (Access + Refresh) + Argon2id | Stateless API verification with short-lived access tokens (15m), revocable refresh tokens, and memory-hard password hashing. |

---

## 3. Backend Architecture (Modular Monolith)

```
backend/
  app/
    core/           # Config (Pydantic Settings), security, database, logging, exceptions
    modules/
      auth/         # Login, refresh, RBAC dependencies, user management
      consumers/    # Consumer CRUD, verification logic, sample data seeding
      billing/      # Controlled sample billing records & lookup service
      whatsapp/     # Webhook endpoint, signature verification, state machine, transport
      ocr/          # OpenCV preprocessing, Tesseract extraction, confidence scoring
      readings/     # Meter reading submission, validation rules, staff review
      grievances/   # Ticket generation, assignment, lifecycle transitions, comments
      notifications/# Outbound message templating & dispatch queue
      analytics/    # KPI aggregations & CSV report generation
      audit/        # Immutable audit log writer & query service
    main.py         # FastAPI app factory, middleware, router registration
```

### 3.1 Dependency Rules
- Modules communicate via **service interfaces** or **domain events**, never by directly importing another module's internal ORM models for writes.
- Every state-changing service method accepts an `actor_id` / `actor_role` and emits an audit record via the `audit` module.

---

## 4. Frontend Architecture

```
frontend/
  src/
    api/            # Typed API client & TanStack Query hooks
    auth/           # AuthContext, ProtectedRoute, RoleGuard (ADMIN | STAFF)
    components/     # Reusable UI primitives matching DESIGN.md
    layouts/        # AppShell (Sidebar, Header, Breadcrumbs, ToastContainer)
    pages/
      admin/        # 12 Admin screens
      staff/        # 5 Staff screens
      auth/         # Login page
    styles/         # Design tokens (CSS variables) & Tailwind config
```

---

## 5. Database Architecture & Entities

### 5.1 Core Entities & Relationships

1. **`users`**: `id (UUID PK)`, `email (UNIQUE)`, `password_hash`, `full_name`, `role (ADMIN | STAFF)`, `is_active`, `created_at`, `updated_at`.
2. **`refresh_tokens`**: `id (UUID PK)`, `user_id (FK -> users)`, `token_hash (UNIQUE)`, `family_id (UUID)`, `expires_at`, `revoked_at (nullable)`, `created_at`.
3. **`consumers`**: `id (UUID PK)`, `consumer_number (UNIQUE)`, `full_name`, `phone_number (UNIQUE)`, `demo_pin_hash (nullable)`, `expected_digit_count (INT, nullable)`, `address`, `meter_serial`, `tariff_category`, `is_sample_data (BOOLEAN DEFAULT TRUE)`, `created_at`.
4. **`billing_records`**: `id (UUID PK)`, `consumer_id (FK -> consumers)`, `bill_number (UNIQUE)`, `billing_period`, `previous_reading`, `current_reading`, `units_consumed`, `amount_due`, `due_date`, `status (PAID | UNPAID | OVERDUE)`, `created_at`.
5. **`meter_readings`**: `id (UUID PK)`, `consumer_id (FK -> consumers)`, `image_path`, `ocr_extracted_value`, `ocr_confidence`, `consumer_confirmed_value`, `final_verified_value`, `validation_status (AUTO_APPROVED | PENDING_REVIEW | APPROVED | REJECTED)`, `flag_reason`, `reviewed_by (FK -> users, nullable)`, `reviewed_at`, `created_at`.
6. **`grievances`**: `id (UUID PK)`, `ticket_id (UNIQUE, UC-GRV-YYYYMMDD-XXXX)`, `consumer_id (FK -> consumers)`, `related_reading_id (FK -> meter_readings, nullable)`, `category`, `description`, `attachment_path (nullable)`, `status (OPEN | IN_PROGRESS | PENDING_CONSUMER | RESOLVED | CLOSED | REJECTED)`, `priority (LOW | MEDIUM | HIGH)`, `assigned_to (FK -> users, nullable)`, `created_at`, `updated_at`, `resolved_at`.
7. **`grievance_events`**: `id (UUID PK)`, `grievance_id (FK -> grievances)`, `actor_type (CONSUMER | STAFF | ADMIN | SYSTEM)`, `actor_id`, `event_type (STATUS_CHANGE | COMMENT | ASSIGNMENT)`, `old_value`, `new_value`, `note`, `is_internal (BOOLEAN)`, `created_at`.
8. **`whatsapp_sessions`**: `id (UUID PK)`, `phone_number (UNIQUE)`, `consumer_id (FK -> consumers, nullable, ON DELETE SET NULL)`, `current_state`, `state_payload (JSONB)`, `is_verified (BOOLEAN)`, `failed_attempts (INT)`, `locked_until`, `expires_at`, `updated_at`.
9. **`whatsapp_messages`**: `id (UUID PK)`, `wamid (UNIQUE, nullable)`, `phone_number`, `direction (INBOUND | OUTBOUND)`, `message_type (TEXT | IMAGE | INTERACTIVE)`, `content_summary`, `status (RECEIVED | QUEUED | SENT | FAILED | MOCKED)`, `created_at`.
10. **`notifications`**: `id (UUID PK)`, `consumer_id (FK -> consumers)`, `event_type`, `payload (JSONB)`, `status (PENDING | QUEUED | SENT | FAILED | MOCKED)`, `attempts (INT DEFAULT 0)`, `last_error (nullable)`, `created_at`, `sent_at (nullable)`.
11. **`system_settings`**: `key (VARCHAR PK)`, `value (JSONB)`, `description`, `updated_by (FK -> users, nullable)`, `updated_at`.
12. **`audit_logs`**: `id (UUID PK)`, `actor_id`, `actor_role`, `action`, `entity_type`, `entity_id`, `metadata (JSONB)`, `ip_address`, `created_at` (append-only).

### 5.2 Relationship Semantics & Migration Phasing

- **WhatsApp Session to Consumer Relationship (`whatsapp_sessions` ↔ `consumers`):**
  - The relational link between `whatsapp_sessions` and `consumers` is established via the nullable foreign key `whatsapp_sessions.consumer_id -> consumers.id` (`ON DELETE SET NULL`), representing a **zero-or-one-to-many** (`consumers 1 : 0..N whatsapp_sessions`) association over time (`consumer_id` is `NULL` prior to verification, and multiple historical or alternate-phone demo sessions may reference a consumer across time).
  - The `UNIQUE` constraint on `whatsapp_sessions.phone_number` does **not** define a `1:1` relationship with `consumers`; rather, it enforces `PRD.md` **BR-01 (Single Active Session)** by guaranteeing at most one active session row per WhatsApp phone number (cleared/replaced on `LOGOUT`/`EXIT` or session expiry).
- **Alembic Migration Phasing & Workflow:**
  - **Phase 2 (Initial Migration):** `users`, `refresh_tokens`, `audit_logs` only.
  - **Phase 3:** `consumers`, `billing_records`.
  - **Phase 4:** `whatsapp_sessions`, `whatsapp_messages`.
  - **Phase 6:** `meter_readings`, `system_settings` (deferred from Phase 2 to Phase 6 when settings functionality is implemented).
  - **Phase 7:** `grievances`, `grievance_events`.
  - **Phase 8:** `notifications`.
  - **Migration Commands (run from `backend/`):**
    - Generate revision (after models are registered in `Base.metadata`): `.venv\Scripts\alembic.exe revision --autogenerate -m "<message>"`
    - Inspect offline SQL without modifying DB: `.venv\Scripts\alembic.exe upgrade head --sql`
    - Apply/rollback migrations (test DB `utility_connect_test` for destructive round-trips; `utility_connect` only for approved forward upgrades): `.venv\Scripts\alembic.exe upgrade head` / `.venv\Scripts\alembic.exe downgrade -1`
    - Approved test migration mode is explicit and fail-closed. Set `ALEMBIC_TEST_MODE=1` and `TEST_DATABASE_URL=<approved test-only URL>` in the process environment, then run Alembic from `backend/`. The URL must be exactly `postgresql+asyncpg://...@127.0.0.1:5433/utility_connect_test` with no query string, fragment, or control characters; both the raw URL and its effective SQLAlchemy components (`drivername`, host, port, database) are validated with `make_url()` before engine creation. Test mode never falls back to `DATABASE_URL`, requires online mode, and verifies the connected server identity before migrations execute. Unknown non-empty `ALEMBIC_TEST_MODE` values are rejected.

---

## 6. Key Subsystem Architectures

### 6.1 WhatsApp Cloud API & Webhook Architecture
- **`GET /api/v1/webhooks/whatsapp`**: Validates `hub.mode === "subscribe"` and `hub.verify_token` against `WHATSAPP_VERIFY_TOKEN`; returns `hub.challenge`.
- **`POST /api/v1/webhooks/whatsapp`**:
  1. Verifies `X-Hub-Signature-256` using HMAC-SHA256 with `WHATSAPP_APP_SECRET`. Rejects invalid signatures with `403`.
  2. Parses payload and checks `wamid` in `whatsapp_messages` for idempotency.
  3. Dispatches to the **Conversational State Machine** (`whatsapp_sessions`).
  4. Returns `200 OK` promptly; heavy tasks (image download + OCR) and outbound notifications run via background task runner with persistent `PENDING` state in PostgreSQL (`meter_readings` / `notifications`) so interrupted tasks can be recovered on startup.
- **Transport Abstraction:** `WhatsAppTransport` interface with `MockWhatsAppTransport` (logs outbound messages to DB/console without network calls, zero cost) and `MetaCloudAPITransport` (explicitly disabled unless `WHATSAPP_TRANSPORT=cloud`, `ALLOW_LIVE_WHATSAPP=true`, and authorized). Note: If `MetaCloudAPITransport` is enabled post-prototype, Meta's conversation-based pricing applies for business-initiated utility notifications sent outside the 24-hour customer-service window.

### 6.2 OCR Processing Architecture
1. **Acquire:** Download media via Meta Media API (or local mock file) into quarantined temp buffer.
2. **Validate:** Check magic bytes (`image/jpeg`, `image/png`, `image/webp`), size `<= 5 MB`, strip EXIF metadata.
3. **Preprocess (OpenCV):**
   - Resize to standard width while preserving aspect ratio.
   - Convert to grayscale; apply CLAHE (Contrast Limited Adaptive Histogram Equalization).
   - Apply bilateral filter to reduce noise while preserving digit edges.
   - Adaptive Gaussian thresholding + morphological closing.
   - Blur detection via Laplacian variance; if below threshold, mark low quality.
4. **Extract (Tesseract):** Run `pytesseract` with digit whitelist (`tessedit_char_whitelist=0123456789.`) and `--psm 7` / `--psm 6`.
5. **Score & Validate:** Compute character-level mean confidence (`0.00`–`1.00`), compare against `previous_reading`, and set `validation_status`.

### 6.3 Media Upload & Storage Strategy
- Wrapped behind a `StorageBackend` abstraction (`LocalStorageBackend` default; `S3StorageBackend` adapter for future object storage).
- On local/PaaS deployments, `MEDIA_ROOT` **must** reside on a persistent mounted volume (never ephemeral container disk) to survive restarts/redeploys.
- Stored outside web root in `MEDIA_ROOT` using UUIDv4 filenames (`<uuid>.<ext>`).
- Never trust client-supplied filenames or MIME headers.
- Served to authenticated Staff/Admin via a protected backend streaming endpoint (`GET /api/v1/media/{file_id}`) with RBAC checks—never exposed as public static files.

### 6.4 Authentication & Authorization Architecture
- **Dashboard Users:** Email + Password -> `POST /api/v1/auth/login` -> Short-lived JWT Access Token (15 min) + Refresh Token (HTTP-only cookie).
- **Refresh Rotation & Revocation:** Refresh tokens are persisted hashed in `refresh_tokens` with a `family_id`. Each `/auth/refresh` rotates the token and revokes the prior one; reuse of a revoked token invalidates the entire `family_id`. `/auth/logout` revokes the active refresh token server-side.
- **RBAC Dependencies:** `require_roles("ADMIN")` and `require_roles("ADMIN", "STAFF")` enforced at every FastAPI router/endpoint.
- **Consumers:** Authenticated per WhatsApp phone number + Consumer Number (+ `demo_pin_hash` if authorized demo testing from an alternate phone) stored in `whatsapp_sessions` with 30-minute sliding TTL and explicit `LOGOUT`/`EXIT` support.

---

## 7. API Structure

Base prefix: `/api/v1` (OpenAPI 3.1 available at `/docs` in non-production environments).

- `/auth/*` — login, refresh, logout, current user (`/me`)
- `/consumers/*` — CRUD, search, sample data overview (Admin; read-only details for Staff on assigned tickets)
- `/readings/*` — list, filter, detail, approve/correct/reject
- `/grievances/*` — list, detail, assign, update status, add comment
- `/staff/*` — staff user CRUD & workload summary (Admin only)
- `/analytics/*` — dashboard KPIs, trends, CSV exports
- `/logs/whatsapp` & `/logs/audit` — paginated log viewers (Admin only)
- `/qr/*` — QR code generation & intent configuration (Admin only)
- `/settings/*` — system thresholds (OCR confidence, session TTL) (Admin only)
- `/webhooks/whatsapp` — Meta Cloud API webhook (public, HMAC-protected)
- `/health` — liveness & DB readiness probe

---

## 8. Security, Logging, & Data Lifecycle

- **Security:** Strict CORS allowlist, security headers (`X-Content-Type-Options`, `X-Frame-Options`), rate limiting on `/auth/login` and consumer verification, parameterized SQLAlchemy queries, no secrets in code or logs.
- **Logging:** Structured JSON logs (`timestamp`, `level`, `request_id`, `module`, `message`) with automatic PII redaction (masking phone numbers and tokens).
- **Audit Trail:** `audit_logs` table is append-only at the application layer; no `UPDATE` or `DELETE` endpoints exist.
- **Data Lifecycle:** Demo data is clearly tagged (`is_sample_data = true`). Uploaded meter images and WhatsApp logs follow configurable retention policies.

---

## 9. Testing, Scalability & Reliability

- **Testing Architecture:** `pytest` + `httpx.AsyncClient` + dedicated PostgreSQL 16 test database (`utility_connect_test` at `127.0.0.1:5433`, plus transactional rollback fixtures). Integration tests require an explicit `TEST_DATABASE_URL`; they never fall back to `DATABASE_URL`, and raw control characters, query strings, fragments, and effective SQLAlchemy target mismatches are rejected so SQLAlchemy cannot reinterpret the connection target. Destructive migration/rollback tests (`alembic upgrade` / `downgrade`) must target `utility_connect_test` only and never run against `utility_connect`; Alembic test mode requires `ALEMBIC_TEST_MODE=1` plus the explicit approved test URL. Includes unit tests (mocked `OCRProvider`, validation rules, state machine), integration tests (real Tesseract on sample images, RBAC, webhook HMAC), and frontend component/E2E tests (Vitest + Playwright).
- **Scalability:** Stateless FastAPI workers behind Nginx/reverse proxy; OCR and outbound notifications can be offloaded from `BackgroundTasks` to Redis + ARQ/Celery without changing module interfaces.
- **Reliability, Backup & Recovery:** Webhook idempotency via `wamid`, database transaction rollbacks on failure, startup recovery of `PENDING` `notifications` and `meter_readings` rows, graceful fallback to manual entry/staff review whenever OCR fails, and synchronized backup/restore of PostgreSQL + `MEDIA_ROOT` so `image_path` references remain consistent.
