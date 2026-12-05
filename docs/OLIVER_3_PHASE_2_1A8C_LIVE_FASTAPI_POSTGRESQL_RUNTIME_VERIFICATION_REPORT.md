# OLIVER 3.0 — Stage 2.1A.8C: Live FastAPI PostgreSQL Runtime Verification Report

**Report Date:** 2026-12-05  
**Stage:** Phase 2.1 → Stage 2.1A.8C — Live FastAPI PostgreSQL Runtime Verification (Read-Only)  
**Branch:** `main`  
**HEAD:** `8df635f488ec95a3a01f42e06f4256685f8c43f5`  
**Target Database:** `oliver_db` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Runtime Identity:** `oliver_app_user`  
**Applied Alembic Revision:** `001_initial_schema`

---

## OVERALL VERDICT: **PASS**

The OLIVER 3.0 FastAPI backend (`uvicorn backend.app.main:app`) started cleanly against PostgreSQL `oliver_db` as `oliver_app_user`, verified Alembic revision `001_initial_schema` during startup without executing `create_all()`, migrations, seeding, or persistent writes, served read-only `GET /api/health` (`200 OK`, `database="connected"`) and `GET /` (`200 OK`) with zero secret exposure, verified `get_db()` SQLAlchemy session checkout/cleanup, and shut down cleanly while preserving all databases, backups, SQLite files, and Git state.

---

## 1. Exact Commands Executed and Exit Codes

All temporary scratch scripts used for redacted inspection and probing were deleted after execution.

| # | Command / Operation | Sandbox Mode | Exit Code | Purpose |
|---|---|---|---|---|
| 1 | `python ...\preflight_8c.py` | Standard | `0` | Verified redacted `backend/.env`, `Settings()`, and SQLAlchemy `engine` (`QueuePool`, `postgresql+psycopg`, `oliver_app_user`) |
| 2 | `docker desktop start; docker --context desktop-linux ps ...` | Bypass (Docker) | `0` | Started host Docker Desktop engine (`oliver_postgres` `Up`, then confirmed `healthy` 50s later) |
| 3 | `python ...\verify_ro_8c.py` | Bypass (`127.0.0.1:5432`) | `0` | Verified live `oliver_app_user` identity, `alembic_version`, 6 tables, `SEC-09`, and 5-table DML grants |
| 4 | `python ...\run_fastapi_probe_8c.py` (`python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`) | Bypass (`127.0.0.1:5432` & `:8000`) | Driver `0` (Uvicorn terminated `1` on Windows `TerminateProcess()`) | Started live FastAPI server, verified startup schema-head check, probed `GET /api/health` & `GET /`, confirmed alive, verified zero secrets in logs/responses, terminated server |
| 5 | `python ...\verify_session_8c.py` | Bypass (`127.0.0.1:5432`) | `0` | Exercised `backend.app.core.database.get_db()` read-only `SELECT` queries & verified `QueuePool` checkout `1 -> 0` cleanup |
| 6 | `docker --context desktop-linux ps / inspect / psql ...; Get-NetTCPConnection -LocalPort 8000` | Bypass (Docker) | `1` (expected: `Get-NetTCPConnection` returns `1` when port `8000` has no active listener; all `docker`/`psql` checks exited `0`) | Confirmed `oliver_postgres` healthy post-shutdown, `oliver_postgres_data` attached, `oliver_db`/`oliver_test`/`oliver_restore_verify` preserved, and port `8000` closed |
| 7 | `Get-Item ...; Get-ChildItem "backend/backups"; git branch / rev-parse / diff --check / status` | Standard | `0` | Confirmed SQLite baselines, backup archives, and clean Git working tree |

---

## 2. Preflight & Redacted Runtime Configuration Findings

Directly verified prior to launching FastAPI:

1. **`backend/.env` (unmodified, redacted):**
   - `DATABASE_URL`: `driver=postgresql+psycopg`, `user=oliver_app_user`, `host=127.0.0.1`, `port=5432`, `db=oliver_db`, `pw_len=43`.
   - `MIGRATION_DATABASE_URL`: `driver=postgresql+psycopg`, `user=oliver_migrator`, `host=127.0.0.1`, `port=5432`, `db=oliver_db`, `pw_len=43`.
   - `POSTGRES_APP_PASSWORD` (`len=43`) and `POSTGRES_MIGRATOR_PASSWORD` (`len=43`) both present.
2. **`backend/app/core/config.py` (`Settings()`):**
   - Resolves `ENVIRONMENT=development`, `HOST=127.0.0.1`, `PORT=8000`, `DATABASE_URL` → `postgresql+psycopg`, `oliver_app_user`, `127.0.0.1:5432`, `oliver_db`.
3. **`backend/app/core/database.py`:**
   - Constructs `engine` with `dialect=postgresql`, `driver=postgresql+psycopg`, `user=oliver_app_user`, `pool=QueuePool` (`pool_size=5, max_overflow=10, pool_timeout=30, pool_recycle=1800, connect_args={"connect_timeout": 10}`).
   - `get_db()` (`lines 54-60`) yields `SessionLocal()` and closes it in `finally: db.close()`.
