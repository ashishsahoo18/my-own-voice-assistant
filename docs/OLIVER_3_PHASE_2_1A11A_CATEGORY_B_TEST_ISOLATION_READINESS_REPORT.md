# OLIVER 3.0 — Stage 2.1A.11A: Category B PostgreSQL Test Isolation Readiness Audit

**Audit Date:** 2026-12-05  
**Stage:** Phase 2.1A → Stage 2.1A.11A — Category B PostgreSQL Test Isolation Readiness Audit (Strictly Read-Only)  
**Branch:** `main`  
**HEAD:** `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`  
**Target Test Database:** `oliver_test` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Target Test Role:** `oliver_test_user`

---

## 1. Overall Verdict: **BLOCKED**

**Summary:** While `oliver_test` is cleanly isolated from `oliver_db` and genuinely empty (`0` tables), **two concrete blockers** prevent executing genuine Category B PostgreSQL tests against `oliver_test` without prior authorized corrections:

1. **`BLOCKER-01` — `backend/tests/conftest.py` Hardcodes `sqlite:///:memory:` for `test_engine` & `TestingSessionLocal`:** Even when `OLIVER_TEST_MODE=category_b` and `DATABASE_URL` points to `oliver_test`, `conftest.py:231-238,406-435` binds `init_test_db`, `db_session`, and `client`'s `get_db` override to `sqlite:///:memory:` — meaning all 14 tests would still run their SQL queries against in-memory SQLite rather than `oliver_test`.
2. **`BLOCKER-02` — `oliver_migrator` Lacks Schema Privileges on `oliver_test.public`:** Live catalog inspection proves `oliver_test.public` is owned exclusively by `oliver_test_user`, with `oliver_migrator` having `USAGE=false` and `CREATE=false` on `oliver_test.public` (so `alembic upgrade head` as `oliver_migrator` would fail unless either `oliver_test_user` runs the test migration via an ephemeral `MIGRATION_DATABASE_URL` shell override or explicit schema grants are added).

---

## 2. Git State (Directly Verified)

- **Branch:** `main`
- **HEAD:** `6e6aa8674cb53e58b0a819b3875bf1859dad6da3` (`Stage 2.1A.9: PostgreSQL foundation final closure audit`)
- **`git diff --check`:** exited `0`
- **Tracked modified files:** `0`
- **Untracked documentation files (preserved):**
  - `docs/OLIVER_3_COMPLETE_PROJECT_CURRENT_STATE_AUDIT.md`
  - `docs/OLIVER_3_COMPLETE_PROJECT_REMAINING_WORK_ROADMAP.md`
  - `docs/OLIVER_3_PHASE_2_1A9B_DOCUMENTATION_COMMIT_REPORT.md`
  - `docs/OLIVER_3_PHASE_2_1A10_POST_MIGRATION_BACKUP_RESTORE_VERIFICATION_REPORT.md`
  - `docs/OLIVER_3_PHASE_2_1A11A_CATEGORY_B_TEST_ISOLATION_READINESS_REPORT.md` (this report)
- **Ignore checks (`git check-ignore -v`):**
  - `backend/.env` → `.gitignore:2:.env`
  - `backend/backups/oliver_db_backup_20261205T214042Z.dump` → `.gitignore:29:backups/`

---

## 3. PostgreSQL Health (Live Read-Only Check)

- **Container:** `oliver_postgres` (`44f1d071a3d4`, `postgres:16.8`, `Up (healthy)`, `127.0.0.1:5432->5432/tcp`, `oliver_postgres_data` attached).
- **`oliver_db`:** Alembic revision `001_initial_schema`, `6` public tables (`0` app rows).
- **`oliver_restore_verify`:** Retained from Stage 2.1A.10 (`6` tables, `001_initial_schema`).

---

## 4. Test Database Identity (`oliver_test`, Live Read-Only Check)

Verified directly via `psql -U postgres -d oliver_test`:
- **Database owner:** `oliver_migrator` *(required by `conftest.py:369`)*
- **Non-system schemas:** `public` only (`1` schema)
- **Public schema owner:** `oliver_test_user` *(required by `conftest.py:383`)*
- **Tables:** `0` rows
- **Sequences:** `0` rows
- **`public.alembic_version`:** NULL (does not exist — genuinely empty and unmigrated)

---

## 5. Role & Permission Findings (Live Catalog Queries)

