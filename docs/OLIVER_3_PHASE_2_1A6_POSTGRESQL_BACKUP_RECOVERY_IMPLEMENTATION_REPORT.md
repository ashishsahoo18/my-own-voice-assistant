# OLIVER 3.0 — Stage 2.1A.6 PostgreSQL Backup, Recovery & Data Protection Implementation Report

**Status:** IMPLEMENTED — LIVE RUNTIME VALIDATION DEFERRED (DOCKER OFFLINE)  
**Stage:** Phase 2.1 → Stage 2.1A.6 — PostgreSQL Backup, Recovery & Data Protection  
**Date:** 2026-11-25  
**Baseline Commit:** `c6e8d58` (`Stage 2.1A.5: PostgreSQL connectivity implementation and audit reports`)  
**Branch:** `main`  
**Verdict:** **CONDITIONAL PASS**

---

## 1. Executive Summary

Stage 2.1A.6 establishes a least-privilege PostgreSQL logical backup, archive verification, and isolated recovery architecture for OLIVER 3.0 (`oliver_db` on `postgres:16.8` in `oliver_postgres`).

Implemented deliverables:
- **Dedicated Backup Role Script (`backend/scripts/provision_backup_role.sh`):** Idempotent provisioning of `oliver_backup_user` with `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`, `NOBYPASSRLS`, `CONNECTION LIMIT 1`, `CONNECT` on `oliver_db` only, schema `USAGE`, `SELECT` on tables/sequences, and `ALTER DEFAULT PRIVILEGES` for future `oliver_migrator` objects.
- **Logical Backup Script (`backend/scripts/backup_postgres.sh`):** Atomic, timestamped `pg_dump --format=custom --compress=9` backup into `backend/backups/` using `.tmp` staging, collision prevention, exit-code capture, minimum-size verification, and zero credential exposure.
- **Archive Verification Script (`backend/scripts/verify_backup.sh`):** 3-level verification (file existence/size, `pg_restore --list` TOC readability, and `PGDMP` magic-byte header check) with explicit distinction between archive readability and full restore verification.
- **Recovery Runbook (`docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`):** Step-by-step recovery procedure using an isolated temporary database (`oliver_restore_verify`) so `oliver_db` and `oliver_postgres_data` are never overwritten during verification.
- **Environment Template (`backend/.env.example`):** Added placeholder entries for `POSTGRES_BACKUP_PASSWORD` and `POSTGRES_BACKUP_DIR`.

**Reason for CONDITIONAL PASS:** Docker Desktop's Linux engine daemon (`npipe:////./pipe/dockerDesktopLinuxEngine`) was not running during this session, and host `pg_dump`/`pg_restore` binaries are not installed natively on Windows PATH. In accordance with Stage 2.1A.6 safety rules (no unapproved Docker/PostgreSQL restarts and no claiming unexecuted checks as passing), syntax validation, LF line-ending checks, and negative/error-handling script tests were executed and passed, while live PostgreSQL execution of `provision_backup_role.sh`, `backup_postgres.sh`, and `verify_backup.sh` is **deferred** until Docker Desktop is running.

---

## 2. Initial Repository and Infrastructure Audit

Inspected at session start:
- **Git state:** Branch `main`, commit `c6e8d58`, clean working tree.
- **`backend/docker-compose.yml`:** `postgres:16.8`, container `oliver_postgres`, named volume `oliver_postgres_data`, host port `127.0.0.1:5432`, read-only init mount `./scripts/init_postgres.sh`.
- **`backend/scripts/init_postgres.sh`:** Provisions `oliver_migrator`, `oliver_app_user`, and `oliver_test_user`; revokes `PUBLIC CONNECT` (SEC-01); configures default DML privileges for `oliver_app_user`.
- **`backend/.env.example`:** Contained placeholders for admin, migrator, app, and test roles; no backup role variables.
- **`backend/app/core/database.py` & `backend/alembic/env.py`:** Confirmed separation between `DATABASE_URL` (`oliver_app_user`) and `MIGRATION_DATABASE_URL` (`oliver_migrator`).
- **`.gitignore`:** Already ignores `backups/` (line 29) and `.env` (line 2).
- **Existing backup infrastructure:** None (`backend/backups/` did not exist; no backup scripts existed).
- **Docker runtime:** Daemon unavailable (`open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified`), TCP `127.0.0.1:5432` unreachable.
- **SQLite baselines:** `database/oliver.db` (192,512 bytes) and `backend/oliver_dev.db` (94,208 bytes).

