# OLIVER 3.0 — Stage 2.1A.8A: Read-Only Schema & Security Discrepancy Audit

**Audit Date:** 2026-12-04  
**Stage:** Phase 2.1 → Stage 2.1A.8A — Read-Only Schema & Security Discrepancy Audit  
**Branch:** `main`  
**HEAD:** `f3b3b654b5b80a1d325c1985d08eedb19ad9063a`  
**Target Database:** `oliver_db` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Migration Revision:** `001_initial_schema`

---

## OVERALL VERDICT: **CONDITIONAL PASS**

**Executive Summary:**
1. **Zero Actual Schema Discrepancy:** Direct inspection of ORM models, `backend/alembic/versions/001_initial_schema.py`, Git history (`aff9566`..`HEAD`), Stage 2.1A.3 reports, and live `oliver_db` catalogs confirms **100% schema parity**. Live `oliver_db` legitimately contains **35 columns** (`34` application columns across 5 tables + `1` column in `alembic_version`) and **18 indexes** (`12` explicit `op.create_index()` indexes + `5` application PK indexes + `1` `alembic_version_pkc` PK index).
2. **28-vs-35 / 11-vs-18 Reconciliation:** Neither `"28 columns"` nor `"11 indexes"` appears anywhere in the Stage 2.1A.3 reports (`OLIVER_3_PHASE_2_1A3_IMPLEMENTATION_REPORT.md`, `OLIVER_3_PHASE_2_1A3_INITIAL_ALEMBIC_MIGRATION_READINESS_REPORT.md`); those Stage 2.1A.3 reports already document all `34` application columns and `12` explicit `ix_*` indexes. The figures `"28"` and `"11"` reflect an inaccurate secondary summary / counting convention mismatch (and `11` matches the `11` total `pg_constraint` rows: `6` PKs + `5` FKs), **not** a schema drift.
3. **Two Pre-Cutover Conditions Remain (Unrepaired per Read-Only Boundary):**
   - **Condition 1 (`SEC-09` Privilege Gap):** `oliver_app_user` currently holds `SELECT, INSERT, UPDATE, DELETE` on `public.alembic_version` (inherited via `oliver_migrator` default privileges) instead of `SELECT`-only as specified in Stage 2.1A.3 (`SEC-09`).
   - **Condition 2 (`BLOCKER-01` Runtime Config):** `backend/.env` `DATABASE_URL` still resolves to SQLite (`./backend/oliver_dev.db`) rather than `oliver_app_user` on PostgreSQL `oliver_db`.

---

## 1. Reconciliation of 28-vs-35 Columns and 11-vs-18 Indexes

### 1.1 Source & Git History Check
- `git log --oneline -- backend/alembic/versions/001_initial_schema.py backend/app/models/` shows commit `aff9566` (`Stage 2.1A.3: Initial Alembic migration for backend models`) and `c33e446` (`Oliver3.0 working`).
- `git diff aff9566 HEAD -- backend/alembic/versions/001_initial_schema.py backend/app/models/` returned **0 lines** (byte-identical since Stage 2.1A.3).
- Searching all files under `docs/*.md` for `"28 columns"`, `"11 indexes"`, or equivalent patterns returned **zero matches** in Stage 2.1A.3 documentation. Both Stage 2.1A.3 reports list every column and `ix_*` index per table totaling **`34` application columns** and **`12` explicit `ix_*` indexes**.

### 1.2 Live PostgreSQL Catalog Inventory (`oliver_db`, Direct `psql` Queries)

| Table | Live Columns | Migration/ORM Columns | Explicit `ix_*` Indexes | PK Backing Index (`*_pkey`/`_pkc`) | Total `pg_indexes` |
|---|---:|---:|---:|---:|---:|
| `users` | `8` | `8` | `2` (`ix_users_id`, `ix_users_email` UNIQUE) | `1` (`users_pkey`) | `3` |
| `conversations` | `5` | `5` | `2` (`ix_conversations_id`, `ix_conversations_user_id`) | `1` (`conversations_pkey`) | `3` |
| `refresh_tokens` | `6` | `6` | `3` (`ix_refresh_tokens_id`, `ix_refresh_tokens_user_id`, `ix_refresh_tokens_token_hash` UNIQUE) | `1` (`refresh_tokens_pkey`) | `4` |
| `devices` | `8` | `8` | `2` (`ix_devices_id`, `ix_devices_user_id`) | `1` (`devices_pkey`) | `3` |
| `messages` | `7` | `7` | `3` (`ix_messages_id`, `ix_messages_conversation_id`, `ix_messages_user_id`) | `1` (`messages_pkey`) | `4` |
| **App Subtotal (5 tables)** | **`34`** | **`34`** | **`12`** | **`5`** | **`17`** |
| `alembic_version` | `1` | *(Alembic metadata)* | `0` | `1` (`alembic_version_pkc`) | `1` |
| **Live `public` Schema Total** | **`35`** | **`34` + `1`** | **`12`** | **`6`** | **`18`** |