| Check | Live Observed Value | Assessment |
|---|---|---|
| `oliver_test_user` attributes | `rolsuper=f, rolcreatedb=f, rolcreaterole=f, rolreplication=f, rolbypassrls=f, rolcanlogin=t, rolconnlimit=10` | ✅ Least privilege |
| `oliver_test_user` on `oliver_test` | `CONNECT=t, CREATE=f`; schema `public`: `owner=oliver_test_user, USAGE=t, CREATE=t` | ✅ Ready for `oliver_test` DDL/DML |
| `oliver_test_user` on `oliver_db` | `CONNECT=f, CREATE=f` (also cross-DB queries rejected by PostgreSQL) | ✅ Isolated from production |
| `oliver_test_user` on `oliver_restore_verify` | `CONNECT=t, CREATE=f` | ⚠️ Default `PUBLIC` `CONNECT` on temp DB *(mitigated by `conftest.py` URL guard)* |
| `oliver_app_user` on `oliver_test` | `CONNECT=f, CREATE=f` | ✅ Isolated from test DB |
| `oliver_migrator` on `oliver_test` | `CONNECT=t, CREATE=t` (owner); schema `public`: **`USAGE=f, CREATE=f`** | ❌ **`BLOCKER-02` for `oliver_migrator` running `alembic upgrade` on `oliver_test`** |
| `PUBLIC` on `oliver_test` / `oliver_db` | `CONNECT=f` on both DBs; `USAGE=f, CREATE=f` on `oliver_test.public` | ✅ Restricted |
| Default privileges (`\ddp+` in `oliver_test`) | `0` rows | ✅ Clean |

---

## 6. Category A Isolation (Static Inspection)

- In `backend/tests/conftest.py:150-212`, `OLIVER_TEST_MODE=category_a` requires a SQLite URL (defaults to `sqlite:///:memory:`), validates it via `_validate_sqlite_url()` (forbids `uri=true`, UNC/ADS/DOS paths, or files outside `backend/tests/.tmp`), sets `os.environ["DATABASE_URL"]` before `Settings()` initializes, and re-verifies `app_engine.url` in `pytest_sessionstart()` (`lines 268-301`).
- No `pytest.ini` or `pyproject.toml` exists; test isolation relies entirely on `backend/tests/conftest.py`.
- `backend/app/core/database.py` does not auto-fallback from Category B; `Settings()` honors `os.environ["DATABASE_URL"]` over `backend/.env`.

---

## 7. Category B Routing & Fixture Inspection (`BLOCKER-01`)

Inspected `backend/tests/conftest.py` (`lines 118-435`), `backend/alembic/env.py`, and all 4 test modules:

1. **Pre-import guard (`lines 118-212`):** Enforces `OLIVER_TEST_MODE=category_b`, driver `postgresql+psycopg`, database `oliver_test`, user `oliver_test_user`, host `127.0.0.1` or `localhost`, port `5432`, no query params. Fails closed before importing `backend.app.*`.
2. **`pytest_sessionstart()` (`lines 303-387`):** Connects to `app_engine` (`oliver_test`) and asserts `current_database()='oliver_test'`, `current_user='oliver_test_user'`, `session_user='oliver_test_user'`, not superuser, not `pg_database_owner`, `transaction_read_only='off'`, `db_owner='oliver_migrator'`, `schema_owner='oliver_test_user'`.
3. **CRITICAL GAP (`BLOCKER-01`, `lines 231-238, 405-435`):**
   - `TEST_DB_URL = "sqlite:///:memory:"` is hardcoded unconditionally.
   - `test_engine` and `TestingSessionLocal` always bind to `sqlite:///:memory:`, **never** to `app_engine` (`oliver_test`)!
   - `init_test_db()` runs `Base.metadata.create_all/drop_all(bind=test_engine)` on `:memory:`.
   - `client` fixture (`lines 424-435`) overrides `get_db` with `db_session` (`:memory:`), while `TestClient(app)` runs `app` startup `_verify_startup_schema()` against `app_engine` (`oliver_test`), expecting `alembic_version == '001_initial_schema'`.
   - **Impact:** Without fixing `conftest.py`, running Category B tests would execute `0` application queries or writes against PostgreSQL `oliver_test`!
4. **Migration URL independence (`backend/alembic/env.py:27-54`):** `get_migration_url()` checks `os.environ["MIGRATION_DATABASE_URL"]` first, then `backend/.env` (`oliver_migrator` → `oliver_db`). Test fixtures do **not** read `MIGRATION_DATABASE_URL`, and `backend/.env` has `POSTGRES_TEST_PASSWORD` (`len=43`) present.

---

## 8. Exact Proposed Test Migration Command (After Authorization)

