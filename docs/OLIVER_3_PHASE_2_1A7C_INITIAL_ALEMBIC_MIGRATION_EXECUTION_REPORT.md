# OLIVER 3.0 — Stage 2.1A.7C: Initial Alembic Migration Execution Report

**Report date:** 2026-12-02  
**Stage:** Phase 2.1 → Stage 2.1A.7C — Initial Alembic Migration Execution  
**Branch:** `main`  
**HEAD:** `dd5bc4dec1fdee133daec6d95b4955dddca3f4ae`  
**Target database:** `oliver_db` (PostgreSQL `16.8` in container `oliver_postgres`)  
**Migration identity:** `oliver_migrator`  
**Applied revision:** `001_initial_schema`

---

## VERDICT

> **PASS — INITIAL ALEMBIC MIGRATION EXECUTED AND VERIFIED**

All preflight checks, fresh pre-migration backup + 3-level verification, single-execution `alembic upgrade head`, post-migration schema/constraint/index/FK verification, database isolation checks, SQLite/backup preservation checks, and Git cleanliness checks passed with zero errors.

---

## 1. Authorization and Scope

Executed strictly within Stage 2.1A.7C authorization:
- Read-only inspection of Alembic configuration, migration script, ORM models, environment configuration (redacted), and backup scripts.
- Live Docker and PostgreSQL preflight verification.
- Creation and 3-level verification of one fresh logical pre-migration backup of `oliver_db` using `backend/scripts/backup_postgres.sh` and `backend/scripts/verify_backup.sh`.
- Single execution of `python -m alembic -c backend/alembic.ini upgrade head` targeting `oliver_db` via `MIGRATION_DATABASE_URL`.
- Read-only post-migration schema, isolation, preservation, and Git checks.
- **Not executed (prohibited):** `alembic downgrade`, `alembic stamp`, `alembic revision`, migrations against `oliver_test` or `oliver_restore_verify`, SQLite modifications, role/permission modifications, application writes, or Git staging/commits.

---

## 2. Repository and Migration Inspection

Directly inspected prior to any database operation:
- `backend/alembic.ini`: `script_location = backend/alembic`, `prepend_sys_path = .`, `sqlalchemy.url` intentionally unset.
- `backend/alembic/env.py`: `get_migration_url()` resolves `MIGRATION_DATABASE_URL` strictly from OS environment or `backend/.env` and fails closed with `RuntimeError` if absent (never falls back to `DATABASE_URL` or SQLite).
- `backend/alembic/versions/001_initial_schema.py`: `revision = "001_initial_schema"`, `down_revision = None`, `branch_labels = None`, `depends_on = None`. Single file in `backend/alembic/versions/`.
- `backend/app/core/database.py` and ORM models (`backend/app/models/__init__.py`, `user.py`, `conversation.py`, `device.py`, `token.py`):
  - Exact 5 intended tables represented: `users`, `conversations`, `messages`, `refresh_tokens`, `devices`.
- `backend/.env` (parsed without exposing secrets):
  - `MIGRATION_DATABASE_URL`: scheme `postgresql+psycopg`, user `oliver_migrator`, host `127.0.0.1`, port `5432`, db `oliver_db`, password length `43`.
  - `DATABASE_URL`: scheme `sqlite` (unchanged).
  - `POSTGRES_BACKUP_PASSWORD`: present, length `21` (`>= 16`).
- `ScriptDirectory`: heads = `['001_initial_schema']`, revisions = `['001_initial_schema']` (single head, no branches).
- `backend/scripts/backup_postgres.sh` and `backend/scripts/verify_backup.sh`: intact and unmodified.

---

## 3. Live Preflight Results

Verified immediately before backup and migration:

| Check | Observed Value | Status |
|---|---|---|
| Working Docker context | `desktop-linux` (`Server: 29.9.3`) | ✅ PASS |
| Container `oliver_postgres` | `44f1d071a3d4`, `postgres:16.8`, `Up 15 seconds (healthy)`, `127.0.0.1:5432->5432/tcp` | ✅ PASS |
| Persistent volume | `oliver_postgres_data -> /var/lib/postgresql/data` | ✅ PASS |
| PostgreSQL version | `PostgreSQL 16.8 (Debian 16.8-1.pgdg120+1)` | ✅ PASS |
| `current_database()` / `current_user` / port | `oliver_db` / `oliver_migrator` / `5432` | ✅ PASS |
| Pre-migration `oliver_db` objects | `0` tables, `0` sequences, `0` indexes, `alembic_version_exists=False` | ✅ PASS |
| Databases present (all owner `oliver_migrator`) | `oliver_db` (`7,696,867` B), `oliver_restore_verify` (`7,569,935` B), `oliver_test` (`7,504,399` B) | ✅ PASS |
| `oliver_migrator` role attributes | `super=False, createdb=False, createrole=False, repl=False, bypassrls=False, login=True, connlimit=2` | ✅ PASS |
| `oliver_migrator` privileges on `oliver_db` | `db_connect=True, db_create=True, schema_usage=True, schema_create=True` | ✅ PASS |

