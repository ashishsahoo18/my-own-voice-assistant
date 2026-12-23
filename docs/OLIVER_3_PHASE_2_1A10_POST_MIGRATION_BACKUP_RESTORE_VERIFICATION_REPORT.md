# OLIVER 3.0 — Stage 2.1A.10: Post-Migration Backup & Isolated Recovery Verification Report

**Report Date:** 2026-12-05  
**Stage:** Phase 2.1 → Stage 2.1A.10 — Post-Migration Backup & Isolated Recovery Verification  
**Branch:** `main`  
**HEAD:** `6e6aa86` (`Stage 2.1A.9: PostgreSQL foundation final closure audit`)  
**Source Database:** `oliver_db` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Isolated Restore Target:** `oliver_restore_verify` (kept intact post-verification)  
**Alembic Revision:** `001_initial_schema`

---

## 1. Overall Verdict: **PASS**

A fresh post-migration logical backup (`oliver_db_backup_20261205T214042Z.dump`, `16,122` bytes) of migrated `oliver_db` (`001_initial_schema`) was created via `backend/scripts/backup_postgres.sh`, passed all three verification levels in `backend/scripts/verify_backup.sh` (`exit 0`), and restored cleanly (`pg_restore --exit-on-error`, `exit 0`) into the verified-empty isolated `oliver_restore_verify` database with **100% normalized schema, constraint, index, sequence, Alembic revision, and row-count parity** against `oliver_db`.

*(Explicit scope note: Because the five application tables in `oliver_db` currently contain `0` rows, this stage proves full post-migration schema recovery, constraint/FK/index recreation, `alembic_version` recovery, and empty-state consistency — not populated application row recovery.)*

---

## 2. Phase A — Preflight Results

Verified directly on live infrastructure prior to backup:

| Check | Observed Result | Status |
|---|---|---|
| Active Docker context | `desktop-linux` (`Server: 29.9.3`) | ✅ PASS |
| Container `oliver_postgres` | `44f1d071a3d4`, `postgres:16.8`, `Up 18 minutes (healthy)`, `127.0.0.1:5432->5432/tcp` | ✅ PASS |
| Named volume | `oliver_postgres_data -> /var/lib/postgresql/data` | ✅ PASS |
| Databases present | `oliver_db`, `oliver_test`, `oliver_restore_verify` | ✅ PASS |
| Runbook & scripts | Located `docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`, `backend/scripts/backup_postgres.sh`, `backend/scripts/verify_backup.sh` | ✅ PASS |

---

## 3. Production Database Inventory (`oliver_db`, Pre-Backup)

Queried directly as `postgres` on `oliver_db`:
- **PostgreSQL version:** `PostgreSQL 16.8 (Debian 16.8-1.pgdg120+1) on x86_64-pc-linux-gnu`
- **Alembic revision (`public.alembic_version`):** `001_initial_schema` (`1` row)
- **Public tables (`6`) & columns (`35`):** `users` (`8`), `conversations` (`5`), `messages` (`7`), `refresh_tokens` (`6`), `devices` (`8`), `alembic_version` (`1`)
- **Indexes (`18`):** `6` PK unique indexes (`*_pkey` / `alembic_version_pkc`) + `12` explicit `ix_*` indexes (`ix_users_id`, `ix_users_email` UNIQUE, `ix_conversations_id`, `ix_conversations_user_id`, `ix_refresh_tokens_id`, `ix_refresh_tokens_user_id`, `ix_refresh_tokens_token_hash` UNIQUE, `ix_devices_id`, `ix_devices_user_id`, `ix_messages_id`, `ix_messages_conversation_id`, `ix_messages_user_id`)
- **Constraints (`11`):** `6` PRIMARY KEY (`contype='p'`) + `5` FOREIGN KEY (`contype='f'`, all `ON DELETE CASCADE`)
- **Sequences (`0`):** `seq_count = 0`
- **Application row counts:** `users=0`, `conversations=0`, `messages=0`, `refresh_tokens=0`, `devices=0`

---

## 4. Phase B — Fresh Post-Migration Backup Details

Because `pg_dump` is not installed natively on the Windows host `PATH` (per `docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md` §2.2), `backend/scripts/backup_postgres.sh` was executed inside `oliver_postgres` (`pg_dump (PostgreSQL) 16.8`) using `POSTGRES_BACKUP_PASSWORD` passed strictly via process environment inheritance (`docker exec -e POSTGRES_BACKUP_PASSWORD`), using atomic `.tmp` staging before renaming and collision checking, then copied to `backend/backups/`.