Because `oliver_migrator` lacks `USAGE/CREATE` on `oliver_test.public` (`BLOCKER-02`) while `oliver_test_user` **owns** `oliver_test.public` and has `CONNECT=false` on `oliver_db`:

- **Recommended option (uses ephemeral OS env override in shell, leaves `backend/.env` untouched, preserves `oliver_test_user` table ownership):**
  ```powershell
  # Password loaded strictly in memory from backend/.env POSTGRES_TEST_PASSWORD (never printed)
  $env:MIGRATION_DATABASE_URL = "postgresql+psycopg://oliver_test_user:<POSTGRES_TEST_PASSWORD>@127.0.0.1:5432/oliver_test"
  python -m alembic -c backend/alembic.ini upgrade head
  Remove-Item Env:MIGRATION_DATABASE_URL
  ```
- **Why this is safest:** `oliver_test_user` cannot connect to `oliver_db`, already owns `oliver_test.public` (`conftest.py:383`), and no roles/permissions need to be widened. (If `oliver_migrator` is instead preferred, `GRANT USAGE, CREATE ON SCHEMA public TO oliver_migrator` on `oliver_test` plus `TRUNCATE`-based cleanup in `conftest.py` would be required first.)

---

## 9. Exact Proposed Category B Test Command (Only After `BLOCKER-01` & Migration Resolved)

```powershell
# Password loaded strictly in memory from backend/.env POSTGRES_TEST_PASSWORD (never printed)
$env:OLIVER_TEST_MODE = "category_b"
$env:DATABASE_URL = "postgresql+psycopg://oliver_test_user:<POSTGRES_TEST_PASSWORD>@127.0.0.1:5432/oliver_test"
python -m pytest backend/tests -v
Remove-Item Env:OLIVER_TEST_MODE, Env:DATABASE_URL
```

---

## 10. Expected Database Writes & Test Suite Inventory (`14` Tests)

Inspected all 4 test modules in `backend/tests/` (`14` tests total, all using `client` and/or `db_session` with `MockAIProvider`):

| Module | Tests (`14`) | Expected DB Writes (When Wired to `oliver_test`) | Production Risk |
|---|---|---|---|
| `test_auth.py` | `7` (`test_register_success`, `test_register_duplicate_email`, `test_login_success_and_profile`, `test_login_wrong_password`, `test_unauthorized_access`, `test_update_preferences`, `test_rate_limiting_enforced`) | `INSERT`/`SELECT`/`UPDATE` on `users`, `refresh_tokens` (`test_rate_limiting_enforced` inserts up to `10–15` test users before 429) | None (isolated to `oliver_test`) |
| `test_endpoints.py` | `3` (`test_health_endpoint`, `test_welcome_endpoint`, `test_chat_and_conversation_continuation`) | `SELECT 1` health check; `INSERT`/`SELECT` on `users`, `refresh_tokens`, `conversations`, `messages` | None |
| `test_isolation.py` | `1` (`test_cross_user_isolation_conversations_and_devices`) | `INSERT`/`SELECT` on `users`, `refresh_tokens`, `conversations`, `messages`, `devices` (User A & User B isolation) | None |
| `test_tokens.py` | `3` (`test_token_refresh_and_rotation`, `test_expired_refresh_token`, `test_logout_revokes_token`) | `INSERT`/`SELECT`/`UPDATE` on `users`, `refresh_tokens` (rotation, reuse mass-revoke, expiry update, logout) | None |

- **Tests requiring special cleanup note:** None require manual/external cleanup if `init_test_db` cleans up between tests. Note that `test_rate_limiting_enforced` toggles `limiter.enabled = True` and resets `False` in `finally:` (rate-limit in-memory storage should not retain state into subsequent tests).

---

## 11. Test Cleanup Strategy

- **Current behavior (`conftest.py:405-411`):** `init_test_db` runs `Base.metadata.create_all(bind=test_engine)` / `Base.metadata.drop_all(bind=test_engine)` per test on `sqlite:///:memory:`.
- **Required Category B cleanup strategy (once `BLOCKER-01` is fixed):**
  - Keep `alembic_version` intact (created by `alembic upgrade head` on `oliver_test`) so `_verify_startup_schema()` passes on every `TestClient(app)` lifespan startup.
  - Between tests (`init_test_db` setup/teardown on `oliver_test`), execute `TRUNCATE TABLE messages, refresh_tokens, devices, conversations, users RESTART IDENTITY CASCADE;` (or ordered `DELETE`s) as `oliver_test_user` instead of `drop_all()`, ensuring tests are 100% repeatable and leave `oliver_test` schema clean at `001_initial_schema` with `0` leftover rows.

---

## 12. Production Isolation Evidence

