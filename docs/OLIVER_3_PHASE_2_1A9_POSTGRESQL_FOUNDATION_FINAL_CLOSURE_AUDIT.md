# OLIVER 3.0 — Stage 2.1A.9: PostgreSQL Foundation Final Closure & Security Audit

**Audit Date:** 2026-12-05  
**Stage:** Phase 2.1 → Stage 2.1A.9 — PostgreSQL Foundation Final Closure & Security Audit (Strictly Read-Only)  
**Branch:** `main`  
**HEAD:** `9e70b2dcd4bd629f30e999887f7309b2e09e061c`  
**Target Database:** `oliver_db` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Alembic Revision:** `001_initial_schema`

---

## 1. Overall Verdict: **PASS**

The **OLIVER 3.0 Stage 2.1A PostgreSQL Foundation** passes final security, schema, runtime-architecture, backup-infrastructure, SQLite-preservation, Docker, and Git audits and is **READY FOR STAGE 2.1A CLOSURE**.

All core security boundaries (`oliver_migrator` vs. `oliver_app_user` vs. `oliver_backup_user` vs. `oliver_test_user`), `SEC-09` (`SELECT`-only on `alembic_version`), `oliver_db` schema parity (`001_initial_schema`), live FastAPI PostgreSQL connectivity (`Stage 2.1A.8C`), Docker pinning/localhost binding, and SQLite isolation are verified. Explicit operational follow-ups (post-migration backup/restore test, Category B tests on `oliver_test`, live DML endpoint testing, and `oliver_restore_verify` cleanup) are documented in §§10–12 for the next authorized phase.

---

## 2. Completed Stage Inventory (Stage 2.1A.0 – 2.1A.8C)

| Stage | Scope | Reported Outcome | Current Repo / Runtime Status |
|---|---|---|---|
| **2.1A.0** | Isolation & safety guardrails (`conftest.py`, `main.py`) | Complete | ✅ Verified in source & Git |
| **2.1A.1** | PostgreSQL config & `.env.example` (`d466b4b`, `00710e4`) | Complete | ✅ Verified (`backend/.env` ignored) |
| **2.1A.2** | Roles, DBs & default privileges (`8f1cc57`, `init_postgres.sh`) | Complete | ✅ Verified live on cluster |
| **2.1A.3** | Initial Alembic migration `001_initial_schema` (`aff9566`) | Complete | ✅ Verified identical to `HEAD` |
| **2.1A.4** | Docker PostgreSQL 16.8 container & volume (`9a62abf`, `4199b41`) | Complete | ✅ Verified running & healthy |
| **2.1A.5** | Python `psycopg` connectivity (`c6e8d58`, `9a2fccb`) | Complete | ✅ Verified (`postgresql+psycopg`) |
| **2.1A.6** | Backup role, scripts, AUD-01 fix & isolated restore (`7633fb5`) | Complete | ✅ Scripts, runbook & 2 `.dump` archives verified |
| **2.1A.7 / 7A / 7B** | Migration readiness & `MIGRATION_DATABASE_URL` (`2f3879f`, `adef518`, `dd5bc4d`) | Complete | ✅ Verified (`oliver_migrator` URL separate) |
| **2.1A.7C** | Initial Alembic migration execution (`8438b6c`) | PASS | ✅ Verified live (`001_initial_schema`) |
| **2.1A.8 / 8A** | Initial runtime block & schema/security discrepancy audit (`f3b3b65`, `c9e87f5`) | Audited | ✅ Verified reconciled (`35` cols, `18` idxs) |
| **2.1A.8B** | `DATABASE_URL` cutover & `SEC-09` fix (`8df635f`) | PASS | ✅ Verified live (`oliver_app_user` + `SELECT` on `alembic_version`) |
| **2.1A.8C** | Live FastAPI PostgreSQL runtime verification (`9e70b2d`) | PASS | ✅ Confirmed via `Stage 2.1A.8C` report & live DB/config checks |

---

## 3. Schema and Migration Findings (Directly Verified)

Inspected `backend/alembic/versions/001_initial_schema.py`, `backend/app/models/{__init__,user,conversation,device,token}.py`, `backend/alembic/env.py`, `backend/alembic.ini`, `ScriptDirectory`, and live `oliver_db` catalogs:

