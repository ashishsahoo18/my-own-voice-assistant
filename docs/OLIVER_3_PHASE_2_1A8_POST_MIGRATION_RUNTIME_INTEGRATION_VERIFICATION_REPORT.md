# OLIVER 3.0 — Stage 2.1A.8: Post-Migration Runtime Integration Verification Report

**Report date:** 2026-12-03  
**Stage:** Phase 2.1 → Stage 2.1A.8 — Post-Migration Runtime Integration Verification (Strictly Read-Only)  
**Branch:** `main`  
**HEAD:** `8438b6c73a13c26034f5800747b9766bb8b56bf7`  
**PostgreSQL target:** `oliver_db` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Expected runtime role:** `oliver_app_user`  
**Expected Alembic revision:** `001_initial_schema`

---

## OVERALL VERDICT: **BLOCKED**

**Summary:** FastAPI application runtime integration with PostgreSQL `oliver_db` is currently **BLOCKED** by configuration (`BLOCKER-01`): `backend/.env` still sets `DATABASE_URL` to SQLite (`./backend/oliver_dev.db`), and `Settings.DATABASE_URL` silently defaults to SQLite when unset. Under the current configuration, starting the FastAPI backend in `development` mode would target SQLite (`oliver_dev.db`) and execute `Base.metadata.create_all(bind=engine)`, triggering the Section 4 and Section 9 stop conditions. Consequently, FastAPI server startup was intentionally **not** executed.

At the same time, direct read-only PostgreSQL runtime verification confirms that the **PostgreSQL side is ready**: `oliver_db` is at Alembic revision `001_initial_schema` with all five application tables, `oliver_app_user` authenticates cleanly, has read/write DML privileges and schema `USAGE` without `CREATE` or elevated role attributes, and can open a SQLAlchemy `Session`, execute `SELECT` queries against `alembic_version` and all five tables, and close cleanly.

---

## 1. Exact Commands Executed and Exit Codes

All temporary scratch scripts used for safe redacted inspection were deleted after execution.

| # | Command / Operation | Sandbox Mode | Exit Code | Purpose |
|---|---|---|---|---|
| 1 | `Get-ChildItem "backend" -Recurse -Depth 2 -Name` | Standard | `0` | Inventory backend structure, routers, configs, tests |
| 2 | `python ...\inspect_runtime_cfg.py; Test-Path ".env"` | Standard | `0` | Inspect redacted `backend/.env` keys and resolved `Settings()` / `engine` |
| 3 | `python ...\inspect_root_env.py` | Standard | `0` | Inspect redacted root `.env` keys (confirm no `DATABASE_URL` override) |
| 4 | `python ...\verify_pg_runtime.py` | Bypass (`127.0.0.1:5432`) | `1` | Verified `oliver_app_user` identity, `alembic_version`, table ownership, `SELECT` counts on all 6 tables, role attributes, privileges, columns, constraints, indexes, and `SESSION_CLOSED_CLEANLY: True`; exited `1` at final `pg_database_size('oliver_test')` query with `InsufficientPrivilege: permission denied for database oliver_test` (proving `oliver_app_user` cannot inspect `oliver_test`) |
| 5 | `docker --context desktop-linux ps ...; inspect ...; psql ... oliver_test ...; psql ... oliver_restore_verify ...` | Bypass (Docker) | `0` | Verified `oliver_postgres` healthy, `oliver_postgres_data` attached, `oliver_test` (`0` tables), `oliver_restore_verify` (`0` tables) |
| 6 | `docker --context desktop-linux exec oliver_postgres psql ... pg_database ...; sequences ...; alembic_version ...` | Bypass (Docker) | `0` | Verified database sizes/owners, `0` sequences in `oliver_db`, and `alembic_version = 001_initial_schema` |
| 7 | `$env:OLIVER_TEST_MODE="category_a"; $env:DATABASE_URL="sqlite:///:memory:"; python -m pytest backend/tests -v` | Standard (killed after 59s stall) | Cancelled | Stalled in `test_register_success` inside sandboxed Windows `anyio`/`TestClient` loopback socket setup |
| 8 | `$env:OLIVER_TEST_MODE="category_a"; $env:DATABASE_URL="sqlite:///:memory:"; python -m pytest backend/tests -v` | Bypass (loopback `TestClient`) | `0` | Executed all 14 isolated Category A unit tests on `sqlite:///:memory:`: `14 passed, 1 warning in 6.23s` |
| 9 | `Get-Item ...; Get-ChildItem "backend/backups"; git branch/rev-parse/diff --check/status` | Standard | `0` | Verified SQLite baselines, backup archives, and clean Git state |