- **`oliver_test_user` cannot touch `oliver_db`:** Live `has_database_privilege('oliver_test_user', 'oliver_db', 'CONNECT')` = `false`.
- **`oliver_app_user` cannot touch `oliver_test`:** Live `has_database_privilege('oliver_app_user', 'oliver_test', 'CONNECT')` = `false`.
- **Dual-layer `conftest.py` abort:** Both pre-import validation (`lines 118-204`) and `pytest_sessionstart()` (`lines 303-387`) hard-abort if `DATABASE_URL` or live PostgreSQL `current_database()`/`current_user` is anything other than `oliver_test` + `oliver_test_user`.

---

## 13. SQLite Preservation Evidence

| File | Baseline Size | Current Size | LastWriteTime | Status |
|---|---|---|---|---|
| `database/oliver.db` | `192,512` bytes | `192,512` bytes | `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes | `94,208` bytes | `07-11-2026 18:12:44` | ✅ UNTOUCHED |

---

## 14. Separate SQLite Defect Findings (`idx_reminders_lease`)

- Inspected `docs/OLIVER_3_PHASE_2A1_ACCEPTANCE_REPORT.md` (§3, lines 49–64): `database/oliver.db` has a pre-existing B-tree corruption in index `idx_reminders_lease` (`Tree 47 page 47: btreeInitPage() returns error code 11`); `reminders` has `0` rows and `messages` (`8` rows) is readable.
- **Impact on Category B PostgreSQL testing:** **NONE.** `database/oliver.db` is the desktop local SQLite file (separate tables, separate process) and is never touched by `backend/tests/` or `oliver_test`. No repair was performed.

---

## 15. Evidence Classification, Risks & Required Corrections

### Evidence Classification
- **Live Read-Only Runtime Evidence:** `oliver_postgres` health, `oliver_test` emptiness (`0` schemas/tables/sequences beyond `public`), `oliver_db` revision (`001_initial_schema`), live `pg_roles`/`pg_database`/`pg_namespace`/`has_*_privilege`/`\ddp+` for `oliver_test_user`/`oliver_migrator`/`oliver_app_user`/`public`, redacted `backend/.env` keys, SQLite & backup file metadata, Git state.
- **Static Inspection:** `backend/tests/conftest.py`, all 4 `backend/tests/test_*.py` files, `backend/alembic/env.py`, `docs/OLIVER_3_PHASE_2A1_ACCEPTANCE_REPORT.md`, `docs/OLIVER_3_PHASE_2_1A0_FINAL_IMPLEMENTATION_VERIFICATION_AUDIT.md`.

### Required Corrections Before Stage 2.1A.11 Execution
1. **Fix `BLOCKER-01` in `backend/tests/conftest.py`:** Bind `test_engine` and `TestingSessionLocal` to `app_engine` when `_EXPECTED_TEST_MODE == "category_b"`, and use table `TRUNCATE` (preserving `alembic_version`) in `init_test_db` for Category B while keeping Category A (`sqlite:///:memory:`) unchanged.
2. **Resolve `BLOCKER-02` for `oliver_test` migration:** Authorize running `alembic upgrade head` against `oliver_test` via an ephemeral `MIGRATION_DATABASE_URL` env override as `oliver_test_user` (since `oliver_test_user` owns `oliver_test.public`), **or** authorize granting `USAGE, CREATE` on `oliver_test.public` to `oliver_migrator`.
3. *(Optional housekeeping)* Revoke `PUBLIC` `CONNECT` on `oliver_restore_verify` (`REVOKE ALL ON DATABASE oliver_restore_verify FROM PUBLIC;`) if `oliver_restore_verify` continues to be retained.

---

## 16. Exact Next Authorization Required

Authorize **Stage 2.1A.11B / Stage 2.1A.11**:
1. Updating `backend/tests/conftest.py` so Category B (`OLIVER_TEST_MODE=category_b`) binds `test_engine` / `TestingSessionLocal` to `app_engine` (`oliver_test`) and truncates the 5 app tables between tests (keeping Category A `sqlite:///:memory:` untouched).
2. Migrating `oliver_test` only to `001_initial_schema` using `oliver_test_user` via ephemeral `MIGRATION_DATABASE_URL` shell override.
3. Executing both Category A (`14/14` SQLite in-memory) and Category B (`14/14` PostgreSQL `oliver_test`) test suites and verifying `oliver_db` & SQLite files remain completely untouched.

---

*End of Stage 2.1A.11A Category B PostgreSQL Test Isolation Readiness Audit — Strictly read-only; stopped pending authorization.*