4. **`backend/app/main.py` (`lifespan()` → `_verify_startup_schema()`):**
   - For PostgreSQL (`lines 69-137`), reads `ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()`, connects read-only to read `MigrationContext.configure(conn).get_current_heads()`, verifies exact revision match (`001_initial_schema`), and executes **no** `create_all()`, migrations, seeding, or writes.
5. **`backend/app/routers/health.py`:**
   - `GET /api/health` runs read-only `db.execute(text("SELECT 1"))` and `ai_provider.check_health()` (`Ollama` `GET /api/tags`), performing zero database writes.
6. **PostgreSQL container preflight:**
   - `oliver_postgres` (`44f1d071a3d4`, `postgres:16.8`): `Up 50 seconds (healthy)`, `127.0.0.1:5432->5432/tcp`.

---

## 3. Read-Only PostgreSQL Identity & `SEC-09` Verification (`oliver_app_user`)

Executed directly through `backend.app.core.database.engine` (`oliver_app_user` → `oliver_db`):

| Check | Live Observed Result | Status |
|---|---|---|
| `current_database()` | `oliver_db` | ✅ PASS |
| `current_user` | `oliver_app_user` | ✅ PASS |
| Server port | `5432` | ✅ PASS |
| PostgreSQL version | `PostgreSQL 16.8 (Debian 16.8-1.pgdg120+1)` | ✅ PASS |
| `public.alembic_version` | `['001_initial_schema']` | ✅ PASS |
| `public` schema tables | `['alembic_version', 'conversations', 'devices', 'messages', 'refresh_tokens', 'users']` (`6` tables) | ✅ PASS |
| `SEC-09` (`public.alembic_version`) | `SELECT=True`, `INSERT=False`, `UPDATE=False`, `DELETE=False`, `TRUNCATE=False` | ✅ PASS |
| App table grants (`users`, `conversations`, `messages`, `refresh_tokens`, `devices`) | `DELETE, INSERT, SELECT, UPDATE` | ✅ PASS |

---

## 4. Live FastAPI Startup, Schema-Head & Shutdown Verification

- **Startup command:** `python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` (from repository root).
- **Captured startup & request logs (`SECRETS_IN_LOGS=0`):**
  ```text
  INFO:     Started server process [21856]
  INFO:     Waiting for application startup.
  2026-12-05 16:22:17 [INFO] oliver_backend (main.py:148): Verifying database schema readiness for OLIVER 3.0...
  2026-12-05 16:22:17 [INFO] oliver_backend (main.py:70): PostgreSQL backend detected. Verifying Alembic migration status...
  2026-12-05 16:22:18 [INFO] oliver_backend (main.py:136): Alembic migration head verified successfully: revision 001_initial_schema
  2026-12-05 16:22:18 [INFO] oliver_backend (main.py:150): OLIVER 3.0 Central Backend started successfully on 127.0.0.1:8000
  INFO:     Application startup complete.
  INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
  2026-12-05 16:22:19 [INFO] oliver_backend (main.py:185): HTTP GET /api/health - Status: 200 - Duration: 1327.45ms
  INFO:     127.0.0.1:49780 - "GET /api/health HTTP/1.1" 200 OK
  2026-12-05 16:22:19 [INFO] oliver_backend (main.py:185): HTTP GET / - Status: 200 - Duration: 60.09ms
  INFO:     127.0.0.1:49783 - "GET / HTTP/1.1" 200 OK
  ```
- **Assertions confirmed:**
  - PostgreSQL backend selected (no SQLite fallback).
  - Alembic migration head `001_initial_schema` verified at startup.
  - Zero `create_all()`, migrations, seeding, or persistent writes executed.
  - Process stayed alive after startup and probes (`ALIVE_AFTER_PROBES=True`).
  - FastAPI process terminated after verification (`UVICORN_EXIT_CODE=1` via Windows `TerminateProcess()`, port `8000` confirmed unbound afterward, `oliver_postgres` remained healthy).

---

## 5. Read-Only Health Endpoint Results (`SECRETS_IN_RESPONSES=0`)

| Endpoint | Method | HTTP Status | Response Body |
|---|---|---|---|
| `/api/health` | `GET` | `200` | `{'status': 'ok', 'version': '3.0.0', 'environment': 'development', 'database': 'connected', 'ollama_status': 'online', 'ollama_model': 'llama3.2:latest'}` |
| `/` | `GET` | `200` | `{'service': 'OLIVER 3.0 Central Backend', 'version': '3.0.0', 'status': 'online', 'docs': '/docs'}` |

No POST, PUT, PATCH, DELETE, authentication, registration, token, conversation, or device endpoints were invoked.

---

## 6. Runtime Database Session Lifecycle Verification (`get_db()`)