---

## 2. Repository Configuration & Runtime Database URL Findings

Directly inspected `backend/app/core/config.py`, `backend/app/core/database.py`, `backend/app/main.py`, `backend/app/routers/health.py`, `backend/app/core/logging.py`, `backend/app/core/dependencies.py`, `backend/alembic/env.py`, `backend/.env` (redacted), and root `.env` (redacted):

1. **SQLAlchemy Engine Construction & URL Source (`config.py`, `database.py`):**
   - `Settings` (`backend/app/core/config.py:15-61`) loads environment files in order `(BACKEND_DIR / ".env", BACKEND_DIR.parent / ".env")` (`lines 54-58`). OS environment variables take precedence over `.env` files.
   - `Settings.DATABASE_URL` (`lines 31-34`) defaults to `f"sqlite:///{BACKEND_DIR / 'oliver_dev.db'}"`.
   - `backend/app/core/database.py:14-36` parses `settings.DATABASE_URL` via `make_url()`, extracts `_dialect = _db_url.get_dialect().name`, applies `connect_args={"check_same_thread": False}` + `PRAGMA foreign_keys=ON` listener for `sqlite`, or `pool_size=5, max_overflow=10, pool_timeout=30, pool_recycle=1800, connect_args={"connect_timeout": 10}` for `postgresql`, and constructs `engine = create_engine(settings.DATABASE_URL, **_engine_kwargs)`.
2. **Normal Application Runtime Identity Check (`oliver_app_user`):**
   - **FAIL / BLOCKER:** Currently `backend/.env` sets `DATABASE_URL` to `driver=sqlite`, `db=./backend/oliver_dev.db` (`pw_len=0`), and root `.env` does not set `DATABASE_URL`.
   - Therefore, live `settings.DATABASE_URL` resolves to `sqlite:///./backend/oliver_dev.db` (`engine.dialect.name == "sqlite"`), **NOT** `oliver_app_user` on PostgreSQL `oliver_db`.
   - Note: `backend/.env` already stores `POSTGRES_APP_PASSWORD` (`len=43`), `POSTGRES_HOST=127.0.0.1`, `POSTGRES_PORT=5432`, `POSTGRES_DB=oliver_db`, which will enable building `DATABASE_URL` for `oliver_app_user` when separately authorized.
3. **Alembic Independence (`backend/alembic/env.py`):**
   - **PASS:** `get_migration_url()` (`backend/alembic/env.py:27-54`) reads `MIGRATION_DATABASE_URL` strictly from `os.environ` or `backend/.env` (`dotenv_values`) and raises `RuntimeError("FATAL STARTUP BLOCKED: MIGRATION_DATABASE_URL is not configured...")` if missing. It never falls back to `DATABASE_URL` or SQLite.
   - In `backend/.env`, `MIGRATION_DATABASE_URL` resolves to `driver=postgresql+psycopg`, `user=oliver_migrator`, `host=127.0.0.1`, `port=5432`, `db=oliver_db`, `pw_len=43`.
4. **Risk of Accidentally Using SQLite Instead of PostgreSQL:**
   - **YES — HIGH RISK IN `development` MODE:**
     - `backend/.env` currently points `DATABASE_URL` directly to `./backend/oliver_dev.db`.
     - Even if `DATABASE_URL` were accidentally omitted, `Settings.DATABASE_URL` (`config.py:31-34`) silently falls back to `sqlite:///{BACKEND_DIR / 'oliver_dev.db'}`.
     - `_verify_startup_schema()` (`main.py:40-58`) accepts SQLite and invokes `Base.metadata.create_all(bind=engine)` whenever `settings.ENVIRONMENT == "development"` and the path matches `AUTHORIZED_DEV_DB` (`backend/oliver_dev.db`) or `:memory:`.
     - In non-development environments (e.g., `ENVIRONMENT != "development"`), `_verify_startup_schema()` (`main.py:60-67`) blocks SQLite and fails closed.
