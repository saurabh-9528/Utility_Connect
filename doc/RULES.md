# Development Governance & Agent Rules
## Utility Connect

**Document Status:** Active — Cycle 0 (Governance Baseline)  
**Version:** 1.0.0  
**Last Updated:** 2026-12-01  

> **Authority:** These rules are binding on all AI coding agents and human contributors working on Utility Connect. The six foundational documents (`PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `RULES.md`, `TASK.md`, `MEMORY.md`) are the **single source of truth**.

---

## 1. Mandatory Pre-Work Protocol

1. **Read All Six Documents First:** Before starting any task or phase, agents MUST read `doc/PRD.md`, `doc/ARCHITECTURE.md`, `doc/DESIGN.md`, `doc/RULES.md`, `doc/TASK.md`, and `doc/MEMORY.md`.
2. **Inspect Repository State:** Review the current directory structure, git status, and existing code before proposing or making file changes.
3. **Check Authorization:** Verify in `MEMORY.md` and `TASK.md` that the target phase is explicitly authorized by the user. **Never** self-authorize a new phase.
4. **Conflict Resolution:** If a conflict is found between documents, or between a user prompt and existing docs, **STOP and report the conflict** instead of guessing.

---

## 2. Core Behavioral Prohibitions (Non-Negotiable)

Agents MUST:
1. Read all six documents before starting work.
2. Review the current repository state before changing files.
3. **Never** silently change architecture or project scope.
4. **Never** invent credentials or expose secrets.
5. **Never** commit secrets (`.env`, API keys, tokens, private keys).
6. **Never** perform unauthorized destructive operations (`rm -rf`, `DROP DATABASE`, `git reset --hard`).
7. **Never** deploy without explicit user approval.
8. **Never** push changes to remote repositories without explicit user approval.
9. **Never** send real WhatsApp messages without explicit user approval (use `MockWhatsAppTransport` by default).
10. **Never** use real customer data unless explicitly authorized and appropriately protected.
11. **Never** connect to actual utility billing systems without explicit authorization.
12. **Never** skip testing relevant to their changes.
13. **Never** claim tests passed unless they were actually executed after the final edit.
14. **Never** mark a task complete without verification.
15. **Never** modify unrelated files outside the authorized phase scope.
16. **Never** silently introduce unnecessary features, dependencies, or microservices.
17. **Stop** after the authorized phase and report results.

---

## 3. Scope, Architecture & Design Enforcement

- **PRD Scope Enforcement:** Do not implement features listed under "Out-of-Scope" or "Future Enhancements" in `PRD.md`.
- **Architecture Enforcement:** Maintain the **Modular Monolith** pattern in `ARCHITECTURE.md`. Do not introduce microservices, message brokers, or alternative databases without an approved architecture change.
- **Design Enforcement:** All frontend components, colors, typography, layouts, and screens must conform to `DESIGN.md`.

---

## 4. Coding, API & Database Standards

### 4.1 Coding Standards
- **Python (Backend):** Python 3.12+, type hints on all functions, `ruff` for linting/formatting, Pydantic v2 schemas for request/response validation. Keep functions small and single-purpose.
- **TypeScript (Frontend):** Strict TypeScript (`strict: true`), functional React components, ESLint + Prettier, no `any` types without justification.

### 4.2 API Standards
- All endpoints versioned under `/api/v1`.
- Consistent JSON error envelope: `{"detail": "...", "error_code": "..."}`.
- Never return raw database exceptions or stack traces in HTTP responses.
- Every endpoint (except `/health` and `/webhooks/whatsapp`) must enforce explicit authentication and RBAC role checks.
- Enforce mandatory rate limiting on `/api/v1/auth/*` and `/api/v1/webhooks/whatsapp` endpoints.

### 4.3 Database & Migration Rules
- Use SQLAlchemy 2.0 parameterized queries exclusively (zero string-interpolated SQL).
- Every schema change MUST have a corresponding **Alembic migration** script; never alter tables manually in production/dev DBs.
- All prototype consumer/billing tables must retain `is_sample_data` tagging.

---

## 5. Security, Secrets & Logging Standards

- **Environment Variables & Fail-Fast Startup:** Store all configuration in `.env` (gitignored) and document keys in `.env.example` with dummy placeholder values only. Application startup MUST fail fast if `JWT_SECRET` is empty, default, or weak (`< 32` chars), or if `WHATSAPP_TRANSPORT=cloud` is configured without both `ALLOW_LIVE_WHATSAPP=true` and explicit user authorization.
- **Passwords & Tokens:** Hash passwords with Argon2id (or Bcrypt); sign JWTs with strong secret keys from environment config.
- **File Uploads:** Validate magic bytes, enforce `<= 5 MB` limit, strip EXIF data, and save under UUID filenames outside the static web root.
- **Logging & Audit:** Mask PII (phone numbers, emails, tokens) in application logs. Write an immutable `audit_logs` record for every state-changing Admin/Staff action.

---

## 6. Testing & Verification Rules

- **Mandatory Coverage:** Every new backend module/endpoint requires `pytest` unit and integration tests. Every frontend page/flow requires Vitest/component or E2E verification.
- **Honest Reporting:** Report exact commands run, exact test counts, and any skipped or mocked tests.

---

## 7. Dependency, Git & Change Management

- **Dependencies:** Pin versions in `requirements.txt` / `pyproject.toml` and `package-lock.json`. Do not add unapproved heavy libraries.
- **Git Rules:** Never commit `.env`, `node_modules/`, `__pycache__/`, or uploaded media files. Never push or force-push without explicit approval.
- **Documentation & Memory Updates:** At the end of every authorized phase, update `TASK.md` (statuses) and `MEMORY.md` (completed work, decisions, next step) before reporting completion.
