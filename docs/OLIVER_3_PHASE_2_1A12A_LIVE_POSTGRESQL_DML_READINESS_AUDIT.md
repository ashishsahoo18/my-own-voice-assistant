# OLIVER 3.0 — Stage 2.1A.12A: Live PostgreSQL DML & Transaction Validation Readiness Audit

**Audit Date:** 2026-12-05  
**Stage:** Phase 2.1A → Stage 2.1A.12A — Live PostgreSQL DML & Transaction Validation Readiness Audit (Strictly Read-Only)  
**Branch:** `main`  
**HEAD:** `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`  
**Production Target Under Review:** `oliver_db` (`PostgreSQL 16.8` in container `oliver_postgres`)  
**Runtime Identity Under Review:** `oliver_app_user`  
**Alembic Revision:** `001_initial_schema`

---

## 1. Scope, Authorization & Final Verdict

This audit was executed **strictly read-only** (`0` DML writes, `0` DDL, `0` migrations, `0` write tests, `0` role/config/code edits).

### Final Verdict: **READY WITH CONDITIONS**

`oliver_db` (`001_initial_schema`, `0` application rows, `0` sequences), `oliver_app_user` (`SEC-09` enforced), `oliver_test` (Category B verified), and existing post-migration backup `oliver_db_backup_20261205T214042Z.dump` are all in a valid state for Stage 2.1A.12B execution, **subject to these conditions**:
1. **Explicit Stage 2.1A.12B execution authorization** is required before executing any DML against `oliver_db`.
2. **Outer-transaction `ROLLBACK` isolation (`conn.begin()` + `Session(bind=conn, join_transaction_mode="create_savepoint")`)** should be used on `oliver_db` so that `INSERT`, `SELECT`, `UPDATE`, `DELETE`, `ON DELETE CASCADE`, and negative privilege/FK `SAVEPOINT` checks execute natively in PostgreSQL without leaving committed records or needing post-hoc cleanup. *(If a committed canary + cleanup cycle is additionally desired, it must require explicit authorization and unique canary identifiers.)*
3. **Production services/routers that call `db.commit()` directly** should remain tested end-to-end in Category B (`oliver_test`) unless run inside an outer-rolled-back `create_savepoint` session.

---

## 2. Git & Preservation Baseline (Phase A — Directly Verified)

- **Branch / HEAD:** `main` @ `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`
- **`git diff --check`:** exited `0` (`DIFF_CHECK:0`)
- **Modified tracked files (`1`, intended Stage 2.1A.11 change):** `backend/tests/conftest.py` (`+84 / -12` lines, verified via `git diff`)
- **Untracked documentation files (preserved):**
  - `docs/OLIVER_3_COMPLETE_PROJECT_CURRENT_STATE_AUDIT.md`
  - `docs/OLIVER_3_COMPLETE_PROJECT_REMAINING_WORK_ROADMAP.md`
  - `docs/OLIVER_3_PHASE_2_1A9B_DOCUMENTATION_COMMIT_REPORT.md`
  - `docs/OLIVER_3_PHASE_2_1A10_POST_MIGRATION_BACKUP_RESTORE_VERIFICATION_REPORT.md`
  - `docs/OLIVER_3_PHASE_2_1A11A_CATEGORY_B_TEST_ISOLATION_READINESS_REPORT.md`
  - `docs/OLIVER_3_PHASE_2_1A11_CATEGORY_B_POSTGRESQL_TEST_ISOLATION_EXECUTION_REPORT.md`
  - `docs/OLIVER_3_PHASE_2_1A12A_LIVE_POSTGRESQL_DML_READINESS_AUDIT.md` (this report)

### SQLite & Backup Archives