5. **Session Factory & `get_db()` (`backend/app/core/database.py`):**
   - **PASS:** `SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)` (`line 46`). `get_db()` (`lines 54-60`) yields a `Session` and guarantees `db.close()` in a `finally:` block.
6. **FastAPI Startup and Shutdown Hooks (`backend/app/main.py`):**
   - `lifespan(app: FastAPI)` (`lines 145-153`) runs `_verify_startup_schema()` before `yield` (startup) and logs shutdown after `yield`. No other startup/shutdown hooks exist.
7. **Startup Schema Creation / Writes (`_verify_startup_schema()`, `main.py:36-143`):**
   - **SQLite (`dialect_name == "sqlite"`):** Runs `Base.metadata.create_all(bind=engine)` in `development` mode (`lines 55-58`) against `backend/oliver_dev.db` — **this is a schema-creating/file-touching startup operation under the current `.env`**.
   - **PostgreSQL (`dialect_name in ("postgresql", "postgresql+psycopg")`):** Read-only check only (`lines 69-137`). Compares `ScriptDirectory(str(BACKEND_DIR / "alembic")).get_heads()` (`['001_initial_schema']`) against `MigrationContext.configure(conn).get_current_heads()`. Does **not** call `create_all()`, run Alembic migrations, seed data, or perform writes.
8. **Fail-Safe Behavior When PostgreSQL Is Unavailable:**
   - **Startup (`main.py:101-110`):** Catches `sqlalchemy.exc.OperationalError`, logs only `type(e).__name__` (explicitly omitting `str(e)` to avoid credential leaks), and raises `RuntimeError`.
   - **Health endpoint (`backend/app/routers/health.py:21-26`):** `health_check()` catches `Exception as exc` around `db.execute(text("SELECT 1"))` and returns `database=f"unhealthy ({type(exc).__name__})"`, `status="degraded"`.
9. **Credential Exposure Assessment in Errors & Logs:**
   - `main.py:101-110` and `health.py:24-25` explicitly avoid logging/returning raw exception messages (`str(e)`) on DB connectivity errors, and `engine` uses `echo=False`.
   - `backend/app/core/logging.py:11-48` configures `SensitiveDataFilter` to mask `password=`, `token=`, `secret=`, `bearer `, `refresh_token=`, and sensitive dict keys.
   - *(Observation for future hardening: `SensitiveDataFilter` regexes match `key=value` patterns rather than RFC-3986 URI `user:password@host` strings, so future unhandled SQLAlchemy errors in debug traces should continue to avoid logging raw exception text.)*

---

## 3. PostgreSQL Runtime Identity, Permissions & Schema Verification

Executed strictly **read-only** against `oliver_db` using an in-memory SQLAlchemy `URL.create()` connection as `oliver_app_user` (`127.0.0.1:5432`) and read-only `psql` metadata queries:

### Identity & Server State (`oliver_app_user` → `oliver_db`)

| Check | Live Observed Result | Status |
|---|---|---|
| `current_database()` | `oliver_db` | ✅ PASS |
| `current_user` / `session_user` | `oliver_app_user` / `oliver_app_user` | ✅ PASS |
| Server port | `5432` | ✅ PASS |
| PostgreSQL version | `PostgreSQL 16.8 (Debian 16.8-1.pgdg120+1) on x86_64-pc-linux-gnu` | ✅ PASS |
| `SELECT version_num FROM public.alembic_version` | `001_initial_schema` (`1` row) | ✅ PASS |
| `oliver_app_user` role flags | `rolsuper=False, rolcreatedb=False, rolcreaterole=False, rolreplication=False, rolbypassrls=False, rolcanlogin=True, rolconnlimit=20` | ✅ PASS |
| Database privileges on `oliver_db` | `CONNECT=True, CREATE=False, TEMP=False` | ✅ PASS |
| Database privilege on `oliver_test` | `CONNECT=False` (and `pg_database_size('oliver_test')` failed with `InsufficientPrivilege`) | ✅ PASS |
| Schema `public` privileges | `USAGE=True, CREATE=False` | ✅ PASS |