---

## 4. Fresh Pre-Migration Backup Creation & Verification Evidence

Because `pg_dump` and `pg_restore` are not installed natively on the Windows host `PATH` (matching Stage 2.1A.6 runbook §2.2), `backend/scripts/backup_postgres.sh` and `backend/scripts/verify_backup.sh` were executed inside the `oliver_postgres` container (`pg_dump` / `pg_restore` `16.8`), passing `POSTGRES_BACKUP_PASSWORD` via process environment inheritance (`docker exec -e POSTGRES_BACKUP_PASSWORD`) without printing or embedding credentials in CLI arguments, and then copied to `backend/backups/` on the host.

- **Backup script:** `backend/scripts/backup_postgres.sh` (exit code `0`)
- **Backup role:** `oliver_backup_user` on `127.0.0.1:5432` (`oliver_db`, `--format=custom --compress=9 --no-password`)
- **New archive filename:** `oliver_db_backup_20261202T210747Z.dump`
- **Host path:** `backend/backups/oliver_db_backup_20261202T210747Z.dump`
- **Archive size:** `2,530` bytes
- **Verification script:** `backend/scripts/verify_backup.sh` (exit code `0`)
  - **Level 1 (Existence & size):** PASS — `2,530` bytes (`>= 100` bytes).
  - **Level 2 (`pg_restore --list`):** PASS — exit `0`, `4` TOC entries readable.
  - **Level 3 (Magic bytes):** PASS — `5047444d50` (`PGDMP`), valid PostgreSQL custom-format archive header.
- **Prior archive preserved:** `backend/backups/oliver_db_backup_20261125T211747Z.dump` (`2,530` bytes) untouched.

*(Note: Per `verify_backup.sh`, Levels 1–3 confirm archive readability and structural integrity; restore execution was intentionally not run in this stage.)*

---

## 5. Exact Migration Command and Exit Code

- **Working directory:** `c:\Users\ASHISH\OneDrive\Desktop\Documents\my own voice assistant` (required by `script_location = backend/alembic` and `prepend_sys_path = .` in `backend/alembic.ini`)
- **Environment mechanism:** `backend/alembic/env.py` → `get_migration_url()` reading `MIGRATION_DATABASE_URL` directly from `backend/.env` via `python-dotenv` (`oliver_migrator` → `127.0.0.1:5432/oliver_db`)
- **Command executed (exactly once):**
  ```powershell
  python -m alembic -c backend/alembic.ini upgrade head
  ```
- **Exit code:** `0` (`ALEMBIC_EXIT:0`)
- **Captured Alembic output (`alembic 1.20.1`):**
  ```text
  INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
  INFO  [alembic.runtime.migration] Will assume transactional DDL.
  INFO  [alembic.runtime.migration] Running upgrade  -> 001_initial_schema, Initial PostgreSQL schema for OLIVER 3.0 Central Backend.
  ```
- **Warnings / errors:** None.

---

## 6. Applied Alembic Revision

Verified via both Alembic CLI and direct SQL query on `oliver_db`:
- `python -m alembic -c backend/alembic.ini current` → `001_initial_schema (head)`
- `SELECT version_num FROM public.alembic_version;` → `['001_initial_schema']` (`1` row)

---

## 7. Five-Table Inventory

Verified via `information_schema.tables WHERE table_schema = 'public'`:

| Table | Type | Row Count | Expected | Status |
|---|---|---|---|---|
| `users` | `BASE TABLE` | `0` | Application table 1/5 | ✅ PRESENT |
| `conversations` | `BASE TABLE` | `0` | Application table 2/5 | ✅ PRESENT |
| `messages` | `BASE TABLE` | `0` | Application table 3/5 | ✅ PRESENT |
| `refresh_tokens` | `BASE TABLE` | `0` | Application table 4/5 | ✅ PRESENT |
| `devices` | `BASE TABLE` | `0` | Application table 5/5 | ✅ PRESENT |
| `alembic_version` | `BASE TABLE` | `1` (`001_initial_schema`) | Alembic version table | ✅ PRESENT |

No unexpected tables exist. `information_schema.sequences` count = `0` (all primary keys are `character varying(36)` string UUIDs, matching ORM definitions).

---

## 8. Column, Constraint, Index, and Foreign-Key Verification

Inspected directly via `information_schema.columns`, `pg_constraint`, `pg_indexes`, and `information_schema.role_table_grants`:

### Columns & PostgreSQL Types (all server `column_default = None`, matching ORM Python-side defaults & `001_initial_schema.py`)

- **`users` (8 columns):** `id` (`varchar(36)` NOT NULL), `email` (`varchar(255)` NOT NULL), `hashed_password` (`varchar(255)` NOT NULL), `full_name` (`varchar(255)` NOT NULL), `preferences` (`text` NOT NULL), `is_active` (`boolean` NOT NULL), `created_at` (`timestamptz` NOT NULL), `updated_at` (`timestamptz` NOT NULL).
- **`conversations` (5 columns):** `id` (`varchar(36)` NOT NULL), `user_id` (`varchar(36)` NOT NULL), `title` (`varchar(255)` NOT NULL), `created_at` (`timestamptz` NOT NULL), `updated_at` (`timestamptz` NOT NULL).
- **`refresh_tokens` (6 columns):** `id` (`varchar(36)` NOT NULL), `user_id` (`varchar(36)` NOT NULL), `token_hash` (`varchar(64)` NOT NULL), `expires_at` (`timestamptz` NOT NULL), `revoked` (`boolean` NOT NULL), `created_at` (`timestamptz` NOT NULL).
- **`devices` (8 columns):** `id` (`varchar(36)` NOT NULL), `user_id` (`varchar(36)` NOT NULL), `device_name` (`varchar(255)` NOT NULL), `device_type` (`varchar(50)` NOT NULL), `platform` (`varchar(50)` NOT NULL), `client_version` (`varchar(50)` NOT NULL), `registered_at` (`timestamptz` NOT NULL), `last_active_at` (`timestamptz` NOT NULL).
- **`messages` (7 columns):** `id` (`varchar(36)` NOT NULL), `conversation_id` (`varchar(36)` NOT NULL), `user_id` (`varchar(36)` NOT NULL), `role` (`varchar(50)` NOT NULL), `content` (`text` NOT NULL), `latency_ms` (`double precision` **NULLABLE**), `created_at` (`timestamptz` NOT NULL).
- **`alembic_version` (1 column):** `version_num` (`varchar(32)` NOT NULL).

### Primary Keys & Foreign Keys (`pg_constraint`)

| Table | Primary Key | Foreign Keys & Delete Behavior | Status |
|---|---|---|---|
| `users` | `users_pkey (id)` | — | ✅ MATCH |
| `conversations` | `conversations_pkey (id)` | `conversations_user_id_fkey (user_id -> users.id) ON DELETE CASCADE` | ✅ MATCH |
| `refresh_tokens` | `refresh_tokens_pkey (id)` | `refresh_tokens_user_id_fkey (user_id -> users.id) ON DELETE CASCADE` | ✅ MATCH |
| `devices` | `devices_pkey (id)` | `devices_user_id_fkey (user_id -> users.id) ON DELETE CASCADE` | ✅ MATCH |
| `messages` | `messages_pkey (id)` | `messages_conversation_id_fkey (conversation_id -> conversations.id) ON DELETE CASCADE`; `messages_user_id_fkey (user_id -> users.id) ON DELETE CASCADE` | ✅ MATCH |
| `alembic_version` | `alembic_version_pkc (version_num)` | — | ✅ MATCH |

### Indexes (`pg_indexes` — 18 total: 6 PK unique indexes + 12 migration-defined indexes)

- **`users`:** `users_pkey` (UNIQUE), `ix_users_id` (btree), `ix_users_email` (**UNIQUE** btree).
- **`conversations`:** `conversations_pkey` (UNIQUE), `ix_conversations_id` (btree), `ix_conversations_user_id` (btree).
- **`refresh_tokens`:** `refresh_tokens_pkey` (UNIQUE), `ix_refresh_tokens_id` (btree), `ix_refresh_tokens_user_id` (btree), `ix_refresh_tokens_token_hash` (**UNIQUE** btree).
- **`devices`:** `devices_pkey` (UNIQUE), `ix_devices_id` (btree), `ix_devices_user_id` (btree).
- **`messages`:** `messages_pkey` (UNIQUE), `ix_messages_id` (btree), `ix_messages_conversation_id` (btree), `ix_messages_user_id` (btree).
- **`alembic_version`:** `alembic_version_pkc` (UNIQUE).

### Role Grant Boundaries Observed (No Changes Made)

- `oliver_app_user`: holds `SELECT, INSERT, UPDATE, DELETE` (`24` grants across the `6` tables) automatically inherited via existing `ALTER DEFAULT PRIVILEGES FOR ROLE oliver_migrator`; no DDL/ownership/TRUNCATE grants, and no application writes were executed.
- `oliver_backup_user`: holds `SELECT` on all `6` tables automatically inherited via existing `ALTER DEFAULT PRIVILEGES FOR ROLE oliver_migrator`.