| Artifact | Size | LastWriteTime | Status |
|---|---|---|---|
| `database/oliver.db` | `192,512` bytes | `07-11-2026 19:38:26` | ✅ UNTOUCHED |
| `backend/oliver_dev.db` | `94,208` bytes | `07-11-2026 18:12:44` | ✅ UNTOUCHED |
| `backend/backups/oliver_db_backup_20261125T211747Z.dump` | `2,530` bytes | `25-11-2026 16:17:47` | ✅ INTACT |
| `backend/backups/oliver_db_backup_20261202T210747Z.dump` | `2,530` bytes | `02-12-2026 16:07:47` | ✅ INTACT |
| `backend/backups/oliver_db_backup_20261205T214042Z.dump` | `16,122` bytes | `05-12-2026 16:40:42` | ✅ INTACT |

---

## 3. PostgreSQL Role & Permission Findings (Phase B — Live Catalog Queries)

| Role | Flags (`super/createdb/createrole/repl/bypassrls/login`) | `connlimit` | `oliver_db` `CONNECT` | `oliver_test` `CONNECT` | `oliver_db.public` (`USAGE/CREATE`) |
|---|---|---:|---|---|---|
| `oliver_app_user` | `f / f / f / f / f / t` | `20` | **`t`** | **`f`** | **`t / f`** (No `CREATE`) |
| `oliver_test_user` | `f / f / f / f / f / t` | `10` | **`f`** | **`t`** | `f / f` *(owns `oliver_test.public`)* |
| `oliver_migrator` | `f / f / f / f / f / t` | `2` | `t` (Owner `CTc`) | `t` (Owner `CTc`) | `t / t` (Owner) |
| `oliver_backup_user` | `f / f / f / f / f / t` | `1` | `t` | `f` | `t / f` |

- **`oliver_app_user` table privileges on `oliver_db` (`information_schema.role_table_grants` & `has_table_privilege`):**
  - `users`, `conversations`, `messages`, `refresh_tokens`, `devices`: `DELETE, INSERT, SELECT, UPDATE`
  - `alembic_version`: **`SELECT=t`, `INSERT=f`, `UPDATE=f`, `DELETE=f`, `TRUNCATE=f`** (`SEC-09` verified)
- **`oliver_backup_user` table privileges on `oliver_db`:** `SELECT` only across all `6` tables.
- **`PUBLIC` pseudo-role:** `CONNECT=f` on `oliver_db` and `oliver_test`; `USAGE=f, CREATE=f` on `oliver_db.public`; `0` table grants on `oliver_db`.
- **`oliver_restore_verify` ACL observation (documented, unmodified):** `datacl` is empty (default PostgreSQL `PUBLIC` `CONNECT`), so `pub_conn=t`, `app_conn=t`, `test_conn=t`. Does not affect `oliver_db` or `oliver_test`.

---

## 4. Schema, ORM Parity & Constraint Inventory (Phase C)

Verified across `backend/alembic/versions/001_initial_schema.py`, all 5 ORM models (`backend/app/models/*.py`), `backend/app/core/database.py`, and live `oliver_db` catalogs:

- **Revision:** `001_initial_schema` (`1` row in `alembic_version`)
- **Tables (`6`):** `users` (`8` cols), `conversations` (`5` cols), `refresh_tokens` (`6` cols), `devices` (`8` cols), `messages` (`7` cols), `alembic_version` (`1` col) → **`35` total columns**.
- **Sequences:** **`0`** (all primary keys are `VARCHAR(36)` string UUIDs generated by `lambda: str(uuid.uuid4())` in ORM defaults — **zero non-transactional sequence counter drift occurs on PostgreSQL `ROLLBACK`**).
- **Nullability & Defaults:**
  - Only `messages.latency_ms` (`double precision`) is `nullable=True`; all other `34` columns are `NOT NULL`.
  - All server `column_default` values are `None`; defaults (`uuid4`, `"OLIVER User"`, `"New Chat"`, `"desktop"`, `"windows"`, `"3.0.0"`, `preferences` JSON, `is_active=True`, `revoked=False`, UTC `datetime.now(timezone.utc)`) are Python-side SQLAlchemy defaults/callables.