### Table Ownership, Row Counts & `oliver_app_user` Privileges

| Table | Owner (`pg_tables`) | Row Count (`SELECT` as `oliver_app_user`) | `oliver_app_user` Privileges |
|---|---|---|---|
| `users` | `oliver_migrator` | `0` | `SELECT, INSERT, UPDATE, DELETE` |
| `conversations` | `oliver_migrator` | `0` | `SELECT, INSERT, UPDATE, DELETE` |
| `messages` | `oliver_migrator` | `0` | `SELECT, INSERT, UPDATE, DELETE` |
| `refresh_tokens` | `oliver_migrator` | `0` | `SELECT, INSERT, UPDATE, DELETE` |
| `devices` | `oliver_migrator` | `0` | `SELECT, INSERT, UPDATE, DELETE` |
| `alembic_version` | `oliver_migrator` | `1` (`001_initial_schema`) | `SELECT, INSERT, UPDATE, DELETE` *(see limitation note)* |

- *(Minor hardening note: Because `init_postgres.sh` set `ALTER DEFAULT PRIVILEGES FOR ROLE oliver_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO oliver_app_user`, `oliver_app_user` also received `INSERT, UPDATE, DELETE` on `alembic_version` alongside `SELECT`. Runtime startup only needs `SELECT` on `alembic_version`. Permissions were NOT altered during this read-only audit.)*
- Public schema sequence count (`information_schema.sequences`): `0` (all PKs are `character varying(36)`).

### Column, Constraint & Index Inventory (`oliver_db`)

- **Columns verified:** `users` (`8` cols), `conversations` (`5` cols), `refresh_tokens` (`6` cols), `devices` (`8` cols), `messages` (`7` cols, `latency_ms` nullable `double precision`), `alembic_version` (`1` col `version_num varchar(32)`). All server `column_default = None`.
- **Primary Keys (`6`):** `users_pkey (id)`, `conversations_pkey (id)`, `devices_pkey (id)`, `messages_pkey (id)`, `refresh_tokens_pkey (id)`, `alembic_version_pkc (version_num)`.
- **Foreign Keys (`5`, all `ON DELETE CASCADE`):**
  - `conversations_user_id_fkey`: `user_id -> users(id) ON DELETE CASCADE`
  - `devices_user_id_fkey`: `user_id -> users(id) ON DELETE CASCADE`
  - `refresh_tokens_user_id_fkey`: `user_id -> users(id) ON DELETE CASCADE`
  - `messages_conversation_id_fkey`: `conversation_id -> conversations(id) ON DELETE CASCADE`
  - `messages_user_id_fkey`: `user_id -> users(id) ON DELETE CASCADE`
- **Indexes (`18` total — `6` PK unique + `12` migration-defined btree indexes):**
  - Unique non-PK indexes: `ix_users_email` (`users.email`), `ix_refresh_tokens_token_hash` (`refresh_tokens.token_hash`).
  - Non-unique indexes: `ix_users_id`, `ix_conversations_id`, `ix_conversations_user_id`, `ix_devices_id`, `ix_devices_user_id`, `ix_messages_id`, `ix_messages_conversation_id`, `ix_messages_user_id`, `ix_refresh_tokens_id`, `ix_refresh_tokens_user_id`.

---

## 4. Application Startup & Session Verification

- **FastAPI Backend Startup (`uvicorn`):** **NOT EXECUTED (STOP CONDITION TRIGGERED).**  
  Per Section 4 (*"Only if Section 2 confirms that application startup is safe..."*) and Section 9 Stop Conditions, launching the FastAPI server under the current `backend/.env` was blocked because:
  1. `settings.DATABASE_URL` currently resolves to `sqlite:///./backend/oliver_dev.db` instead of PostgreSQL `oliver_db` as `oliver_app_user`.
  2. In `development` mode with SQLite, `lifespan` → `_verify_startup_schema()` executes `Base.metadata.create_all(bind=engine)` on `backend/oliver_dev.db`.