- **Backup role:** `oliver_backup_user` targeting `oliver_db` on `127.0.0.1:5432` (`--format=custom --compress=9 --no-password`)
- **Script exit code:** `0`
- **Archive filename:** `oliver_db_backup_20261205T214042Z.dump`
- **Host archive path:** `backend/backups/oliver_db_backup_20261205T214042Z.dump`
- **Archive size:** `16,122` bytes
- **UTC timestamp / Local mtime:** `2026-12-05T21:40:42Z` / `05-12-2026 16:40:42`
- **Credentials exposed:** None.

---

## 5. Phase C — Three-Level Backup Verification Results (`verify_backup.sh`)

Executed `backend/scripts/verify_backup.sh` inside `oliver_postgres` against `oliver_db_backup_20261205T214042Z.dump` (`exit code: 0`):

| Level | Check | Observed Result | Status |
|---|---|---|---|
| **Level 1** | File existence & size (`>= 100` bytes) | Exists, `16,122` bytes | ✅ PASS |
| **Level 2** | `pg_restore --list` archive structure | Exited `0`; **`45` TOC items** (`TOC Entries: 50` in dump header) covering `SCHEMA public`, `6` `TABLE`, `6` `TABLE DATA`, `6` PK `CONSTRAINT`, `12` `INDEX`, `5` `FK CONSTRAINT`, ACLs & default ACLs | ✅ PASS |
| **Level 3** | Archive header magic bytes | `5047444d50` (`PGDMP`) — Valid custom-format archive | ✅ PASS |

---

## 6. Restore Target Emptiness Verification (`oliver_restore_verify`, Pre-Restore)

Directly inspected `oliver_restore_verify` across all non-system catalog categories before restoring:
- **Non-system schemas:** `public` only (`1` schema)
- **User tables:** `0` rows
- **Views:** `0` rows
- **Materialized views:** `0` rows
- **Sequences:** `0` rows
- **User functions/procedures:** `0` rows
- **`public.alembic_version`:** NULL (does not exist)

**Safety gate conclusion:** `oliver_restore_verify` was completely empty and safe for restoration.

---

## 7. Phase D — Restore Command & Exit Code

Executed against `oliver_restore_verify` (local container socket auth, zero credentials in CLI or logs):

```powershell
cmd /c "docker --context desktop-linux exec -i oliver_postgres pg_restore --username=postgres --dbname=oliver_restore_verify --no-owner --no-acl --exit-on-error --verbose < backend\backups\oliver_db_backup_20261205T214042Z.dump 2>&1"
```

- **Exit code:** `0` (`PG_RESTORE_EXIT:0`)
- **Errors / warnings:** None (`0` errors).
- **Verbose restore summary:** Created `SCHEMA "public"`, all `6` tables (`alembic_version`, `conversations`, `devices`, `messages`, `refresh_tokens`, `users`), processed data for all `6` tables, created all `6` PK constraints, created all `12` explicit indexes, and created all `5` FK constraints (`ON DELETE CASCADE`).

---

## 8. Phase E — Production vs. Restored Comparison (`oliver_db` vs. `oliver_restore_verify`)

Executed normalized catalog queries independently against `oliver_db` and `oliver_restore_verify`:

| Verification Item | Production (`oliver_db`) | Restored (`oliver_restore_verify`) | Exact Normalized Parity |
|---|---|---|---|
| **Database identity** | `oliver_db` | `oliver_restore_verify` | ✅ Isolated |
| **PostgreSQL version** | `PostgreSQL 16.8 (Debian 16.8-1.pgdg120+1)` | `PostgreSQL 16.8 (Debian 16.8-1.pgdg120+1)` | ✅ MATCH |
| **Public tables** | `6` (`alembic_version`, `conversations`, `devices`, `messages`, `refresh_tokens`, `users`) | `6` (same exact names) | ✅ `EXACT_MATCH=True` |
| **Alembic revision** | `001_initial_schema` | `001_initial_schema` | ✅ `EXACT_MATCH=True` |
| **Column definitions** | `35` columns (names, order, types, max lengths, nullability, defaults) | `35` columns (identical tuple list) | ✅ `EXACT_MATCH=True` |
| **PK & FK constraints** | `11` (`6` PK + `5` FK `ON DELETE CASCADE`) | `11` (identical `pg_get_constraintdef`) | ✅ `EXACT_MATCH=True` |
| **Indexes** | `18` (`6` PK + `12` explicit `ix_*`) | `18` (identical `indexdef`) | ✅ `EXACT_MATCH=True` |
| **Sequences** | `0` | `0` | ✅ `EXACT_MATCH=True` |
| **Row counts** | `alembic_version=1`, `users=0`, `conversations=0`, `messages=0`, `refresh_tokens=0`, `devices=0` | `alembic_version=1`, `users=0`, `conversations=0`, `messages=0`, `refresh_tokens=0`, `devices=0` | ✅ `EXACT_MATCH=True` |

