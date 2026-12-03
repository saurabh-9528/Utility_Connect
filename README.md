# Utility Connect

**WhatsApp Meter-Reading & Billing Grievance Automation System**

Utility Connect is a modular monolith web platform that automates utility consumer self-service over WhatsApp and back-office operations through a role-based Admin/Staff web dashboard. The platform is built as a controlled-data prototype using synthetic consumer/billing records (`is_sample_data`) and sandboxed messaging (`WHATSAPP_TRANSPORT=mock` by default).

---

## Current Status

- **Project Status:** `COMPLETED` (**Cycle 0** and **Phases 1–14** `COMPLETED`)
- **Latest Alembic Head:** `e44d0a68fd48` (8 sequential migrations across 12 PostgreSQL 16 tables)
- **Verification Snapshot:**
  - **Backend:** `ruff check .` clean; `431 passed` in `pytest --cov=app --cov-fail-under=80` (**88.30%** coverage across `3871` statements)
  - **Frontend:** `vitest run` (**3 files / 5 tests passed**), `eslint .` (**0 errors**), `tsc --noEmit` clean, `vite build` (**49 modules**), `prettier --check .` clean, Playwright E2E (**1 passed**)

---

## Core Features & Security Controls

- **Authentication, Sessions & RBAC (`auth`):** Argon2id password hashing (`argon2-cffi`), HS256 JWT access tokens (15m TTL, `JWT_SECRET_PREVIOUS` rotation), `HttpOnly` SHA-256 refresh cookies (`uc_refresh_token`) with token-family reuse revocation, Origin/Referer CSRF validation (`verify_csrf_origin`), and `ADMIN` / `STAFF` role guards (`require_roles`).
- **Consumer & Billing Management (`consumers`, `billing`):** Synthetic seeder (`consumers/seed.py`), paginated search with `ILIKE` wildcard escaping, `SELECT ... FOR UPDATE` lifecycle locking, phone-number masking (`+91******3210`), rate-limited Admin phone reveal (`30/60s`), Argon2id `demo_pin` hashing, and read-only billing lookups.
- **WhatsApp Webhook & State Machine (`whatsapp`):** `GET` challenge verification, `POST` `X-Hub-Signature-256` HMAC verification, per-phone rate limiting (`30/60s`), `wamid` idempotency, consumer phone/PIN verification with 5-failure lockout, and `CHECK_BILL`, `SUBMIT_READING`, `FILE_GRIEVANCE`, `TRACK_TICKET`, and `LOGOUT` flows backed by `MockWhatsAppTransport` (`ALLOW_LIVE_WHATSAPP=false` guard).
- **Quarantined Media & OCR (`ocr`):** `<= 5 MB` upload cap, JPEG/PNG/WebP magic-byte verification, pure-Python EXIF/metadata stripping, UUIDv4 storage outside web root (`MEDIA_ROOT`), path-traversal/IDOR guards, protected `GET /api/v1/media/{file_id}` (`nosniff`, `private, no-store`), and OpenCV + Tesseract digit extraction with graceful `UNAVAILABLE` fallback.
- **Meter Reading Validation & Review (`readings`):** Configurable `system_settings` thresholds, `evaluate_reading` anomaly/range engine, `FOR UPDATE` row locking, and split-pane Staff/Admin verification (`APPROVE`, `CORRECT`, `REJECT`).
- **Billing Grievances (`grievances`):** Collision-safe `UC-GRV-YYYYMMDD-XXXX` ticket generator, `BR-03` terminal immutability (`CLOSED` / `REJECTED`), Staff assignment scoping, least-loaded auto-assign, timeline comments, and status transitions.
- **Outbound Notifications (`notifications`):** Queued notification persistence, template rendering, `MockWhatsAppTransport` dispatch, sanitized `FAILED` error tracking, and recovery dispatcher.
- **`wa.me` QR Generator (`qr`) & Analytics (`analytics`):** Pure-Python SVG/PNG QR encoder (`ADMIN`-only `/api/v1/qr/preview` & `/download` with `QR_GENERATED` audit), single-pass SQL KPIs (`/api/v1/analytics/kpis`), formula-injection-escaped CSV exports (`/api/v1/analytics/exports/*.csv`), masked WhatsApp logs, and immutable `ADMIN` audit logs (`audit`).
- **React Admin & Staff Dashboard (`frontend/`):** Typed fetch client with single-flight `/api/v1/auth/refresh` `401` retry, `AuthContext` & `ProtectedRoute`, design tokens (`styles/tokens.css`), Admin & Staff dashboards, split-pane reading verification (zoom/rotate), grievance timelines, QR settings, and Reports/Logs views.