Exercised `backend.app.core.database.get_db()` directly against `oliver_db`:
- `SESSION_IDENTITY`: `db=oliver_db`, `user=oliver_app_user`, `port=5432`
- `SESSION_ALEMBIC_REV`: `001_initial_schema`
- `SESSION_TABLE_COUNTS`: `{'users': 0, 'conversations': 0, 'messages': 0, 'refresh_tokens': 0, 'devices': 0}`
- `POOL_CHECKEDOUT_WHILE_OPEN`: `1`
- `GET_DB_GENERATOR_EXHAUSTED`: `True` (triggered `finally: db.close()`)
- `POOL_CHECKEDOUT_AFTER_CLOSE`: `0`
- `IN_TRANSACTION_AFTER_CLOSE`: `False`

---

## 7. Checks Executed vs. Skipped

- **Executed:** Preflight config/engine/code inspection, `oliver_postgres` health check, read-only PostgreSQL identity/`SEC-09`/grant queries, live `uvicorn` startup + `GET /api/health` + `GET /` + shutdown, `get_db()` session lifecycle check, preservation & Git checks.
- **Skipped (by Stage 2.1A.8C safety rules):**
  - All mutating endpoints (`POST/PUT/PATCH/DELETE` auth, chat, device registration, welcome) and persistent write tests.
  - Category B PostgreSQL integration tests against `oliver_test` (`oliver_test` remains unmigrated).
  - Category A pytest suite (not requested in 2.1A.8C; previously verified `14/14` passing in Stage 2.1A.8).

---

## 8. Preservation & Git Verification

| Resource | Observed Post-Test State | Status |
|---|---|---|
| Docker container `oliver_postgres` | `44f1d071a3d4`, `postgres:16.8`, `Up 2 minutes (healthy)`, `127.0.0.1:5432->5432/tcp` | ✅ HEALTHY |
| Docker volume `oliver_postgres_data` | Mounted at `/var/lib/postgresql/data` | ✅ INTACT |
| `oliver_db` | Revision `001_initial_schema`, `6` tables (`0` application rows) | ✅ UNCHANGED |
| `oliver_test` | `0` public tables (unmigrated) | ✅ UNTOUCHED |
| `oliver_restore_verify` | `0` public tables | ✅ UNTOUCHED |
| `database/oliver.db` | `192,512` bytes, `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes, `07-11-2026 18:12:44` | ✅ UNTOUCHED |
| `backend/backups/oliver_db_backup_20261125T211747Z.dump` | `2,530` bytes, `25-11-2026 16:17:47` | ✅ INTACT |
| `backend/backups/oliver_db_backup_20261202T210747Z.dump` | `2,530` bytes, `02-12-2026 16:07:47` | ✅ INTACT |
| Git branch & HEAD | `main` @ `8df635f488ec95a3a01f42e06f4256685f8c43f5` | ✅ CLEAN |
| `git diff --check` | Exit `0` | ✅ CLEAN |
| Modified tracked files | `0` (`backend/.env` remains Git-ignored) | ✅ CLEAN |
| Untracked files (post-report) | `docs/OLIVER_3_PHASE_2_1A8C_LIVE_FASTAPI_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md` | ✅ EXPECTED |

---

## 9. Evidence Classification, Limitations & Next Stage

- **Directly Observed in Stage 2.1A.8C:** All config/engine inspections, `oliver_postgres` startup/health, live `oliver_app_user` SQLAlchemy queries, `SEC-09` privilege assertions, live `uvicorn` startup/logs/`/api/health`/`/` HTTP `200` responses, `get_db()` pool/session lifecycle cleanup, post-shutdown container/port/database checks, SQLite/backup metadata, and Git state.
- **Previous-Stage Claims Confirmed:** Stage 2.1A.7C (`001_initial_schema`), Stage 2.1A.8B (`DATABASE_URL` cutover to `oliver_app_user` + `SEC-09` `SELECT`-only on `alembic_version`) — all directly verified live.
- **Limitations:** Write/DML flows (`POST /api/auth/register`, chat persistence, token rotation) through FastAPI → PostgreSQL were intentionally not exercised under this read-only verification scope. Additionally, Windows `TerminateProcess()` exited `uvicorn` with code `1` rather than printing a `CTRL+C` shutdown hook line, though port `8000` closed immediately.
- **Recommended Next Stage (Requires Separate Authorization):**
  - **Stage 2.1A.9 / Category B Integration & Post-Migration Backup Verification:** Run Category B tests against `oliver_test` (migrated via `oliver_migrator` in test scope) and/or authorized end-to-end smoke + post-migration `pg_dump`/restore verification, plus optional cleanup of `oliver_restore_verify` and hardening of `Settings.DATABASE_URL` SQLite fallback.

---

*End of Stage 2.1A.8C Live FastAPI PostgreSQL Runtime Verification Report — Runtime verified; awaiting authorization.*