- **Isolated Read-Only SQLAlchemy `Session` Verification against `oliver_db`:**  
  Constructed an isolated `create_engine` + `sessionmaker` in memory using `oliver_app_user` credentials (`pool_pre_ping=True, connect_args={"connect_timeout": 10}`), opened a session, verified `current_database()='oliver_db'`, `current_user='oliver_app_user'`, executed read-only `SELECT` queries against `alembic_version` and all 5 application tables, and closed the session cleanly in `finally: db.close()` (`SESSION_CLOSED_CLEANLY: True`). Zero writes, zero DDL, zero persistent state changes.

---

## 5. Test Verification

Inspected all 4 test modules (`backend/tests/test_auth.py`, `test_endpoints.py`, `test_isolation.py`, `test_tokens.py`) and `backend/tests/conftest.py`. All 14 tests use `conftest.py`'s pre-import isolation guard (`OLIVER_TEST_MODE=category_a`, `DATABASE_URL=sqlite:///:memory:`), `test_engine` (`sqlite:///:memory:` + `StaticPool`), and `MockAIProvider`.

- **Tests Executed (Category A — Isolated SQLite In-Memory):**
  - Command: `$env:OLIVER_TEST_MODE="category_a"; $env:DATABASE_URL="sqlite:///:memory:"; python -m pytest backend/tests -v`
  - Exit code: `0`
  - Result: **`14 passed, 1 warning in 6.23s`** (`0 failed`, `0 skipped` in Category A):
    - `test_auth.py` (`7/7` passed)
    - `test_endpoints.py` (`3/3` passed)
    - `test_isolation.py` (`1/1` passed)
    - `test_tokens.py` (`3/3` passed)
  - Note: Sandboxed execution stalled during `test_register_success` due to Windows sandbox blocking `TestClient`/`anyio` internal loopback sockets; re-executed outside sandbox (`BypassSandbox: true`) against `sqlite:///:memory:` only, with zero touches to `oliver_dev.db`, `oliver.db`, `oliver_db`, or `oliver_test`.
- **Tests Skipped / Not Executed:**
  - **Category B PostgreSQL integration tests (`OLIVER_TEST_MODE=category_b` against `oliver_test`):** Intentionally **NOT executed** per Section 5 (*"Do not point tests at `oliver_db`. Do not migrate or modify `oliver_test`."*).

---

## 6. Database, SQLite, Backup, Docker & Git Preservation Checks

### PostgreSQL Databases & Docker State

| Resource | Observed State | Status |
|---|---|---|
| Docker container `oliver_postgres` | `44f1d071a3d4`, `postgres:16.8`, `Up 16 hours (healthy)`, `127.0.0.1:5432->5432/tcp` | ✅ INTACT |
| Docker volume `oliver_postgres_data` | Mounted at `/var/lib/postgresql/data` | ✅ INTACT |
| `oliver_db` | `7,967,203` bytes, owner `oliver_migrator`, revision `001_initial_schema`, `6` tables (`0` app rows) | ✅ UNCHANGED |
| `oliver_test` | `7,664,099` bytes, owner `oliver_migrator`, `0` public tables (unmigrated) | ✅ UNCHANGED |
| `oliver_restore_verify` | `7,729,635` bytes, owner `oliver_migrator`, `0` public tables | ✅ UNCHANGED |

### SQLite Databases & Backup Archives