- **Primary Keys (`6`):** `users_pkey (id)`, `conversations_pkey (id)`, `refresh_tokens_pkey (id)`, `devices_pkey (id)`, `messages_pkey (id)`, `alembic_version_pkc (version_num)`.
- **Foreign Keys (`5`, all `ON DELETE CASCADE`):**
  - `conversations.user_id -> users.id ON DELETE CASCADE` (`conversations_user_id_fkey`)
  - `devices.user_id -> users.id ON DELETE CASCADE` (`devices_user_id_fkey`)
  - `refresh_tokens.user_id -> users.id ON DELETE CASCADE` (`refresh_tokens_user_id_fkey`)
  - `messages.conversation_id -> conversations.id ON DELETE CASCADE` (`messages_conversation_id_fkey`)
  - `messages.user_id -> users.id ON DELETE CASCADE` (`messages_user_id_fkey`)
- **Indexes (`18` total):** `6` PK unique indexes + `2` unique indexes (`ix_users_email`, `ix_refresh_tokens_token_hash`) + `10` non-unique indexes (`ix_users_id`, `ix_conversations_id`, `ix_conversations_user_id`, `ix_devices_id`, `ix_devices_user_id`, `ix_refresh_tokens_id`, `ix_refresh_tokens_user_id`, `ix_messages_id`, `ix_messages_conversation_id`, `ix_messages_user_id`).

---

## 5. Existing CRUD / API Implementation Findings

Inspected `backend/app/core/database.py`, `backend/app/services/{auth_service,chat_service}.py`, and `backend/app/routers/{auth,chat,devices,user,health,welcome}.py`:
- `backend/app/core/database.py` creates `engine` with `QueuePool` (`pool_size=5, max_overflow=10, pool_timeout=30, pool_recycle=1800, pool_pre_ping=True, connect_timeout=10`), `SessionLocal(autocommit=False, autoflush=False)`, and `get_db()` closing sessions in `finally:`.
- `AuthService`, `ChatService`, `devices.py`, and `user.py` all call `db.commit()` internally (`auth_service.py:46,85,111,127,138,156`; `chat_service.py:90,101,115`; `devices.py:42,56`; `user.py:49`).
- **Implication for Stage 2.1A.12B:** Calling service/router methods with a standard `SessionLocal()` would **persistently commit** records to `oliver_db`. Wrapping `Session` on a single `conn = engine.connect()` with `outer_tx = conn.begin()` and `join_transaction_mode="create_savepoint"` converts inner `db.commit()` / `db.rollback()` into `SAVEPOINT`s so `outer_tx.rollback()` leaves `oliver_db` untouched.
- Note: `devices.py` and `user.py` currently have no `DELETE` routes; `DELETE` and `ON DELETE CASCADE` on PostgreSQL can be validated cleanly via direct SQLAlchemy ORM/Core `DELETE` inside the rolled-back transaction.

---

## 6. Proposed DML, Foreign-Key, Transaction & Least-Privilege Validation Plan (Phase D)

All `oliver_db` probes below are designed to execute as **`oliver_app_user`** using a non-secret canary marker (e.g., `dml_canary_2_1a12_<uuid>@oliver-canary.invalid`, dummy non-secret hash strings like `"canary_not_a_real_password_hash"` and fixed 64-char hex `"0"*64`, never real user data or credentials) inside `outer_tx = conn.begin()` followed unconditionally by `outer_tx.rollback()` in `finally:`:

### A. INSERT, SELECT, UPDATE & DELETE Plan (`oliver_db`, Rolled Back)
1. **Users:** `INSERT` synthetic `User`, `flush()`, `SELECT` back verifying `id`, `email`, `is_active=True`, timezone-aware `created_at`/`updated_at`; `UPDATE` `full_name` & `preferences`, verify updated value.
2. **Conversations:** `INSERT` `Conversation(user_id=user.id, title="Canary Conv")`, `SELECT` back.
3. **Messages:** `INSERT` `Message(conversation_id=conv.id, user_id=user.id, role="user", content="Canary ping", latency_ms=None)` and assistant `Message(..., latency_ms=12.5)`, `SELECT` back verifying `None` and `float` persistence.
4. **Devices:** `INSERT` `Device(user_id=user.id, device_name="CanaryWin", device_type="desktop", platform="windows", client_version="3.0.0")`, `UPDATE` `last_active_at`, `SELECT` back.
5. **Refresh Tokens:** `INSERT` `RefreshToken(user_id=user.id, token_hash=<64-char non-secret hex>, expires_at=..., revoked=False)`, `UPDATE` `revoked=True`, `SELECT` back.

