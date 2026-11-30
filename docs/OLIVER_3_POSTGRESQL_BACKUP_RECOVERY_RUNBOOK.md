# OLIVER 3.0 — PostgreSQL Backup & Recovery Runbook

**Stage:** Phase 2.1 → Stage 2.1A.6 — PostgreSQL Backup, Recovery & Data Protection  
**Target Database:** `oliver_db` (PostgreSQL 16.8 in container `oliver_postgres`)  
**Backup Role:** `oliver_backup_user` (least-privilege logical backup identity)  
**Backup Format:** `pg_dump --format=custom --compress=9` (`.dump`)  

---

## 1. Compatibility & Prerequisites

- **PostgreSQL Version:** PostgreSQL `16.8` (container image `postgres:16.8`). `pg_dump` and `pg_restore` major version must be `>= 16` and match the target server major version.
- **Container & Volume:**
  - Container: `oliver_postgres` (must be running and healthy)
  - Persistent volume: `oliver_postgres_data`
- **Role Prerequisites:**
  - `oliver_backup_user` provisioned via `backend/scripts/provision_backup_role.sh` (non-superuser, `CONNECT` on `oliver_db`, `USAGE` on `public`, `SELECT` on all tables/sequences in `public`).
  - `oliver_migrator` (schema/database owner) or `postgres` (cluster admin) required for isolated restoration into a new temporary database.
- **Credential Storage:**
  - `POSTGRES_BACKUP_PASSWORD` (minimum 16 characters) must reside strictly in `backend/.env` (Git-ignored) or an interactive shell variable. Never hardcode or log credentials.

---

## 2. Creating a Backup

### 2.1 Using the Backup Script (Linux / Git Bash with `pg_dump` on PATH)

```bash
# Export POSTGRES_BACKUP_PASSWORD securely without echoing to terminal
export POSTGRES_BACKUP_PASSWORD="<your_backup_password>"
bash backend/scripts/backup_postgres.sh
unset POSTGRES_BACKUP_PASSWORD
```

### 2.2 Running via Docker Container (`oliver_postgres`) on Windows Host

If `pg_dump` is not installed natively on the Windows host, execute `pg_dump` inside the `oliver_postgres` container and stream/write to `backend/backups/` on the host:

```powershell
$ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$outFile = "backend/backups/oliver_db_backup_${ts}.dump"
$tmpFile = "${outFile}.tmp"

# Pass password via container env var without embedding in command arguments
docker exec -e PGPASSWORD="$env:POSTGRES_BACKUP_PASSWORD" oliver_postgres `
  pg_dump --host=127.0.0.1 --port=5432 --username=oliver_backup_user --dbname=oliver_db --format=custom --compress=9 --no-password > $tmpFile