| File | Baseline Size | Current Size | LastWriteTime | Status |
|---|---|---|---|---|
| `database/oliver.db` | `192,512` bytes | `192,512` bytes | `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes | `94,208` bytes | `07-11-2026 18:12:44` | ✅ UNTOUCHED |
| `backend/backups/oliver_db_backup_20261125T211747Z.dump` | `2,530` bytes | `2,530` bytes | `25-11-2026 16:17:47` | ✅ INTACT |
| `backend/backups/oliver_db_backup_20261202T210747Z.dump` | `2,530` bytes | `2,530` bytes | `02-12-2026 16:07:47` | ✅ INTACT |

### Git State

- **Branch:** `main`
- **HEAD:** `8438b6c73a13c26034f5800747b9766bb8b56bf7`
- **`git diff --check`:** exited `0`
- **Tracked modified files:** None (`0`)
- **Untracked files (post-report):** `docs/OLIVER_3_PHASE_2_1A8_POST_MIGRATION_RUNTIME_INTEGRATION_VERIFICATION_REPORT.md` (this report)
- **No staging, commits, or pushes performed.**

---

## 7. Blockers, Limitations & Recommended Next Stage

### Blockers
1. **`BLOCKER-01` — Runtime `DATABASE_URL` Still Targets SQLite (`backend/.env`):**  
   `backend/.env` still sets `DATABASE_URL="sqlite:///./backend/oliver_dev.db"`, preventing the FastAPI backend from connecting to PostgreSQL `oliver_db` as `oliver_app_user` and causing `_verify_startup_schema()` to invoke `Base.metadata.create_all()` on `oliver_dev.db`.
2. **`BLOCKER-02` — Live FastAPI Startup Against PostgreSQL Not Yet Executed:**  
   Because `BLOCKER-01` triggered Section 4 & Section 9 stop conditions, live `uvicorn` / `TestClient` startup against `oliver_db` via `_verify_startup_schema()` (`PostgreSQL` branch) and `/api/health` remains unexecuted.

### Non-Blocking Findings / Hardening Notes
1. **Silent SQLite Default (`backend/app/core/config.py:31-34`):** `Settings.DATABASE_URL` defaults to `sqlite:///.../oliver_dev.db` if `DATABASE_URL` is omitted from `.env` and OS environment. Consider whether production/PostgreSQL environments should require `DATABASE_URL` explicitly or restrict SQLite fallback.
2. **`alembic_version` DML Grants for `oliver_app_user`:** Due to `ALTER DEFAULT PRIVILEGES FOR ROLE oliver_migrator`, `oliver_app_user` holds `SELECT, INSERT, UPDATE, DELETE` on `alembic_version` rather than `SELECT`-only. Consider revoking `INSERT, UPDATE, DELETE` on `public.alembic_version` from `oliver_app_user` if strict separation of migration state is desired.
3. **Category B Tests (`oliver_test`):** Category B PostgreSQL integration tests were not run in this read-only stage (`oliver_test` remains unmigrated).

### Evidence Classification
- **Directly Observed in Stage 2.1A.8:** All code/config inspections (`config.py`, `database.py`, `main.py`, `health.py`, `logging.py`, `dependencies.py`, `alembic/env.py`, `init_postgres.sh`, `conftest.py`, all 4 test files), redacted `.env` and root `.env` key inspections, live `oliver_app_user` SQLAlchemy session + `SELECT` queries + privilege/schema catalog queries on `oliver_db`, Docker container/volume/database checks, `14/14` Category A pytest execution, SQLite/backup file metadata, and Git status.
- **Referenced Baseline Claims:** SQLite baseline file sizes (`192,512` and `94,208` bytes) and Stage 2.1A.7C pre-migration backup context.

### Recommended Next Stage (Requires Separate Authorization)
Authorize a targeted runtime-switch stage (**Stage 2.1A.8A / Runtime Environment Cutover**) to:
1. Update `DATABASE_URL` in `backend/.env` (Git-ignored) to `postgresql+psycopg://oliver_app_user:<POSTGRES_APP_PASSWORD>@127.0.0.1:5432/oliver_db` (URL-safe via `URL.create()`).
2. *(Optional, if authorized)* Restrict `oliver_app_user` on `alembic_version` to `SELECT` only and/or harden SQLite default fallback.
3. Re-run live FastAPI startup (`_verify_startup_schema()` PostgreSQL branch) and read-only `/api/health` verification confirming `oliver_app_user` → `oliver_db` (`001_initial_schema`).

---

*End of Stage 2.1A.8 Post-Migration Runtime Integration Verification Report — Read-only verification complete; awaiting authorization.*