- **Migration head:** `ScriptDirectory('backend/alembic').get_heads()` = `['001_initial_schema']` (single head; `down_revision=None`).
- **Live revision (`public.alembic_version`):** `001_initial_schema` (`1` row).
- **Table & object counts (`public` schema of `oliver_db`):** `6` tables, `35` columns (`34` app + `1` `alembic_version`), `18` `pg_indexes` (`12` explicit `op.create_index` + `6` PK backing indexes), `11` `pg_constraint` rows (`6` PK `'p'` + `5` FK `'f'`), `0` sequences (string UUID PKs).
- **Table inventory & ownership (all owned by `oliver_migrator`):**
  - `users` (`8` cols, `3` indexes: `users_pkey`, `ix_users_id`, unique `ix_users_email`)
  - `conversations` (`5` cols, `3` indexes: `conversations_pkey`, `ix_conversations_id`, `ix_conversations_user_id`; FK `user_id -> users.id ON DELETE CASCADE`)
  - `refresh_tokens` (`6` cols, `4` indexes: `refresh_tokens_pkey`, `ix_refresh_tokens_id`, `ix_refresh_tokens_user_id`, unique `ix_refresh_tokens_token_hash`; FK `user_id -> users.id ON DELETE CASCADE`)
  - `devices` (`8` cols, `3` indexes: `devices_pkey`, `ix_devices_id`, `ix_devices_user_id`; FK `user_id -> users.id ON DELETE CASCADE`)
  - `messages` (`7` cols, `4` indexes: `messages_pkey`, `ix_messages_id`, `ix_messages_conversation_id`, `ix_messages_user_id`; dual FKs `conversation_id -> conversations.id ON DELETE CASCADE`, `user_id -> users.id ON DELETE CASCADE`)
  - `alembic_version` (`1` col, `1` index: `alembic_version_pkc`)
- **ORM parity & cleanliness:** Exact column, type, nullability (`messages.latency_ms` solely nullable), FK `ON DELETE CASCADE`, and index match; zero unexpected tables or objects.

---

## 4. PostgreSQL Security Findings (Directly Verified)

Queried `pg_roles`, `pg_database`, `has_database_privilege`, `pg_namespace`, `has_schema_privilege`, `information_schema.role_table_grants`, and `\ddp+` directly on `oliver_postgres`:

| Role | Flags (`super/createdb/createrole/repl/bypassrls/login`) | `connlimit` | `oliver_db` `CONNECT` | `oliver_test` `CONNECT` | `public` Schema (`USAGE/CREATE`) | Table Grants (`oliver_db`) |
|---|---|---:|---|---|---|---|
| `oliver_migrator` | `f / f / f / f / f / t` | `2` | `t` (Owner `CTc`) | `t` (Owner `CTc`) | `t / t` (Owner `UC`) | Owns all 6 tables |
| `oliver_app_user` | `f / f / f / f / f / t` | `20` | `t` (`c`) | **`f`** | **`t / f`** (No `CREATE`) | App 5 tables: `SELECT, INSERT, UPDATE, DELETE`; **`alembic_version`: `SELECT` only (`SEC-09`)** |
| `oliver_test_user` | `f / f / f / f / f / t` | `10` | **`f`** | `t` (`c`) | — | Isolated to `oliver_test` |
| `oliver_backup_user` | `f / f / f / f / f / t` | `1` | `t` (`c`) | **`f`** | **`t / f`** (No `CREATE`) | All 6 tables: **`SELECT` only** |
| `PUBLIC` (pseudo-role) | — | — | **`f`** | **`f`** | **`f / f`** | None (`0` rows in `role_table_grants`) |

