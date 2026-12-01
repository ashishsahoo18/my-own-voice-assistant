# OLIVER 3.0 — Stage 2.1A.7 Initial Alembic Migration Readiness Audit

**Audit Type:** STRICTLY READ-ONLY READINESS AUDIT  
**Stage:** Phase 2.1 → Stage 2.1A.7 — Initial Alembic Migration Readiness  
**Date:** 2026-11-30  
**Branch:** `main`  
**HEAD Commit:** `7633fb5f35a9d60d66636fd448a11c5491ad0d00` (`Stage 2.1A.6: Final backup and recovery closeout reports`)  
**Verdict:** **CONDITIONAL PASS — BLOCKERS REMAIN**

---

## 1. Audit Scope and Authorization Boundary

This audit was conducted strictly **READ-ONLY** prior to any Alembic migration execution against `oliver_db`. No `alembic upgrade`, DDL/DML, role modification, backup/restore, Docker restart, package installation, or Git commit/staging was performed.

---

## 2. Repository and Git Findings

| Check | Observed Result | Assessment |
|:---|:---|:---:|
| Active branch | `main` | ✅ PASS |
| HEAD commit | `7633fb5f35a9d60d66636fd448a11c5491ad0d00` (`Stage 2.1A.6: Final backup and recovery closeout reports`) | ✅ PASS |
| Working tree (pre-report) | Clean (`git status --short` empty; `git diff --check` exited `0`) | ✅ PASS |
| Tracked Alembic files | `backend/alembic/env.py`, `script.py.mako`, `versions/.gitkeep`, `versions/001_initial_schema.py` | ✅ PASS |
| Stage 2.1A.6 artifacts present | Closeout audit (`7633fb5`), isolated restore report (`7633fb5`), runbook (`fed0b63`), live backup validation (`e97b5f1`) | ✅ PASS |
| Secrets staged/committed | None | ✅ PASS |

---

## 3. Migration-to-ORM Consistency Findings

Inspected `backend/alembic/versions/001_initial_schema.py` (138 lines), `backend/alembic/env.py` (91 lines), `backend/alembic.ini` (50 lines), `backend/app/core/database.py` (61 lines), `backend/requirements.txt` (12 lines), and all ORM models in `backend/app/models/` (`user.py`, `conversation.py`, `device.py`, `token.py`, `__init__.py`).

- **Revision metadata:** `revision = "001_initial_schema"`, `down_revision = None`, `branch_labels = None`, `depends_on = None`.
- **Single Alembic head:** `ScriptDirectory('backend/alembic').get_heads()` = `['001_initial_schema']`, `get_bases()` = `['001_initial_schema']`.
- **ORM parity across all 5 tables:**

| Table | ORM File | Columns, Types, Nullability, PK, FKs (`ondelete="CASCADE"`), Indexes & Uniqueness | `downgrade()` Symmetry |
|:---|:---|:---|:---:|
| `users` | `user.py` | `id` (String(36), PK, `ix_users_id`), `email` (String(255), `ix_users_email` unique), `hashed_password`, `full_name`, `preferences` (Text), `is_active` (Boolean), `created_at`/`updated_at` (DateTime tz) | ✅ Exact match |
| `conversations` | `conversation.py` | `id`, `user_id` (FK `users.id` CASCADE, `ix_conversations_user_id`), `title`, `created_at`/`updated_at` | ✅ Exact match |
| `refresh_tokens` | `token.py` | `id`, `user_id` (FK `users.id` CASCADE), `token_hash` (String(64), `ix_refresh_tokens_token_hash` unique), `expires_at`, `revoked`, `created_at` | ✅ Exact match |
| `devices` | `device.py` | `id`, `user_id` (FK `users.id` CASCADE), `device_name`, `device_type`, `platform`, `client_version`, `registered_at`, `last_active_at` | ✅ Exact match |
| `messages` | `conversation.py` | `id`, `conversation_id` (FK `conversations.id` CASCADE), `user_id` (FK `users.id` CASCADE), `role`, `content` (Text), `latency_ms` (Float nullable), `created_at` | ✅ Exact match |

- **No unintended server defaults or destructive operations** exist in `001_initial_schema.py`.

---

## 4. PostgreSQL Runtime Findings (Directly Verified)

- **Active Docker context:** `default` (`ServerVersion=29.9.3 OSType=linux`).
- **Container:** `oliver_postgres` (`44f1d071a3d4`, `postgres:16.8`), `Up 23 minutes (healthy)`, `127.0.0.1:5432->5432/tcp`.
- **Volume:** `oliver_postgres_data` (`local` driver), mounted `rw=true` at `/var/lib/postgresql/data`.
- **PostgreSQL version:** `PostgreSQL 16.8 (Debian 16.8-1.pgdg120+1) ... 64-bit`.
- **Databases & table counts:**
  - `oliver_db`: `7516 kB`, owner `oliver_migrator`, `0` public tables (no `alembic_version` table).
  - `oliver_test`: `7484 kB`, owner `oliver_migrator`, `0` public tables.
  - `oliver_restore_verify`: `7548 kB`, owner `oliver_migrator`, `0` public tables.