---

## Technology Stack

| Layer | Technology | Pinned Version / Target | Source |
|---|---|---|---|
| **Backend** | Python, FastAPI, Uvicorn | `>=3.12,<3.13`, `0.115.6`, `0.34.0` | [backend/pyproject.toml](backend/pyproject.toml) |
| **ORM & DB** | SQLAlchemy `[asyncio]`, `asyncpg`, Alembic, PostgreSQL | `2.1.9`, `0.32.0`, `1.20.1`, PostgreSQL `16` (`5433`) | [backend/pyproject.toml](backend/pyproject.toml) |
| **Security** | `argon2-cffi`, `PyJWT` (`HS256`) | `25.1.0`, `2.15.1` | [backend/pyproject.toml](backend/pyproject.toml) |
| **Backend QA** | `pytest`, `pytest-asyncio`, `pytest-cov`, `httpx`, `ruff` | `8.3.4`, `0.25.0`, `6.0.0`, `0.28.1`, `0.8.4` | [backend/pyproject.toml](backend/pyproject.toml) |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS | `18.3.1`, `5.7.2`, `6.0.5`, `3.4.17` | [frontend/package.json](frontend/package.json) |
| **Frontend QA** | Vitest, Testing Library, Playwright, ESLint, Prettier | `3.0.5+`, `16.2.0+`, `1.50.1+`, `9.17.0`, `3.4.2` | [frontend/package.json](frontend/package.json) |
| **Deployment** | Multi-stage Dockerfiles, Docker Compose, Nginx | Python 3.12-slim, Node 22, Nginx 1.27, Postgres 16 | [docker-compose.prod.yml](docker-compose.prod.yml) |

---

## Repository Structure

```text
Utility Connect/
├── .env.example                 # Local development environment template
├── .env.prod.example            # Production environment template (safe WhatsApp defaults)
├── docker-compose.prod.yml      # Production stack: postgres, backend, frontend, nginx
├── deploy/nginx/default.conf    # Reverse proxy (/api/ -> backend:8000, / -> frontend:8080)
├── backend/
│   ├── Dockerfile               # Multi-stage non-root backend image + healthcheck
│   ├── alembic.ini              # Async Alembic configuration
│   ├── pyproject.toml           # Dependencies, ruff & pytest settings
│   ├── alembic/versions/        # 8 sequential PostgreSQL 16 migrations (head: e44d0a68fd48)
│   ├── app/
│   │   ├── main.py              # FastAPI factory, CORS, /api/v1/health & module routers
│   │   ├── core/                # config, database, exceptions, logging, rate_limit, security
│   │   └── modules/             # auth, audit, consumers, billing, whatsapp, ocr, readings, grievances, notifications, qr, analytics
│   └── tests/                   # Unit, security regression, and PostgreSQL 16 integration tests
├── frontend/
│   ├── Dockerfile               # Multi-stage Vite build -> unprivileged Nginx (port 8080)
│   ├── nginx.spa.conf           # SPA try_files fallback & immutable asset caching
│   ├── vitest.config.ts         # Vitest + jsdom configuration
│   ├── playwright.config.ts     # Playwright E2E configuration
│   ├── e2e/                     # Playwright E2E specs
│   └── src/                     # api/, auth/, components/, pages/, router/, styles/, types/
└── doc/                         # PRD, ARCHITECTURE, DESIGN, RULES, TASK, MEMORY, DEPLOYMENT
```