---

## 3. Backup Security Architecture

- **Backup Method:** Logical backup via `pg_dump --format=custom --compress=9` rather than physical filesystem/WAL copying.
  - Requires no host-level volume/filesystem access to `PGDATA`.
  - Produces a portable, compressed archive inspectable via `pg_restore --list`.
  - Runs strictly read-only (`SELECT` + metadata reads) without locking or mutating `oliver_db`.
- **Role Isolation:** `oliver_backup_user` is completely separate from `oliver_app_user`, `oliver_migrator`, and `oliver_test_user`.
- **Credential Handling:**
  - `POSTGRES_BACKUP_PASSWORD` (enforced `>= 16` chars) is read from environment only.
  - `set +x` is enforced in all scripts to prevent shell trace leakage.
  - `provision_backup_role.sh` passes the password via `psql -v` and `format(%L)` literal quoting (DEF-01 pattern).
  - `backup_postgres.sh` exports `PGPASSWORD` only for the `pg_dump` invocation, passes `--no-password`, and immediately calls `unset PGPASSWORD`.

---

## 4. Backup-Role Privileges

Configured in `backend/scripts/provision_backup_role.sh`:

| Attribute / Grant | Value | Rationale |
|:---|:---|:---|
| `LOGIN` | Enabled | Required for `pg_dump` connection |
| `NOSUPERUSER` | Enforced | Least privilege |
| `NOCREATEDB` | Enforced | Cannot create databases |
| `NOCREATEROLE` | Enforced | Cannot create/alter roles |
| `NOREPLICATION` | Enforced | Logical `pg_dump` only; no replication stream access |
| `NOBYPASSRLS` | Enforced | Does not bypass row-level security |
| `CONNECTION LIMIT` | `1` | Sequential backup jobs only |
| `CONNECT` on `oliver_db` | Granted | Target database for backup |
| `CONNECT` on `oliver_test` | Revoked | Defense-in-depth isolation |
| `USAGE` on `SCHEMA public` | Granted | Required to enumerate objects in `public` |
| `SELECT` on all tables (`public`) | Granted (+ `ALTER DEFAULT PRIVILEGES` for `oliver_migrator`) | Required by `pg_dump` to export table data without write/DDL rights |
| `SELECT, USAGE` on all sequences (`public`) | Granted (+ `ALTER DEFAULT PRIVILEGES` for `oliver_migrator`) | Required by `pg_dump` to export sequence state |

**Why these privileges are sufficient:** `pg_dump --format=custom` executes `SELECT` queries and reads `pg_catalog` / `information_schema` metadata under a `REPEATABLE READ` snapshot; it does not require superuser, `pg_read_all_data`, `CREATE`, `INSERT`, `UPDATE`, or `DELETE`.

---

## 5. Files Created and Modified

| File | Action | Purpose |
|:---|:---|:---|
| `backend/scripts/provision_backup_role.sh` | Created (LF) | Idempotent provisioning of `oliver_backup_user` |
| `backend/scripts/backup_postgres.sh` | Created (LF) | Atomic, timestamped `pg_dump` custom-format backup |
| `backend/scripts/verify_backup.sh` | Created (LF) | 3-level archive readability & header verification |
| `backend/backups/.gitkeep` | Created (Git-ignored via `backups/`) | Local backup directory placeholder |
| `backend/.env.example` | Modified (+5/-1 lines) | Added `POSTGRES_BACKUP_PASSWORD` and `POSTGRES_BACKUP_DIR` placeholders |
| `docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md` | Created | Full backup, verification, and isolated recovery runbook |
| `docs/OLIVER_3_PHASE_2_1A6_POSTGRESQL_BACKUP_RECOVERY_IMPLEMENTATION_REPORT.md` | Created | This implementation report |