### B. Foreign-Key & Cascade Plan
1. **Valid ownership chain:** Verify `User -> Conversation -> Message` (dual FK) + `Device` + `RefreshToken` flush cleanly.
2. **Invalid FK rejection (`SAVEPOINT`):** Attempt `Conversation` with nonexistent `user_id` and `Message` with nonexistent `conversation_id` inside `with db.begin_nested():`; verify `sqlalchemy.exc.IntegrityError` (`ForeignKeyViolation`) is raised and `SAVEPOINT` rolls back without poisoning `outer_tx`.
3. **Unique index violation (`SAVEPOINT`):** Attempt duplicate `User.email` and duplicate `RefreshToken.token_hash`; verify `IntegrityError` (`UniqueViolation`).
4. **PostgreSQL native `ON DELETE CASCADE`:** Execute raw SQL `DELETE FROM public.users WHERE id = :uid` (bypassing SQLAlchemy Python ORM cascade) and verify `conversations`, `messages`, `devices`, and `refresh_tokens` all cascade-delete to `0` matching rows on PostgreSQL!

### C. Transaction, Rollback, Session & Pool Recovery Plan
1. **Explicit rollback:** Insert canary `User`, `flush()`, `db.rollback()` (to savepoint / transaction), assert `SELECT` returns `0` rows.
2. **Constraint-violation rollback recovery:** After `IntegrityError` inside `SAVEPOINT`, verify subsequent `SELECT 1` and DML succeed in the same session.
3. **Outer rollback proof:** After `outer_tx.rollback()`, open a **fresh** `Session` via `get_db()` and verify all 5 app tables still have `0` rows.
4. **Session closure & pool recovery:** Verify `engine.pool.checkedout() == 0` after `get_db()` generator exhaustion and after deliberate exception rollback; verify `engine.dispose()` cleanly releases pool connections.

### D. Least-Privilege Enforcement Plan (`oliver_app_user`)
1. **App DML succeeds:** Covered by (A).
2. **DDL denied (`SAVEPOINT`):** Attempt `CREATE TABLE public._dml_audit_denied (id int);` → expect `InsufficientPrivilege` (`ProgrammingError`).
3. **`alembic_version` `SELECT` succeeds:** `SELECT version_num FROM public.alembic_version;` → `'001_initial_schema'`.
4. **`alembic_version` DML denied (`SAVEPOINT`s):** Attempt `INSERT`, `UPDATE`, and `DELETE` on `public.alembic_version` → each must raise `InsufficientPrivilege`.
5. **Cross-DB denial:** Attempt `create_engine` connecting as `oliver_app_user` to `oliver_test` → expect `OperationalError` (permission denied for database `oliver_test`).

---

## 7. Test Strategy: Category B (`oliver_test`) vs. `oliver_db` (Phase E)

| Check Type | Recommended Target | Rationale |
|---|---|---|
| Full API / FastAPI `TestClient` + `AuthService` / `ChatService` multi-`commit()` tests, rate limits, reuse detection | **Category B (`oliver_test`)** | Already verified (`14/14` passing in Stage 2.1A.11); safely commits and truncates/deletes without touching `oliver_db`. |
| Direct SQLAlchemy `Session` DML, `ON DELETE CASCADE`, `SAVEPOINT` rollback, `QueuePool` recovery, `oliver_app_user` privilege denial (`DDL` + `alembic_version`) on **actual production role & DB** | **`oliver_db` (Stage 2.1A.12B)** via `outer_tx.rollback()` + `join_transaction_mode="create_savepoint"` | Proves real `oliver_app_user` DML & `SEC-09` behavior on `oliver_db` with **0 committed rows** and **0 changes** to `conftest.py` or production code. |