if ($LASTEXITCODE -eq 0 -and (Get-Item $tmpFile).Length -ge 100) {
    Move-Item -Path $tmpFile -Destination $outFile
} else {
    Remove-Item -Path $tmpFile -ErrorAction SilentlyContinue
    Write-Error "Backup failed."
}
```

### 2.3 Safety Guarantees

- **Atomic writes:** Backups write to `*.dump.tmp` and rename to `*.dump` only after exit code `0` and minimum size validation (`>= 100` bytes).
- **No overwrites:** UTC timestamped filenames (`oliver_db_backup_YYYYMMDDTHHMMSSZ.dump`) plus an explicit collision guard prevent overwriting prior backups.
- **Retention policy:** Old backups are **never** automatically deleted. Recommended minimum retention: **7 daily backups**, plus pre-migration snapshots before every `alembic upgrade`.

---

## 3. Inspecting & Verifying a Backup (Without Restoring)

Before any restoration, inspect the archive with `verify_backup.sh` or `pg_restore --list`:

```bash
bash backend/scripts/verify_backup.sh backend/backups/oliver_db_backup_20261125T200000Z.dump
```

Or via `docker exec`:

```powershell
Get-Content -Raw -Encoding Byte "backend/backups/<file>.dump" | Out-Null
docker exec -i oliver_postgres pg_restore --list < "backend/backups/<file>.dump"
```

### Verification Distinctions

| Level | What Is Verified | What Is NOT Verified |
|:---|:---|:---|
| **File Created** | File exists on disk, non-zero size (`>= 100` bytes), valid timestamp | Archive structure or restore compatibility |
| **Archive Readable** | `PGDMP` header valid and `pg_restore --list` enumerates TOC objects | Actual SQL replay, constraints, or row counts |
| **Successfully Restored** | `pg_restore` completes with exit code `0` into a separate temporary DB | Application-level queries and Alembic head |
| **Functionally Verified** | Table counts, row counts, `alembic_version`, and constraints checked in temporary DB | — |

> [!IMPORTANT]
> Running `verify_backup.sh` (`pg_restore --list`) proves **archive readability only**, not full restore verification.

---

## 4. Safe Restoration Procedure (Isolated Temporary Database Only)

> [!CAUTION]
> **NEVER** restore directly over `oliver_db`, drop `oliver_db`, or overwrite the `oliver_postgres_data` Docker volume during verification or recovery staging.

### Step 1: Verify the Original Database Is Intact

Before touching anything, record the current state of `oliver_db`:

```bash
docker exec oliver_postgres psql -U postgres -d oliver_db -c "\dt"
docker exec oliver_postgres psql -U postgres -d oliver_db -c "SELECT version_num FROM alembic_version;"
```

### Step 2: Inspect the Backup Archive

```bash
bash backend/scripts/verify_backup.sh backend/backups/<backup_filename>.dump
```

Confirm exit code `0` and expected tables/objects in the table of contents.

### Step 3: Create an Isolated Temporary Database

Create a dedicated temporary database (never `oliver_db` or `oliver_test`):

```bash
docker exec oliver_postgres psql -U postgres -d postgres -c "CREATE DATABASE oliver_restore_verify WITH OWNER = oliver_migrator ENCODING = 'UTF8';"
```

### Step 4: Restore into the Temporary Database

```bash
docker exec -i oliver_postgres pg_restore \
  --username=postgres \
  --dbname=oliver_restore_verify \
  --no-owner \
  --role=oliver_migrator \
  --verbose < backend/backups/<backup_filename>.dump
```

### Step 5: Verify the Restored Temporary Database

1. Confirm all expected tables exist:
   ```bash
   docker exec oliver_postgres psql -U postgres -d oliver_restore_verify -c "\dt"
   ```
2. Confirm Alembic revision matches expected head:
   ```bash
   docker exec oliver_postgres psql -U postgres -d oliver_restore_verify -c "SELECT version_num FROM alembic_version;"
   ```
3. Compare row counts against `oliver_db` (read-only):
   ```bash
   docker exec oliver_postgres psql -U postgres -d oliver_restore_verify -c "SELECT schemaname, relname, n_live_tup FROM pg_stat_user_tables ORDER BY relname;"
   ```

### Step 6: Clean Up the Temporary Database After Verification

Only after verification is complete (and never targeting `oliver_db`):

```bash
docker exec oliver_postgres psql -U postgres -d postgres -c "DROP DATABASE IF EXISTS oliver_restore_verify;"
```

---

## 5. Handling Failed Restorations & Protecting `oliver_db`

- **If restoration into `oliver_restore_verify` fails:**
  1. Do **not** touch `oliver_db`.
  2. Capture the `pg_restore` stderr output and exit code.
  3. Drop only `oliver_restore_verify` (`DROP DATABASE IF EXISTS oliver_restore_verify;`).
  4. Verify `oliver_db` is still healthy and unmodified.
  5. Test an earlier timestamped `.dump` archive from `backend/backups/`.
- **Production cutover (disaster recovery only, when `oliver_db` itself is lost/corrupted):**
  1. Stop the FastAPI backend so no writes occur.
  2. Take an emergency safety backup of the current `oliver_db` (if readable) before any change.
  3. Restore into a fresh database (e.g., `oliver_db_recovered`), verify all tables, row counts, and `alembic_version`, re-apply `oliver_app_user` DML grants and `oliver_backup_user` SELECT grants, then perform an atomic rename under maintenance mode.