Unrelated files modified: **None**.

---

## 6. Backup Procedure

1. Provision `oliver_backup_user` once (idempotent) while `oliver_postgres` is running.
2. Export `POSTGRES_BACKUP_PASSWORD` (minimum 16 characters) in the runtime environment.
3. Execute `bash backend/scripts/backup_postgres.sh` (or the container-based `docker exec` equivalent documented in the runbook when `pg_dump` is not installed on the Windows host).
4. `backup_postgres.sh`:
   - Creates `POSTGRES_BACKUP_DIR` (`./backend/backups`) if absent.
   - Generates UTC filename `oliver_db_backup_YYYYMMDDTHHMMSSZ.dump` and checks for filename collisions.
   - Writes to `*.dump.tmp` first, captures `pg_dump` exit code, deletes `.tmp` on failure, checks `size >= 100` bytes, and atomically renames to `*.dump` only on success.
   - Never deletes older backups automatically (recommended retention: at least 7 daily backups plus pre-migration snapshots).

---

## 7. Backup Verification Procedure

Executed via `bash backend/scripts/verify_backup.sh <backup_file_path>`:
- **Level 1 (File Created):** Verifies file exists, modification timestamp, and size `>= 100` bytes.
- **Level 2 (Archive Readable):** Runs `pg_restore --list` to verify archive structure and enumerate TOC object types (skips cleanly if `pg_restore` is absent from host PATH).
- **Level 3 (Format Header):** Inspects first 5 bytes for PostgreSQL custom-format magic bytes `PGDMP` (`5047444d50`).

The script explicitly states that passing Levels 1–3 proves **archive readability**, not full restoration.

---

## 8. Recovery Procedure

Documented in full in `docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`:
1. Confirm PostgreSQL `16.8` compatibility and `oliver_migrator` / `postgres` role availability.
2. Record current `oliver_db` tables and `alembic_version` without modifying `oliver_db`.
3. Run `verify_backup.sh` / `pg_restore --list` before touching any database.
4. Create an isolated temporary database (`oliver_restore_verify`, owned by `oliver_migrator`).
5. Restore into `oliver_restore_verify` using `pg_restore --no-owner --role=oliver_migrator`.
6. Verify tables, row counts, and `alembic_version` in `oliver_restore_verify`.
7. Drop only `oliver_restore_verify` after verification; never drop or overwrite `oliver_db` or `oliver_postgres_data`.
8. If restoration fails, capture `pg_restore` stderr, drop only `oliver_restore_verify`, confirm `oliver_db` is intact, and test a prior backup.

---

## 9. Security Controls

- `set -eo pipefail` and `set +x` in all three shell scripts.
- No hardcoded passwords in any script, config, or document.
- `PGPASSWORD` scoped strictly to the `pg_dump` invocation and immediately `unset`.
- `backend/.env` remains Git-ignored; `.env.example` contains placeholders only.
- `backend/backups/` is covered by `.gitignore` (`backups/`), preventing accidental commit of `.dump` files.
- `oliver_backup_user` has zero DDL, zero write, zero superuser, and zero `oliver_test` privileges.

---

## 10. Test Results

### 10.1 Executed and Passed (Static, Syntax, and Negative-Path Tests)