---

## 8. Production Safety & Recovery Review (Phase F — Live Read-Only State)

- **`oliver_db`:** `001_initial_schema`, `6` tables, `0` rows in all 5 app tables (`1` in `alembic_version`). Covered by verified post-migration backup `backend/backups/oliver_db_backup_20261205T214042Z.dump` (`16,122` bytes).
- **`oliver_test`:** `001_initial_schema`, `6` tables, `0` rows in all 5 app tables (`1` in `alembic_version`); `oliver_test_user` `USAGE=t, CREATE=t`.
- **`oliver_restore_verify`:** `001_initial_schema`, `6` tables, intact.
- **No new backup required** before an `outer_tx.rollback()`-only Stage 2.1A.12B run because `oliver_db` has `0` app rows unchanged since `oliver_db_backup_20261205T214042Z.dump`. *(If committed canary writes on `oliver_db` were ever authorized, verify `oliver_db` returns to `0` rows afterward.)*

---

## 9. Exact Recommended Commands for Later Authorized Execution (Stage 2.1A.12B)

When Stage 2.1A.12B is separately authorized:
1. Execute a temporary scratch Python validation script (`BypassSandbox: true` for `127.0.0.1:5432`) importing `backend.app.core.database.engine` and `get_db` (which resolve to `oliver_app_user@127.0.0.1:5432/oliver_db`), running Phases A–D inside `conn = engine.connect(); outer_tx = conn.begin(); Session(bind=conn, join_transaction_mode="create_savepoint")` with unconditional `outer_tx.rollback()`, then deleting the scratch script:
   ```powershell
   python "<scratch_dir>\validate_oliver_db_dml_12b.py"
   Remove-Item "<scratch_dir>\validate_oliver_db_dml_12b.py" -Force
   ```
2. Verify post-run `oliver_db` row counts remain `0` across all 5 application tables and `1` in `alembic_version`:
   ```powershell
   docker --context desktop-linux exec oliver_postgres psql -U postgres -d oliver_db -c "SELECT 'users', count(*) FROM public.users UNION ALL SELECT 'conversations', count(*) FROM public.conversations UNION ALL SELECT 'messages', count(*) FROM public.messages UNION ALL SELECT 'refresh_tokens', count(*) FROM public.refresh_tokens UNION ALL SELECT 'devices', count(*) FROM public.devices UNION ALL SELECT 'alembic_version', count(*) FROM public.alembic_version ORDER BY 1;"
   ```
*(No credentials or full connection URLs will appear in CLI args or logs.)*

---

## 10. Evidence Classification, Risks & Open Questions

- **Verified Facts (Live / Static):** All Git diffs/status, SQLite & `.dump` metadata, live role flags/ACLs/`SEC-09`, live `oliver_db`/`oliver_test`/`oliver_restore_verify` revisions/schemas/row counts, `001_initial_schema.py`, all 5 ORM models, `database.py`, `auth_service.py`, `chat_service.py`, routers.
- **Assumptions / Unverified Until 2.1A.12B:** Runtime confirmation that `oliver_app_user` encounters `InsufficientPrivilege` on `CREATE TABLE` and `alembic_version` writes, and that `ON DELETE CASCADE` executes end-to-end as `oliver_app_user` on `oliver_db`.
- **Open Question for Authorization:** Confirm whether Stage 2.1A.12B should use **strictly rolled-back (`outer_tx.rollback()`) transactions only** on `oliver_db` (recommended: zero persistent writes), or also include one explicitly committed+cleaned canary record.

---

*End of Stage 2.1A.12A Live PostgreSQL DML & Transaction Validation Readiness Audit — **READY WITH CONDITIONS**; awaiting separate authorization for Stage 2.1A.12B.*
