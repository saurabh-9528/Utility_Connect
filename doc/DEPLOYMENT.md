# Utility Connect — Deployment & Operations Runbook (`DEPLOYMENT.md`)

> **Scope:** Production packaging, rollout, backup/restore, and rollback procedures for Utility Connect.
> Do **not** enable `WHATSAPP_TRANSPORT=cloud` or `ALLOW_LIVE_WHATSAPP=true` without explicit authorization and verified Meta Cloud API credentials.

---

## 1. Architecture & Artifacts

| Artifact | Purpose |
|---|---|
| `backend/Dockerfile` | Multi-stage Python 3.12-slim build with non-root `appuser` (UID `10001`), `tesseract-ocr`, Uvicorn proxy-header support, and `/api/v1/health` check |
| `frontend/Dockerfile` | Multi-stage Node 22 build serving static Vite bundle via unprivileged `nginxinc/nginx-unprivileged:1.27-alpine` (port `8080`) |
| `frontend/nginx.spa.conf` | SPA fallback (`try_files $uri $uri/ /index.html`) + immutable asset caching |
| `deploy/nginx/default.conf` | Edge reverse proxy (`/api/` -> `backend:8000`, `/` -> `frontend:8080`), `client_max_body_size 6m`, forwarded headers, security headers, and TLS server block template |
| `docker-compose.prod.yml` | Production stack (`postgres`, `backend`, `frontend`, `nginx`) with isolated `backend_net` (`internal: true`) and `proxy_net` (`172.28.0.0/24`) |
| `.env.prod.example` | Environment variable template (copy to `.env.prod`, never commit `.env.prod`) |

---

## 2. Pre-Flight Checklist

1. **Create `.env.prod` from `.env.prod.example`** (never commit `.env.prod` to Git):
   ```bash
   cp .env.prod.example .env.prod
   chmod 600 .env.prod
   ```
2. **Generate cryptographic secrets**:
   ```bash
   # JWT_SECRET (>= 43 urlsafe chars or >= 64 hex chars)
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   # POSTGRES_PASSWORD
   python3 -c "import secrets; print(secrets.token_urlsafe(24))"
   ```
3. **Verify security & transport settings in `.env.prod`**:
   - `APP_ENV=production`
   - `CORS_ORIGINS` set to explicit origin(s), e.g. `https://utility-connect.example.com` (never `*`)
   - `COOKIE_SECURE=true` when serving over HTTPS (`false` only for local HTTP-only smoke tests)
   - `FORWARDED_ALLOW_IPS=172.28.0.0/24,127.0.0.1` (restricts `X-Forwarded-For` / `X-Forwarded-Proto` trust strictly to `proxy_net` Nginx)
   - `WHATSAPP_TRANSPORT=mock` and `ALLOW_LIVE_WHATSAPP=false` (unless live Meta Cloud API is explicitly authorized)
4. **TLS Certificates (Production HTTPS)**:
   - Place `fullchain.pem` and `privkey.pem` in `./deploy/nginx/certs/` (`chmod 600 privkey.pem`).
   - Uncomment the `443` port & `./deploy/nginx/certs` volume in `docker-compose.prod.yml` and the HTTPS `server` block in `deploy/nginx/default.conf`.
5. **Validate Compose & Nginx configuration**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml config -q
   docker run --rm -v "$(pwd)/deploy/nginx/default.conf:/etc/nginx/conf.d/default.conf:ro" nginx:1.27-alpine nginx -t
   ```

---

## 3. Initial Bring-Up & Database Migrations

1. **Build images and start PostgreSQL first**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml build
   docker compose --env-file .env.prod -f docker-compose.prod.yml up -d postgres
   ```
2. **Run Alembic migrations to `head`**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml run --rm backend alembic upgrade head
   ```
3. **Bootstrap the initial Admin account** (interactive CLI):
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml run --rm backend python -m app.modules.auth.seed
   ```
4. **Start the remaining services**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml up -d
   ```
5. **Smoke-check health endpoints**:
   ```bash
   curl -fsS http://127.0.0.1/nginx-health
   curl -fsS http://127.0.0.1/api/v1/health
   ```

---

## 4. Zero / Low-Downtime Rollout Procedure

1. **Take a pre-upgrade backup** (Section 5) before applying any schema change.
2. **Pull/build new images**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml build backend frontend
   ```
3. **Apply backward-compatible Alembic migrations**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml run --rm backend alembic upgrade head
   ```
4. **Recreate application containers**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --no-deps backend frontend
   docker compose --env-file .env.prod -f docker-compose.prod.yml up -d --no-deps nginx
   ```
5. **Verify health & logs**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml ps
   docker compose --env-file .env.prod -f docker-compose.prod.yml logs --tail=100 backend nginx
   ```

---

## 5. Backup & Restore Procedures

### 5.1 PostgreSQL Logical Backup (`pg_dump`)
Run on a schedule (e.g., daily cron) and store backups off-host with restricted permissions (`chmod 600`):
```bash
BACKUP_DIR=/var/backups/utility-connect
TS=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "${BACKUP_DIR}"

docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T postgres \
  pg_dump -U "${POSTGRES_USER:-utility_connect}" -Fc "${POSTGRES_DB:-utility_connect}" \
  > "${BACKUP_DIR}/db_${TS}.dump"
chmod 600 "${BACKUP_DIR}/db_${TS}.dump"
```

### 5.2 Quarantined Media Volume Backup (`media_data`)
```bash
docker run --rm \
  -v utility-connect-prod_media_data:/data:ro \
  -v "${BACKUP_DIR}:/backup" \
  alpine:3.20 tar -czf "/backup/media_${TS}.tar.gz" -C /data .
chmod 600 "${BACKUP_DIR}/media_${TS}.tar.gz"
```

### 5.3 Restore Procedure (Database + Media)
1. **Stop application writes** (`backend` and `nginx`):
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml stop nginx backend
   ```
2. **Restore PostgreSQL dump** (into a clean target database):
   ```bash
   cat "${BACKUP_DIR}/db_${TS}.dump" | docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T postgres \
     pg_restore -U "${POSTGRES_USER:-utility_connect}" -d "${POSTGRES_DB:-utility_connect}" --clean --if-exists --no-owner
   ```
3. **Restore `media_data` volume**:
   ```bash
   docker run --rm \
     -v utility-connect-prod_media_data:/data \
     -v "${BACKUP_DIR}:/backup:ro" \
     alpine:3.20 sh -c "rm -rf /data/* && tar -xzf /backup/media_${TS}.tar.gz -C /data"
   ```
4. **Restart services and verify health**:
   ```bash
   docker compose --env-file .env.prod -f docker-compose.prod.yml up -d backend frontend nginx
   curl -fsS http://127.0.0.1/api/v1/health
   ```

---

## 6. Incident Rollback

1. **Application-only rollback (no destructive schema change):**
   - Check out or tag the previous known-good image/commit, rebuild `backend`/`frontend`, and run `up -d --no-deps backend frontend`.
2. **Schema + application rollback:**
   - Stop `nginx` and `backend` first to prevent mixed-version writes.
   - Either run `alembic downgrade <target_revision>` (only if the downgrade is non-destructive and verified) **or** restore the pre-upgrade `pg_dump` backup per Section 5.3.
   - Start the previous application image and verify `/api/v1/health` and login/readiness flows.
3. **JWT Signing Secret Rotation Emergency:**
   - Set `JWT_SECRET` to the new secret and `JWT_SECRET_PREVIOUS` to the retiring secret during the 15-minute access-token overlap window; remove `JWT_SECRET_PREVIOUS` once all prior access tokens have expired.