### 1.3 Precise Root Causes of the Reported Number Differences
- **28 vs 35 columns:** Caused by an inaccurate external summary / manual undercount (e.g., omitting `alembic_version`'s `1` column plus `6`–`7` columns of one table such as `refresh_tokens` or `messages`), **not** by any schema difference. Stage 2.1A.3 specifications, `001_initial_schema.py`, ORM models, and live `oliver_db` all agree on **`34` application columns + `1` `alembic_version` column = `35`**.
- **11 vs 18 indexes:** Caused by **counting convention differences plus a 1-index undercount**:
  1. `pg_indexes` counts **all** B-tree indexes in `public`, including the **`6` PostgreSQL primary-key backing unique indexes** (`users_pkey`, `conversations_pkey`, `refresh_tokens_pkey`, `devices_pkey`, `messages_pkey`, `alembic_version_pkc`), plus the **`12` explicit `op.create_index()` indexes** = **`18` total indexes**.
  2. Counting only explicit `op.create_index()` statements excludes the `6` PK indexes (`18 - 6 = 12`).
  3. The earlier figure `"11"` either undercounted the `12` explicit `op.create_index()` statements by 1, or conflated **`11` `pg_constraint` rows** (`6` primary-key `'p'` constraints + `5` foreign-key `'f'` constraints) with indexes.

---

## 2. Migration-to-ORM-to-Live-Schema Parity

Verified directly via `pg_constraint`, `pg_indexes`, `information_schema.columns`, `information_schema.sequences`, and `public.alembic_version`:

- **Alembic revision (`public.alembic_version`):** `001_initial_schema` (`1` row).
- **Sequences (`information_schema.sequences`):** `0` (all primary keys are `character varying(36)` string UUIDs matching `001_initial_schema.py` and ORM `Mapped[str]`).
- **Primary Keys (`6`, `contype = 'p'`):**
  - `users_pkey` (`id`)
  - `conversations_pkey` (`id`)
  - `refresh_tokens_pkey` (`id`)
  - `devices_pkey` (`id`)
  - `messages_pkey` (`id`)
  - `alembic_version_pkc` (`version_num`)
- **Foreign Keys (`5`, `contype = 'f'`, all `ON DELETE CASCADE`):**
  - `conversations_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE`
  - `devices_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE`
  - `refresh_tokens_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE`
  - `messages_conversation_id_fkey`: `FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE`
  - `messages_user_id_fkey`: `FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE`
- **Unique Constraints / Unique Indexes:**
  - `0` standalone `contype = 'u'` constraints; uniqueness is enforced via unique indexes matching ORM `unique=True, index=True` and `001_initial_schema.py`: `ix_users_email` (`users.email`) and `ix_refresh_tokens_token_hash` (`refresh_tokens.token_hash`), plus the `6` unique PK backing indexes.
- **Non-Unique Indexes (`10`):** `ix_users_id`, `ix_conversations_id`, `ix_conversations_user_id`, `ix_refresh_tokens_id`, `ix_refresh_tokens_user_id`, `ix_devices_id`, `ix_devices_user_id`, `ix_messages_id`, `ix_messages_conversation_id`, `ix_messages_user_id`.
- **Parity verdict:** **EXACT 100% MATCH** across ORM models, `001_initial_schema.py`, Stage 2.1A.3 specifications, Stage 2.1A.7C report, Stage 2.1A.8 report, and live `oliver_db`.

---

## 3. Application-Role (`oliver_app_user`) Permission Assessment

Directly inspected via `pg_roles`, `pg_database`, `has_database_privilege`, `has_schema_privilege`, `information_schema.role_table_grants`, and `\ddp+` on `oliver_db`:

### 3.1 Observed Role & Privilege State

| Check | Live Observed Value | Expected / Assessment |
|---|---|---|
| `oliver_app_user` flags | `rolsuper=f, rolcreatedb=f, rolcreaterole=f, rolreplication=f, rolbypassrls=f, rolcanlogin=t, rolconnlimit=20` | ✅ Least privilege |
| `oliver_db` privileges | `CONNECT=t, CREATE=f, TEMP=f` | ✅ Least privilege |
| `oliver_test` privileges | `CONNECT=f, CREATE=f, TEMP=f` | ✅ Isolated |
| `oliver_restore_verify` privileges | `CONNECT=t, CREATE=f, TEMP=t` | ℹ️ Temp DB created with PostgreSQL default `PUBLIC` `CONNECT/TEMP` (unrelated to `oliver_db`) |
| `public` schema in `oliver_db` | `USAGE=t, CREATE=f` | ✅ Cannot create/alter schema objects |
| 5 application tables (`users`, `conversations`, `messages`, `refresh_tokens`, `devices`) | `SELECT, INSERT, UPDATE, DELETE` (`arwd`) | ✅ Required runtime DML only |
| `public.alembic_version` | `SELECT, INSERT, UPDATE, DELETE` (`arwd`) | ⚠️ **EXCESSIVE — SEC-09 PENDING** |
| Default privileges (`\ddp+` for `oliver_migrator` in `public`) | Tables: `oliver_app_user=arwd`, `oliver_backup_user=r`; Sequences: `oliver_app_user=rU`, `oliver_backup_user=rU` | ✅ Explains how `alembic_version` inherited `arwd` |

### 3.2 `alembic_version` Security Finding & Recommended Correction (Not Executed)

- **Why `alembic_version` has DML writes:** `backend/scripts/init_postgres.sh:94-95` configures `ALTER DEFAULT PRIVILEGES FOR ROLE oliver_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO oliver_app_user;`. When `oliver_migrator` executed `alembic upgrade head` in Stage 2.1A.7C and created `public.alembic_version`, PostgreSQL automatically applied that default grant to `alembic_version`.
- **Stage 2.1A.3 requirement (`SEC-09` / `R-04`):** Both Stage 2.1A.3 reports explicitly documented that immediately after the initial migration creates `alembic_version`, `oliver_app_user` write privileges on `alembic_version` must be revoked, leaving `SELECT` only. That post-migration `REVOKE` step was omitted in Stage 2.1A.7C.
- **Security purpose:** Application runtime (`_verify_startup_schema()` in `backend/app/main.py:98-100`) only reads `alembic_version` (`SELECT`). Leaving `INSERT, UPDATE, DELETE` granted allows an application-layer compromise (e.g., SQL injection) to tamper with or delete the migration revision record, subverting startup schema verification and audit integrity.
- **Exact recommended SQL correction (awaiting separate authorization; NOT executed):**
  - **Target database:** `oliver_db`
  - **Affected object:** `TABLE public.alembic_version`
  - **Affected role:** `oliver_app_user`
  ```sql
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLE public.alembic_version FROM oliver_app_user;
  GRANT SELECT ON TABLE public.alembic_version TO oliver_app_user;
  ```

---

## 4. Runtime Configuration Review (Unmodified, Redacted)

Inspected `backend/.env`, `backend/.env.example`, `backend/app/core/config.py`, `backend/app/core/database.py`, `backend/alembic/env.py`, and `backend/tests/conftest.py`:

| Check | Confirmed Finding | Status |
|---|---|---|
| Current `backend/.env` `DATABASE_URL` | `driver=sqlite`, `db=./backend/oliver_dev.db` (`ENVIRONMENT=development`, `DEBUG=true`) | ⚠️ Still points to SQLite (`BLOCKER-01`) |
| `MIGRATION_DATABASE_URL` in `backend/.env` | `driver=postgresql+psycopg`, `user=oliver_migrator`, `host=127.0.0.1`, `port=5432`, `db=oliver_db`, `pw_len=43` | ✅ Separate from `DATABASE_URL` |
| Target application connection metadata | `POSTGRES_APP_PASSWORD` present (`len=43`), `POSTGRES_HOST=127.0.0.1`, `POSTGRES_PORT=5432`, `POSTGRES_DB=oliver_db`; intended identity `oliver_app_user` | ✅ Credentials ready for cutover |
| Category A test override safety | `backend/tests/conftest.py:169-212` sets `os.environ["DATABASE_URL"]` (default `sqlite:///:memory:`) and `os.environ["ENVIRONMENT"]="development"` before importing `Settings()`; OS env overrides `backend/.env` | ✅ SQLite Category A tests remain isolated |
| Migration URL separation | `backend/alembic/env.py:27-54` reads `MIGRATION_DATABASE_URL` only and fails closed if missing | ✅ Strictly separate from `DATABASE_URL` |

---

## 5. Preservation & Git Verification

### 5.1 Docker & PostgreSQL State
- **Docker:** `oliver_postgres` (`44f1d071a3d4`, `postgres:16.8`, `Up 46 seconds (healthy)`, `127.0.0.1:5432->5432/tcp`); `oliver_postgres_data -> /var/lib/postgresql/data` attached. *(Note: Docker Desktop was launched cleanly on host to enable read-only catalog inspection; zero containers or volumes were modified.)*
- **`oliver_db`:** Revision `001_initial_schema`, `6` tables, `35` columns, `18` indexes, `0` sequences — **UNCHANGED**.
- **`oliver_test`:** `0` public tables — **UNMIGRATED / UNCHANGED**.
- **`oliver_restore_verify`:** `0` public tables — **UNCHANGED**.

### 5.2 SQLite & Backup Archives
- `database/oliver.db`: `192,512` bytes, `07-11-2026 19:38:26` — **UNTOUCHED**
- `backend/oliver_dev.db`: `94,208` bytes, `07-11-2026 18:12:44` — **UNTOUCHED**
- `backend/backups/oliver_db_backup_20261125T211747Z.dump`: `2,530` bytes, `25-11-2026 16:17:47` — **INTACT**
- `backend/backups/oliver_db_backup_20261202T210747Z.dump`: `2,530` bytes, `02-12-2026 16:07:47` — **INTACT**

### 5.3 Git State
- **Branch:** `main`
- **HEAD:** `f3b3b654b5b80a1d325c1985d08eedb19ad9063a` (`Create OLIVER_3_PHASE_2_1A8_POST_MIGRATION_RUNTIME_INTEGRATION_VERIFICATION_REPORT.md`)
- **`git diff --check`:** exited `0`
- **Modified tracked files:** `0`
- **Untracked files (post-report):** `docs/OLIVER_3_PHASE_2_1A8A_SCHEMA_SECURITY_DISCREPANCY_AUDIT.md` (this report)
- **No `git add`, commit, or push executed.**

---

## 6. Evidence Classification

- **Directly Observed in Stage 2.1A.8A:** Git history (`aff9566`, `git diff`, recent commits), full text searches across `docs/*.md`, Stage 2.1A.3 implementation and readiness reports, `001_initial_schema.py`, redacted `backend/.env` & `backend/.env.example`, `conftest.py`, live `oliver_db` catalog queries (`information_schema.columns`, `pg_indexes`, `pg_constraint`, `information_schema.sequences`, `alembic_version`, `pg_roles`, `pg_database`, `has_database_privilege`, `has_schema_privilege`, `role_table_grants`, `\ddp+`), `oliver_test`/`oliver_restore_verify` table counts, Docker container/volume inspect, SQLite/backup file metadata, and Git status.
- **Previous-Report Claims Assessed:** Stage 2.1A.8 inventory (`35` columns, `18` indexes, `alembic_version` DML grants) — **CONFIRMED ACCURATE**; external summary claiming Stage 2.1A.3 had `"28 columns and 11 indexes"` — **REFUTED** (Stage 2.1A.3 reports actually specify `34` app columns and `12` explicit `ix_*` indexes, matching live `oliver_db` once `alembic_version` and PK indexes are included).

---

## 7. Blockers & Recommended Next Authorized Stage

### Remaining Pre-Cutover Blockers / Actions
1. **`SEC-09` Privilege Correction:** Execute `REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLE public.alembic_version FROM oliver_app_user; GRANT SELECT ON TABLE public.alembic_version TO oliver_app_user;` on `oliver_db` (as `oliver_migrator` or `postgres`) and verify `role_table_grants` shows `SELECT` only on `alembic_version`.
2. **`BLOCKER-01` Runtime Environment Cutover:** Update `DATABASE_URL` in `backend/.env` (Git-ignored) from SQLite to `postgresql+psycopg://oliver_app_user:<POSTGRES_APP_PASSWORD>@127.0.0.1:5432/oliver_db` (URL-safe via `URL.create()`).
3. **Re-run Stage 2.1A.8 Live FastAPI Startup Verification:** Start FastAPI (`uvicorn`), verify `_verify_startup_schema()` PostgreSQL branch passes on `oliver_db` (`001_initial_schema`), verify read-only `/api/health` reports `database="connected"`, and confirm Category A in-memory pytest suite still passes cleanly.

---

*End of Stage 2.1A.8A Read-Only Schema & Security Discrepancy Audit — Zero modifications made; awaiting authorization.*