---

## 5. Migration Identity and Permission Findings

- **Live `oliver_migrator` privileges (verified on cluster):**
  - `rolsuper=f`, `rolcreatedb=f`, `rolcreaterole=f`, `rolreplication=f`, `rolbypassrls=f`, `rolconnlimit=2`, `rolcanlogin=t`.
  - Owns `oliver_db` and `public` schema in `oliver_db`; `migrator_usage=t`, `migrator_create=t`, `migrator_db_create=t` — **sufficient for `alembic upgrade head`**.
  - `oliver_app_user` (`connlimit=20`), `oliver_test_user` (`connlimit=10`), and `oliver_backup_user` (`connlimit=1`) retain their least-privilege boundaries.
- **Environment URL inspection (`backend/.env`, secrets redacted):**
  - `POSTGRES_MIGRATOR_PASSWORD` is present (`LEN: 43`).
  - `MIGRATION_DATABASE_URL` is **MISSING** from `backend/.env` (and unset in OS environment).
  - `DATABASE_URL` in `backend/.env` currently points to `sqlite://None:***@None:None/./backend/oliver_dev.db` (SQLite dev default).
- **Fail-closed behavior (`backend/alembic/env.py` lines 27–54):** `get_migration_url()` checks `OS env` then `backend/.env` for `MIGRATION_DATABASE_URL` and raises `RuntimeError: FATAL STARTUP BLOCKED: MIGRATION_DATABASE_URL is not configured` if missing — never falling back to `DATABASE_URL` or SQLite.

---

## 6. Backup and Restore Evidence

- **Backup archive:** `backend/backups/oliver_db_backup_20261125T211747Z.dump` exists (`2,530` bytes, `25-11-2026 16:17:47`).
- **Archive readability & backup validation:** Stage 2.1A.6 live backup report (`e97b5f1`) recorded all 3 `verify_backup.sh` levels passing.
- **Isolated database restoration:** Stage 2.1A.6 isolated restore report (`7633fb5`) recorded `pg_restore --exit-on-error` exiting `0` into `oliver_restore_verify` (separate from `oliver_db`).
- **Application-data recovery distinction:** `oliver_db` contained `0` application tables at backup time, so **application-data recovery has not been demonstrated** (only empty-schema backup/restore mechanics).

---

## 7. SQLite Preservation Findings

Verified metadata-only (`Get-Item`):

| Database File | Expected | Current Observed | Status |
|:---|:---|:---|:---:|
| `database/oliver.db` | `192,512` bytes; `07-11-2026 19:38:26` | `192,512` bytes; `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes; `07-11-2026 18:12:44` | `94,208` bytes; `07-11-2026 18:12:44` | ✅ UNTOUCHED |

---

## 8. Risks, Blockers, and Unresolved Conditions

1. **BLOCKER-01 (`MIGRATION_DATABASE_URL` Missing):** `MIGRATION_DATABASE_URL` is not configured in `backend/.env` or OS environment. Running `alembic upgrade head` will fail closed until `MIGRATION_DATABASE_URL="postgresql+psycopg://oliver_migrator:<password>@localhost:5432/oliver_db"` is configured.
2. **CONDITION-01 (`DATABASE_URL` Still Points to SQLite):** `backend/.env` still sets `DATABASE_URL` to `./backend/oliver_dev.db`. Update `DATABASE_URL` to `oliver_app_user` on PostgreSQL only when authorized to switch FastAPI runtime to PostgreSQL.
3. **INFO-01 (Pre-Migration Backup):** `oliver_db` is currently empty (`0` tables); after Stage 2.1A.7 migration, run a post-migration backup and isolated restore test to verify full schema/data recovery.

---

## 9. Evidence Classification

- **Directly Verified During This Audit:** Git state/commits, `001_initial_schema.py` vs ORM parity, `ScriptDirectory` single head, `backend/.env` key presence/redacted URLs, Docker `default` context, `oliver_postgres` health, `oliver_postgres_data` mount, live database inventory (`0` tables), `oliver_migrator` live privileges, backup file existence/size, SQLite metadata.
- **Supported by Previous Committed Reports:** Stage 2.1A.6 live `pg_dump` and 3-level `verify_backup.sh` results (`e97b5f1`), Stage 2.1A.6 isolated `pg_restore` into `oliver_restore_verify` (`7633fb5`).
- **Not Verified (Prohibited / Out of Scope):** `alembic upgrade head` execution, live FastAPI startup against migrated PostgreSQL, post-migration application-data backup/restore.

---

## 10. Final Verdict

### **CONDITIONAL PASS — BLOCKERS REMAIN**

All codebase, schema-parity, Docker, PostgreSQL role, backup, and SQLite preconditions are ready. However, **migration execution will fail closed** until `MIGRATION_DATABASE_URL` (using `oliver_migrator`) is configured in `backend/.env` or the execution environment.