| Test | Command / Target | Result | Notes |
|:---|:---|:---:|:---|
| Bash syntax (`provision_backup_role.sh`) | `bash -n backend/scripts/provision_backup_role.sh` | **PASS** | `exit=0` |
| Bash syntax (`backup_postgres.sh`) | `bash -n backend/scripts/backup_postgres.sh` | **PASS** | `exit=0` (re-run after final edit) |
| Bash syntax (`verify_backup.sh`) | `bash -n backend/scripts/verify_backup.sh` | **PASS** | `exit=0` |
| LF line endings (all 3 `.sh` files) | Byte scan for `0x0D` (`CR`) | **PASS** | `has_CRLF=False` on all 3 |
| Error handling: unset password | `unset POSTGRES_BACKUP_PASSWORD; bash backend/scripts/backup_postgres.sh` | **PASS** | Failed closed with `FATAL BACKUP ERROR: POSTGRES_BACKUP_PASSWORD is not set.`; no secrets leaked |
| Error handling: short password (`<16` chars) | `POSTGRES_BACKUP_PASSWORD=shortpw123 bash backend/scripts/backup_postgres.sh` | **PASS** | Failed closed with length error; password NOT printed |
| Error handling: missing `pg_dump` on PATH | Valid-length password with no host `pg_dump` | **PASS** | Failed closed with `FATAL BACKUP ERROR: pg_dump is not available on PATH.`; password NOT printed |
| Error handling: missing archive in `verify_backup.sh` | `bash backend/scripts/verify_backup.sh backend/backups/nonexistent.dump` | **PASS** | Failed at `[LEVEL 1]` with `FAIL: Backup file does not exist` |

### 10.2 Deferred (Requires Running `oliver_postgres` Container)

- Live execution of `provision_backup_role.sh` against `oliver_postgres`
- `oliver_backup_user` authentication and least-privilege (`pg_roles` + denied DDL/DML) verification
- Live `pg_dump` backup creation, repeated execution, and collision prevention
- Live `pg_restore --list` archive readability check on a real `.dump` file
- Live verification that `oliver_app_user`, `oliver_migrator`, and `oliver_test_user` privileges remain unchanged

---

## 11. SQLite Preservation Evidence

Verified after all Stage 2.1A.6 edits:

| Database File | Size (Bytes) | Last Modified | Status |
|:---|:---:|:---|:---:|
| `database/oliver.db` | `192512` | `07-11-2026 19:38:26` | **UNTOUCHED** |
| `backend/oliver_dev.db` | `94208` | `07-11-2026 18:12:44` | **UNTOUCHED** |

---

## 12. PostgreSQL Database Preservation Evidence

- No Alembic commands (`upgrade`, `downgrade`, `stamp`) were executed.
- No application tables or schema objects were created or modified in `oliver_db`.
- No Docker containers or volumes (`oliver_postgres_data`) were restarted, modified, or pruned.

---

## 13. Git Status

`git status --short` at report creation:
```text
 M backend/.env.example
?? backend/scripts/backup_postgres.sh
?? backend/scripts/provision_backup_role.sh
?? backend/scripts/verify_backup.sh
?? docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md
?? docs/OLIVER_3_PHASE_2_1A6_POSTGRESQL_BACKUP_RECOVERY_IMPLEMENTATION_REPORT.md
```
*(Note: `backend/backups/.gitkeep` is ignored by root `.gitignore` rule `backups/`.)*  
No files were staged or committed.

---

## 14. Known Limitations

1. **Docker Desktop Offline:** `oliver_postgres` was not running during this session, so live database provisioning and backup execution could not be performed without violating the restriction against restarting Docker/PostgreSQL.
2. **Host `pg_dump` / `pg_restore` Availability:** `pg_dump` and `pg_restore` are not installed natively on the Windows host PATH; on Windows without `postgresql-client`, backups and `pg_restore --list` must be invoked via `docker exec` against `oliver_postgres` (documented in `docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`).

---

## 15. Outstanding Risks

1. **Live Role & Backup Unverified Against Cluster:** Until `provision_backup_role.sh`, `backup_postgres.sh`, and `verify_backup.sh` are executed against the live `oliver_postgres` container, runtime privilege enforcement and dump creation remain unverified at runtime.
2. **`.gitkeep` Ignored by `.gitignore`:** Because `.gitignore` ignores `backups/`, `backend/backups/.gitkeep` will not be tracked in Git unless `!backend/backups/.gitkeep` is added if desired; `backup_postgres.sh` handles this safely via `mkdir -p`.

---

## 16. Final Verdict

### **CONDITIONAL PASS**

Stage 2.1A.6 backup, verification, and recovery infrastructure is cleanly designed, implemented with strict least-privilege and credential-safety controls, syntax-validated, and documented. Live PostgreSQL runtime validation is deferred until Docker Desktop is started by the user.