- **Default privileges (`\ddp+` for `oliver_migrator` in `public`):** Tables: `oliver_app_user=arwd`, `oliver_backup_user=r`; Sequences: `oliver_app_user=rU`, `oliver_backup_user=rU`.
- *(Informational note: Temporary verification DB `oliver_restore_verify` (owner `oliver_migrator`, `0` tables) retains PostgreSQL's default `PUBLIC` `CONNECT` until cleanup is authorized; this does not affect `oliver_db` or `oliver_test`.)*

---

## 5. Runtime Architecture Findings

Inspected `backend/app/core/config.py`, `backend/app/core/database.py`, `backend/app/main.py`, `backend/app/core/logging.py`, `backend/app/routers/{health,auth,...}.py`, and `backend/alembic/env.py` *(note: routes reside under `backend/app/routers/`; `backend/app/api/` does not exist in this repository)*:

- **Runtime URL & role:** `backend/.env` configures `DATABASE_URL` with `postgresql+psycopg`, `oliver_app_user`, `127.0.0.1:5432/oliver_db`. `Settings()` resolves this at runtime without touching SQLite.
- **Migration URL separation:** `backend/alembic/env.py:27-54` (`get_migration_url()`) reads `MIGRATION_DATABASE_URL` (`oliver_migrator`) strictly and raises `RuntimeError` if missing.
- **Engine & connection pool (`database.py:20-36`):** Uses `create_engine` with `pool_pre_ping=True`, `echo=False`, `pool_size=5`, `max_overflow=10`, `pool_timeout=30`, `pool_recycle=1800`, `connect_args={"connect_timeout": 10}` (`QueuePool`).
- **Startup gate (`main.py:69-137`):** `_verify_startup_schema()` checks `ScriptDirectory` heads against `MigrationContext.get_current_heads()` via a read-only connection and fails closed on mismatch, unreachable DB, or multi-head divergence without executing `create_all()`, migrations, or writes.
- **Session lifecycle (`database.py:54-60`):** `get_db()` yields `SessionLocal()` and closes via `finally: db.close()` (confirmed returning connections to pool in `Stage 2.1A.8C`).
- **Safe failure & credential scrubbing:** `main.py:101-110` and `routers/health.py:24-25` catch DB errors using `type(e).__name__` only (explicitly omitting `str(e)`). Recursive scan of all `.py` files under `backend/app/` found **zero `print()` statements** and no credential-logging `logger` calls; `logging.py` attaches `SensitiveDataFilter`.
- **Fallback caveat:** `Settings.DATABASE_URL` (`config.py:31-34`) still defines a default `sqlite:///{BACKEND_DIR / 'oliver_dev.db'}` fallback if `DATABASE_URL` were ever unset in both `.env` and OS environment (though `main.py:60-67` blocks SQLite outside `ENVIRONMENT=development`).

---

## 6. Backup and Recovery Findings

Inspected `backend/scripts/provision_backup_role.sh`, `backend/scripts/backup_postgres.sh`, `backend/scripts/verify_backup.sh`, and `docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`:

- **Least-privilege backup role (`provision_backup_role.sh`):** Idempotent, `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1`, `USAGE` + `SELECT` only on `oliver_db`, `CONNECT` revoked from `oliver_test`, `ALTER DEFAULT PRIVILEGES` configured for `oliver_migrator`.
- **Atomic backup & collision guard (`backup_postgres.sh`):** Uses `set +x`, `PGPASSWORD` env-only (immediately `unset`), `--format=custom --compress=9`, writes to `*.dump.tmp` before atomic `mv` on exit `0` and size `>= 100` bytes, and fails if the timestamped target already exists.
- **Fail-closed verification (`verify_backup.sh`):** Level 1 (`>= 100` B), Level 2 (`pg_restore --list`, hard `exit 1` if `pg_restore` is missing — `AUD-01` verified closed), Level 3 (`PGDMP` magic bytes).
- **Isolated recovery runbook (`OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`):** Documents Windows container `pg_dump` workflow and restores strictly into temporary `oliver_restore_verify` (never `oliver_db` or `oliver_test`).
- **Existing backup archives (intact):**
  - `backend/backups/oliver_db_backup_20261125T211747Z.dump` — `2,530` bytes (`25-11-2026 16:17:47`)
  - `backend/backups/oliver_db_backup_20261202T210747Z.dump` — `2,530` bytes (`02-12-2026 16:07:47`)

---

## 7. SQLite Isolation and Preservation Findings (Directly Verified)

- `database/oliver.db`: `192,512` bytes, `07-11-2026 19:38:26` — **UNTOUCHED** (separate desktop local DB).
- `backend/oliver_dev.db`: `94,208` bytes, `07-11-2026 18:12:44` — **UNTOUCHED**.
- `backend/tests/conftest.py:149-239`: Pre-import guard enforces `OLIVER_TEST_MODE` (`category_a` vs. `category_b`), defaults Category A to `sqlite:///:memory:`, and pins `os.environ["DATABASE_URL"]` before `Settings()` loads.
- `oliver_test`: Confirmed separate and **unmigrated** (`0` tables in `public`).

---

## 8. Docker Infrastructure Findings (Directly Verified)

Inspected via `docker --context desktop-linux inspect oliver_postgres` and `volume ls`:

- **Container:** `oliver_postgres` (`44f1d071a3d49cecab615bc9249166e94ffd3147c72f8a096aca147270cd14e`)
- **Image:** `postgres:16.8` (pinned)
- **Status / Health:** `running` / `healthy` (healthcheck `["CMD","pg_isready","-U","postgres","-d","postgres"]`)
- **Restart Policy:** `unless-stopped`
- **Port Binding:** `127.0.0.1:5432 -> 5432/tcp` (loopback-only)
- **Volumes:** `oliver_postgres_data` (`local` driver, mounted `rw` at `/var/lib/postgresql/data`) + `backend/scripts/init_postgres.sh` (`ro` at `/docker-entrypoint-initdb.d/01_init_postgres.sh`)

---

## 9. Git and Documentation Findings (Directly Verified)

- **Branch / HEAD:** `main` @ `9e70b2dcd4bd629f30e999887f7309b2e09e061c`
- **Stage 2.1A commit chain:** Verified cleanly in `git log` from `d466b4b` (`Stage 2.1A.1`) through `9e70b2d` (`Stage 2.1A.8C`).
- **`git status --short` (pre-report):** Clean (`0` tracked modifications).
- **`git diff --check`:** Exited `0`.
- **Ignore rules (`git check-ignore -v`):** `.gitignore:2:.env` ignores `backend/.env`; `.gitignore:29:backups/` ignores `backend/backups/*.dump`.
- **Untracked files (post-report):** `docs/OLIVER_3_PHASE_2_1A9_POSTGRESQL_FOUNDATION_FINAL_CLOSURE_AUDIT.md` (this report).
- **Historical discrepancy note:** Stage 2.1A.8A resolved the external `"28 columns / 11 indexes"` confusion (confirming `001_initial_schema.py` and Stage 2.1A.3 reports actually defined `34` app columns + `12` explicit indexes, matching live `35` cols / `18` `pg_indexes`), and Stage 2.1A.8B subsequently resolved both `BLOCKER-01` and `SEC-09`.

---

## 10. Evidence Classification & Untested Scope

| Category | Evidence |
|---|---|
| **Directly Verified in Stage 2.1A.9** | All ORM/migration/script/config/router files, Alembic head discovery, live `oliver_db` catalog counts & ownership, live role flags/ACLs/`SEC-09`/`PUBLIC` restrictions/`\ddp+`, `oliver_test` & `oliver_restore_verify` (`0` tables), Docker inspect & volume, SQLite & `.dump` metadata, recursive `backend/app/` log/print scan, `.gitignore`, `git log`, `git status`, `git diff --check`. |
| **Verified in Prior Stage Reports (Not Re-Run Here)** | Live `uvicorn` startup + `GET /api/health` + `get_db()` session lifecycle (`Stage 2.1A.8C`, `9e70b2d`), Category A `14/14` pytest run (`Stage 2.1A.8`, `f3b3b65`), empty-schema `pg_dump` / `verify_backup.sh` / `pg_restore` into `oliver_restore_verify` (`Stage 2.1A.6`, `7633fb5`). |
| **Assumptions / Caveats** | Local Windows host lacks native `pg_dump`/`pg_restore` on `PATH`; backups execute inside `oliver_postgres` container per runbook §2.2. |
| **Tests Not Performed (Out of Read-Only Scope)** | Live FastAPI write/DML endpoints (`POST /api/auth/register`, chat, devices) against `oliver_db`; Category B pytest execution against `oliver_test`; **post-migration** `pg_dump` + isolated restore of the 5 migrated tables. |

---

## 11. Remaining Risks, Limitations & Unimplemented Tasks

1. **Post-Migration Backup & Restore Not Yet Exercised:** Both existing `.dump` files (`2,530` bytes) capture pre-migration `oliver_db` (`0` app tables). A post-migration `pg_dump` + isolated `pg_restore` test is still needed to prove recovery of the 5-table schema and row data.
2. **Application DML Flows on PostgreSQL Untested End-to-End:** Only read-only startup and `GET /api/health` / `get_db()` `SELECT` have run against `oliver_db`; `POST/PATCH/DELETE` auth, token rotation, chat, and device flows against PostgreSQL remain untested.
3. **Category B (`oliver_test`) Suite Not Yet Executed:** `oliver_test` remains unmigrated (`0` tables), and Category B pytest integration has not been run.
4. **Temporary `oliver_restore_verify` Database Still Present:** Should be dropped (`DROP DATABASE IF EXISTS oliver_restore_verify;`) or reused for post-migration restore testing under separate authorization.
5. **Development SQLite Data (`backend/oliver_dev.db`) Not Migrated:** `oliver_db` has `0` application rows; any needed dev data from `oliver_dev.db` (or fresh user seeding) remains deferred.
6. **Optional Defense-in-Depth Hardening:** `Settings.DATABASE_URL` in `backend/app/core/config.py:31-34` still falls back to SQLite if `DATABASE_URL` is deleted from `.env`, and `SensitiveDataFilter` (`logging.py`) targets `key=value` patterns rather than URI `user:pass@host` strings.

---

## 12. Recommendation for Next Development Phase

**Close Stage 2.1A.** When ready to authorize **Stage 2.1B (Post-Migration Validation & End-to-End PostgreSQL Readiness)**:
1. Execute a fresh **post-migration backup** (`backup_postgres.sh` + `verify_backup.sh`) and **isolated restore test** into `oliver_restore_verify` verifying all 5 tables + `alembic_version`, then drop `oliver_restore_verify`.
2. Migrate `oliver_test` (using `oliver_migrator` in test context) and run **Category B (`OLIVER_TEST_MODE=category_b`)** tests plus an authorized FastAPI end-to-end smoke test against `oliver_db`.
3. Optionally tighten `Settings.DATABASE_URL` fallback behavior before moving to Phase 3 / mobile & desktop client integration.

---

*End of Stage 2.1A.9 PostgreSQL Foundation Final Closure & Security Audit — Stage 2.1A verified **PASS**; awaiting review and authorization.*