---

## 9. Phase F — Preservation Checks (SQLite, Backups, PostgreSQL & Docker)

### SQLite Databases

| File | Baseline Size | Current Size | LastWriteTime | Status |
|---|---|---|---|---|
| `database/oliver.db` | `192,512` bytes | `192,512` bytes | `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes | `94,208` bytes | `07-11-2026 18:12:44` | ✅ UNTOUCHED |

### PostgreSQL Backup Archives (`backend/backups/`)

| File | Size | LastWriteTime | Status |
|---|---|---|---|
| `oliver_db_backup_20261125T211747Z.dump` | `2,530` bytes | `25-11-2026 16:17:47` | ✅ INTACT (Stage 2.1A.6) |
| `oliver_db_backup_20261202T210747Z.dump` | `2,530` bytes | `02-12-2026 16:07:47` | ✅ INTACT (Stage 2.1A.7C pre-migration) |
| `oliver_db_backup_20261205T214042Z.dump` | `16,122` bytes | `05-12-2026 16:40:42` | ✅ NEW & VERIFIED (Stage 2.1A.10 post-migration) |

### PostgreSQL & Docker State (Post-Restore)

- `oliver_postgres` (`44f1d071a3d4`, `postgres:16.8`): `Up 22 minutes (healthy)`, `127.0.0.1:5432->5432/tcp`; `oliver_postgres_data` attached.
- `oliver_db`: unchanged (`001_initial_schema`, `6` tables, `0` app rows; `oliver_app_user` maintains `SELECT`-only on `alembic_version` and `DELETE/INSERT/SELECT/UPDATE` on the 5 app tables).
- `oliver_test`: unchanged and unmigrated (`0` public tables).
- `oliver_restore_verify`: retained intentionally post-validation (`6` tables, `001_initial_schema`).

---

## 10. Phase G — Git Status & Diff-Check Results

- **Branch:** `main`
- **HEAD:** `6e6aa86` (`Stage 2.1A.9: PostgreSQL foundation final closure audit`)
- **`git diff --check`:** exited `0` (`DIFF_CHECK:0`)
- **`git check-ignore -v`:**
  - `backend/backups/oliver_db_backup_20261205T214042Z.dump` → `.gitignore:29:backups/`
  - `backend/.env` → `.gitignore:2:.env`
- **`git status --short` (post-report):**
  - `?? docs/OLIVER_3_PHASE_2_1A9B_DOCUMENTATION_COMMIT_REPORT.md` (pre-existing untracked report preserved)
  - `?? docs/OLIVER_3_PHASE_2_1A10_POST_MIGRATION_BACKUP_RESTORE_VERIFICATION_REPORT.md` (this report)
- **Zero tracked files modified; zero `git add`, commit, or push operations executed.**

---

## 11. Evidence Classification, Warnings & Limitations

- **Actual Runtime Evidence Executed in Stage 2.1A.10:** Live Docker/container/volume checks; live preflight queries on `oliver_db`; live emptiness gate queries on `oliver_restore_verify`; live `backup_postgres.sh` (`exit 0`, `16,122` B) and `verify_backup.sh` (`exit 0`, Levels 1–3, `45` TOC items); live `pg_restore --no-owner --no-acl --exit-on-error --verbose` (`exit 0`); live normalized schema/constraint/index/sequence/revision/row-count comparison between `oliver_db` and `oliver_restore_verify`; post-restore preservation and Git checks.
- **Static Inspection:** `docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`, `backend/scripts/backup_postgres.sh`, `backend/scripts/verify_backup.sh`, SQLite/backup file metadata, `.gitignore` rules.
- **Limitations / Scope Notes:**
  1. **Empty application tables:** `oliver_db` currently has `0` rows in `users`, `conversations`, `messages`, `refresh_tokens`, and `devices`. Populated-data backup/restore will need re-validation once application data exists.
  2. **Container tool execution:** `pg_dump` and `pg_restore` ran inside `oliver_postgres` (`postgres:16.8`) because Windows host `PATH` lacks native PostgreSQL client binaries.
  3. **`oliver_restore_verify` retained:** Preserved on `oliver_postgres` per Stage 2.1A.10 instructions pending separate cleanup authorization.

---

*End of Stage 2.1A.10 Post-Migration Backup & Isolated Recovery Verification Report — PASS; awaiting review and authorization.*