---

## Local Development Setup

### Prerequisites
- Python `>=3.12,<3.13`
- Node.js & `npm`
- Native PostgreSQL `16` listening on `127.0.0.1:5433` with `utility_connect` and `utility_connect_test` databases

### 1. Environment & Dependencies
```powershell
Copy-Item .env.example .env
# Edit .env: set DATABASE_URL (port 5433) and a strong JWT_SECRET (>= 43 urlsafe or >= 64 hex chars)

cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

cd ..\frontend
npm ci
```

### 2. Migrate, Seed & Run
```powershell
# From backend/
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m app.modules.auth.seed --email admin@example.com --full-name "Utility Connect Admin"
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

```powershell
# From frontend/
npm run dev
```
- Frontend dev server: `http://localhost:5173`
- Backend OpenAPI docs: `http://127.0.0.1:8000/docs` and `http://127.0.0.1:8000/redoc`

---

## Verification & Test Suites

> **Database Safety:** Integration tests and `ALEMBIC_TEST_MODE=1` strictly target `utility_connect_test` on `127.0.0.1:5433` via `TEST_DATABASE_URL` and refuse to run against `utility_connect`.

### Backend (`backend/`)
```powershell
.\.venv\Scripts\ruff.exe check .

# Non-DB unit & safety tests
.\.venv\Scripts\pytest.exe -k "not integration"

# Full suite + coverage against utility_connect_test
$env:TEST_DATABASE_URL = "postgresql+asyncpg://<user>:<password>@127.0.0.1:5433/utility_connect_test"
.\.venv\Scripts\pytest.exe --cov=app --cov-fail-under=80 -q
```

### Frontend (`frontend/`)
```powershell
npm test
npm run lint
.\node_modules\.bin\tsc.cmd --noEmit
npm run build
npm run format:check
npm run test:e2e
```

---

## Production Deployment Quickstart

See [doc/DEPLOYMENT.md](doc/DEPLOYMENT.md) for the full pre-flight checklist, TLS setup, `pg_dump`/`pg_restore` + `media_data` backups, and rollback procedures.

```bash
cp .env.prod.example .env.prod && chmod 600 .env.prod
# Populate POSTGRES_PASSWORD, JWT_SECRET, and CORS_ORIGINS in .env.prod
# Keep WHATSAPP_TRANSPORT=mock and ALLOW_LIVE_WHATSAPP=false unless live API is authorized

docker compose --env-file .env.prod -f docker-compose.prod.yml config -q
docker compose --env-file .env.prod -f docker-compose.prod.yml build
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d postgres
docker compose --env-file .env.prod -f docker-compose.prod.yml run --rm backend alembic upgrade head
docker compose --env-file .env.prod -f docker-compose.prod.yml run --rm backend python -m app.modules.auth.seed
docker compose --env-file .env.prod -f docker-compose.prod.yml up -d
```

---

## Governance & Documentation

- [doc/PRD.md](doc/PRD.md) — Product requirements & acceptance criteria
- [doc/ARCHITECTURE.md](doc/ARCHITECTURE.md) — Modular monolith design, schema, and security architecture
- [doc/DESIGN.md](doc/DESIGN.md) — UI design tokens, screens, and workflows
- [doc/RULES.md](doc/RULES.md) — Engineering & database safety rules
- [doc/DEPLOYMENT.md](doc/DEPLOYMENT.md) — Production deployment, backup/restore, and rollback runbook
- [doc/TASK.md](doc/TASK.md) & [doc/MEMORY.md](doc/MEMORY.md) — Execution roadmap and verified project state

---

## License

No `LICENSE` file has been defined in this repository yet.