---

## 9. Database Isolation Results

| Resource | Verification | Status |
|---|---|---|
| `oliver_test` | `SELECT count(*) FROM information_schema.tables WHERE table_schema='public';` → `0` (unmigrated) | ✅ ISOLATED |
| `oliver_restore_verify` | `SELECT count(*) FROM information_schema.tables WHERE table_schema='public';` → `0` (untouched) | ✅ ISOLATED |
| `oliver_postgres` container | `44f1d071a3d4`, `postgres:16.8`, `Up 13 minutes (healthy)`, `127.0.0.1:5432->5432/tcp` | ✅ HEALTHY |
| `oliver_postgres_data` volume | Attached to `/var/lib/postgresql/data` | ✅ INTACT |

---

## 10. SQLite and Backup Preservation

### SQLite Databases

| File | Baseline Size | Actual Size | LastWriteTime | Status |
|---|---|---|---|---|
| `database/oliver.db` | `192,512` bytes | `192,512` bytes | `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes | `94,208` bytes | `07-11-2026 18:12:44` | ✅ UNTOUCHED |

### PostgreSQL Backups (`backend/backups/`)

| File | Size | LastWriteTime | Status |
|---|---|---|---|
| `oliver_db_backup_20261125T211747Z.dump` | `2,530` bytes | `25-11-2026 16:17:47` | ✅ INTACT (pre-existing) |
| `oliver_db_backup_20261202T210747Z.dump` | `2,530` bytes | `02-12-2026 16:07:47` | ✅ INTACT (fresh pre-migration) |

---

## 11. Git Status

- **Branch:** `main`
- **HEAD:** `dd5bc4dec1fdee133daec6d95b4955dddca3f4ae`
- **`git diff --check`:** exited `0`
- **Ignore checks (`git check-ignore -v`):**
  - `backend/.env` → `.gitignore:2:.env`
  - `backend/backups/oliver_db_backup_20261202T210747Z.dump` → `.gitignore:29:backups/`
- **Created files in this stage:**
  - `backend/backups/oliver_db_backup_20261202T210747Z.dump` (Git-ignored archive)
  - `docs/OLIVER_3_PHASE_2_1A7C_INITIAL_ALEMBIC_MIGRATION_EXECUTION_REPORT.md` (untracked report; not staged/committed)
- **Modified tracked files:** None.
- **No `git add`, commit, or push executed.**

---

## 12. Warnings, Errors, and Unresolved Issues

- **Migration errors:** None.
- **Host toolchain note:** `pg_dump` and `pg_restore` are not on the Windows host `PATH`; backup and verification scripts were executed inside `oliver_postgres` (`postgres:16.8`) using the documented container workflow, matching Stage 2.1A.6.
- **Post-migration backup & runtime switchover (out of scope for Stage 2.1A.7C):** A post-migration backup + isolated restore check and switching `DATABASE_URL` from SQLite to `oliver_app_user` on PostgreSQL remain separate authorized stages.

---

## 13. Evidence Classification

- **Direct Live Verification Executed in Stage 2.1A.7C:**
  - Static inspection of `backend/alembic.ini`, `backend/alembic/env.py`, `001_initial_schema.py`, all 5 ORM models, `database.py`, backup/verify scripts, and redacted `backend/.env` metadata.
  - Live `docker --context desktop-linux` container health, volume mount, and `psql` isolation queries on `oliver_test`, `oliver_restore_verify`, and `oliver_backup_user` grants.
  - Live preflight SQL queries on `oliver_db` (`0` tables, `oliver_migrator` attributes/privileges).
  - Live execution of `backup_postgres.sh` (exit `0`) and `verify_backup.sh` (exit `0`, all 3 levels).
  - Live single execution of `python -m alembic -c backend/alembic.ini upgrade head` (exit `0`) and `alembic current`.
  - Live post-migration inspection of `alembic_version`, all 5 tables, all columns, PKs, FKs (`ON DELETE CASCADE`), indexes, sequences (`0`), and row counts.
  - Live metadata inspection of `database/oliver.db`, `backend/oliver_dev.db`, both `.dump` archives, and Git status.
- **Earlier Report-Based Context Referenced Only for Baseline Comparison:**
  - Stage 2.1A.6 container-execution workflow (`docs/OLIVER_3_PHASE_2_1A6_LIVE_BACKUP_RUNTIME_VALIDATION_REPORT.md` & runbook) and SQLite baseline sizes.

---

*End of Stage 2.1A.7C Initial Alembic Migration Execution Report — `alembic upgrade head` succeeded and verified.*
