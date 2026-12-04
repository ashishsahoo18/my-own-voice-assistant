# OLIVER 3.0 — Stage 2.1A.8B: Runtime Configuration & SEC-09 Security Correction Report

**Report Date:** 2026-12-04  
**Stage:** Phase 2.1 → Stage 2.1A.8B — Runtime Configuration & SEC-09 Security Correction  
**Branch:** `main`  
**HEAD:** `c9e87f575c9d7a7a640ca450a2933469f42629a3`  
**Target Database:** `oliver_db` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Runtime Identity:** `oliver_app_user`  
**Migration Identity:** `oliver_migrator` (`001_initial_schema`)

---

## OVERALL VERDICT: **PASS**

Both authorized corrections (`BLOCKER-01` and `SEC-09`) completed and verified cleanly without modifying source code, ORM models, migrations, passwords, `MIGRATION_DATABASE_URL`, SQLite databases, backups, or Git state. FastAPI server startup and runtime endpoint verification were intentionally **not** performed in this stage.

---

## 1. Exact Files Modified & Created

| Path | Action | Git Status | Notes |
|---|---|---|---|
| `backend/.env` | **MODIFIED** (Line 20 `DATABASE_URL` only) | Git-ignored (`.gitignore:2:.env`) | Updated `DATABASE_URL` from SQLite to `postgresql+psycopg` (`oliver_app_user` @ `127.0.0.1:5432/oliver_db`) via SQLAlchemy `URL.create()` |
| `docs/OLIVER_3_PHASE_2_1A8B_RUNTIME_CONFIGURATION_SEC09_CORRECTION_REPORT.md` | **CREATED** | Untracked report | This implementation and verification report |

**Zero tracked source, test, migration, script, or unrelated configuration files were modified.**

---

## 2. Pre-Change Inspection Findings

Directly inspected `backend/.env` (redacted), `backend/.env.example`, `backend/app/core/config.py`, `backend/app/core/database.py`, `backend/alembic/env.py`, and `backend/tests/conftest.py`:

1. `POSTGRES_APP_PASSWORD` present (`len=43`, `sha256_prefix=1d9f7b7dd4`).
2. `MIGRATION_DATABASE_URL` configured for `oliver_migrator` (`postgresql+psycopg`, `127.0.0.1:5432/oliver_db`, `pw_len=43`, `sha256_prefix=6b329042b2`).
3. `DATABASE_URL` previously resolved to SQLite (`driver=sqlite`, `db=./backend/oliver_dev.db`).
4. `backend/app/core/database.py:24-36` configures PostgreSQL pooling (`pool_size=5, max_overflow=10, pool_timeout=30, pool_recycle=1800, connect_args={"connect_timeout": 10}`) for `postgresql+psycopg`.
5. `backend/tests/conftest.py:169-212` sets `os.environ["DATABASE_URL"]` (default `sqlite:///:memory:`) and `os.environ["ENVIRONMENT"] = "development"` prior to importing `backend.app.core.config`.

---

## 3. Correction A — Redacted Before/After `DATABASE_URL` Configuration

Updated strictly line 20 (`DATABASE_URL=...`) of `backend/.env` (`65` lines preserved) using `sqlalchemy.engine.URL.create(drivername="postgresql+psycopg", username="oliver_app_user", password=POSTGRES_APP_PASSWORD, host="127.0.0.1", port=5432, database="oliver_db").render_as_string(hide_password=False)`.

| Setting | Before | After | Unchanged Proof |
|---|---|---|---|
| `DATABASE_URL` | `driver=sqlite`, `db=./backend/oliver_dev.db`, `pw_len=0` | `driver=postgresql+psycopg`, `user=oliver_app_user`, `host=127.0.0.1`, `port=5432`, `db=oliver_db`, `pw_len=43`, `pw_sha256_prefix=1d9f7b7dd4` | Matches `POSTGRES_APP_PASSWORD` |
| `MIGRATION_DATABASE_URL` | `driver=postgresql+psycopg`, `user=oliver_migrator`, `127.0.0.1:5432/oliver_db`, `pw_len=43` | Identical (`sha256_prefix=6b329042b2`) | Unmodified |
| `POSTGRES_APP_PASSWORD` | Present (`len=43`, `line_sha256_prefix=9ad3240b3f`) | Identical (`line_sha256_prefix=9ad3240b3f`) | Unmodified |
| `POSTGRES_MIGRATOR_PASSWORD` | Present (`len=43`, `line_sha256_prefix=8cf2f4f620`) | Identical (`line_sha256_prefix=8cf2f4f620`) | Unmodified |

### Runtime Engine & Read-Only Connection Check (No FastAPI Launched)
Verified by importing `backend.app.core.config.settings` and `backend.app.core.database.engine` (without importing `backend.app.main` or starting `uvicorn`):
- `settings.DATABASE_URL`: `driver=postgresql+psycopg`, `user=oliver_app_user`, `host=127.0.0.1`, `port=5432`, `db=oliver_db`, `pw_len=43`.
- `engine.url` / `_dialect`: `driver=postgresql+psycopg`, `user=oliver_app_user`, `host=127.0.0.1`, `port=5432`, `db=oliver_db`, `dialect=postgresql`.
- Live `engine.connect()` read-only verification: `current_database() = oliver_db`, `current_user = oliver_app_user`, `inet_server_port() = 5432`, `SELECT version_num FROM public.alembic_version` → `001_initial_schema`.

---

## 4. Correction B — `SEC-09` Privilege Correction & Verification

Executed on `oliver_db` via `docker --context desktop-linux exec oliver_postgres psql -v ON_ERROR_STOP=1 -U postgres -d oliver_db`:

- **Pre-execution identity & ownership verified:** `current_database() = oliver_db`, `current_user = postgres`; all `6` `public` tables (`alembic_version`, `conversations`, `devices`, `messages`, `refresh_tokens`, `users`) owned by `oliver_migrator` (unchanged).
- **Exact SQL executed:**
  ```sql
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE
  ON TABLE public.alembic_version
  FROM oliver_app_user;

  GRANT SELECT
  ON TABLE public.alembic_version
  TO oliver_app_user;
  ```
- **Command output:** `REVOKE`, `GRANT` (`exit code 0`).

### `public.alembic_version` Privilege Verification (`has_table_privilege` for `oliver_app_user`)

| Privilege | Expected | Actual Observed | Status |
|---|---|---|---|
| `SELECT` | `true` | `t` (`true`) | ✅ PASS |
| `INSERT` | `false` | `f` (`false`) | ✅ PASS |
| `UPDATE` | `false` | `f` (`false`) | ✅ PASS |
| `DELETE` | `false` | `f` (`false`) | ✅ PASS |
| `TRUNCATE` | `false` | `f` (`false`) | ✅ PASS |

### Application-Table Privilege Verification (`information_schema.role_table_grants` for `oliver_app_user`)

| Table | Observed Privileges | Status |
|---|---|---|
| `alembic_version` | `SELECT` | ✅ PASS (`SELECT` only) |
| `users` | `DELETE, INSERT, SELECT, UPDATE` | ✅ PASS |
| `conversations` | `DELETE, INSERT, SELECT, UPDATE` | ✅ PASS |
| `messages` | `DELETE, INSERT, SELECT, UPDATE` | ✅ PASS |
| `refresh_tokens` | `DELETE, INSERT, SELECT, UPDATE` | ✅ PASS |
| `devices` | `DELETE, INSERT, SELECT, UPDATE` | ✅ PASS |

---

## 5. Test Isolation Verification

Inspected `backend/tests/conftest.py` (`lines 169-239`):
- Before importing `backend.app.core.config`, `conftest.py` resolves `_current_test_db = os.environ.get("DATABASE_URL", "sqlite:///:memory:")`, validates `_test_mode == "category_a"` (lines 176–182), and sets `os.environ["DATABASE_URL"] = _current_test_db` and `os.environ["ENVIRONMENT"] = "development"` (lines 211–212).
- Because OS environment variables override `backend/.env` in Pydantic `BaseSettings`, Category A tests running with `OLIVER_TEST_MODE=category_a` and `DATABASE_URL=sqlite:///:memory:` (or unset `DATABASE_URL` in shell) remain isolated from the new PostgreSQL `DATABASE_URL` in `backend/.env`.
- **Tests executed:** None (FastAPI / `TestClient` execution intentionally omitted per Stage 2.1A.8B boundaries).

---

## 6. Database, SQLite, Backup & Docker Preservation Evidence

| Resource | Observed State | Status |
|---|---|---|
| Docker container `oliver_postgres` | `44f1d071a3d4`, `postgres:16.8`, `Up 8 minutes (healthy)`, `127.0.0.1:5432->5432/tcp` | ✅ INTACT |
| Docker volume `oliver_postgres_data` | Mounted at `/var/lib/postgresql/data` | ✅ INTACT |
| `oliver_db` | Revision `001_initial_schema`, `6` tables (`users`, `conversations`, `messages`, `refresh_tokens`, `devices`, `alembic_version`), `oliver_migrator` ownership | ✅ VERIFIED |
| `oliver_test` | `0` public tables (unmigrated) | ✅ UNTOUCHED |
| `oliver_restore_verify` | `0` public tables | ✅ UNTOUCHED |
| `database/oliver.db` | `192,512` bytes, `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes, `07-11-2026 18:12:44` | ✅ UNTOUCHED |
| `backend/backups/oliver_db_backup_20261125T211747Z.dump` | `2,530` bytes, `25-11-2026 16:17:47` | ✅ INTACT |
| `backend/backups/oliver_db_backup_20261202T210747Z.dump` | `2,530` bytes, `02-12-2026 16:07:47` | ✅ INTACT |

---

## 7. Git Status

- **Branch:** `main`
- **HEAD:** `c9e87f575c9d7a7a640ca450a2933469f42629a3`
- **`git check-ignore -v backend/.env`:** `.gitignore:2:.env backend/.env` (remains ignored)
- **`git diff --check`:** exited `0`
- **Tracked modified files:** `0`
- **Untracked files (post-report):** `docs/OLIVER_3_PHASE_2_1A8B_RUNTIME_CONFIGURATION_SEC09_CORRECTION_REPORT.md`
- **No `git add`, commit, or push executed.**

---

## 8. Limitations & Next Authorized Stage

- **FastAPI startup & runtime integration not executed:** Intentionally deferred per Stage 2.1A.8B boundaries.
- **SQLite fallback in `backend/app/core/config.py:31-34`:** Intentionally preserved untouched per Stage 2.1A.8B boundaries.
- **Note on future migrations:** Because `ALTER DEFAULT PRIVILEGES FOR ROLE oliver_migrator` grants `arwd` on new tables to `oliver_app_user`, future `alembic upgrade` revisions will not recreate `alembic_version` (it already exists with `SELECT`-only grants for `oliver_app_user`).
- **Recommended next authorized stage:** **Stage 2.1A.8C** — Live FastAPI PostgreSQL startup verification (`_verify_startup_schema()` PostgreSQL branch, `/api/health`, read-only `get_db()` session check, and Category A in-memory test re-run).

---

*End of Stage 2.1A.8B Runtime Configuration & SEC-09 Security Correction Report — awaiting authorization before Stage 2.1A.8C.*
