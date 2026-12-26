# OLIVER 3.0 — Stage 2.1A.12B: Live PostgreSQL Application DML, Foreign-Key & Transaction Validation Report

**Stage:** 2.1A.12B — Live PostgreSQL Application DML, Foreign-Key & Transaction Validation  
**Date:** 2026-12-05  
**Target Database:** `oliver_db` (PostgreSQL `16.8`, container `oliver_postgres`)  
**Application Role:** `oliver_app_user`  
**Final Verdict:** **PASS**

---

## 1. Executive Summary & Final Verdict

Stage 2.1A.12B executed live application-role DML, relational integrity, foreign-key cascade, least-privilege enforcement, and connection-pool recovery validation against the production PostgreSQL database `oliver_db` using the exact runtime SQLAlchemy engine (`backend/app/core/database.py`), ORM models (`backend/app/models/`), and `oliver_app_user` configuration from `backend/.env`.

All operations against `oliver_db` ran strictly inside a connection-bound **outer transaction with unconditional rollback** (`connection = engine.connect()`, `outer_tx = connection.begin()`, `Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)`). Zero records were committed to `oliver_db`, and all post-rollback and Phase G preservation checks confirmed exact baseline parity across `oliver_db`, `oliver_test`, `oliver_restore_verify`, local SQLite databases, backup archives, and Git state.

**Final Verdict:** **PASS** — Every executed validation probe (Phases A–G) succeeded with zero committed production rows, zero leaked transactions, and zero unauthorized changes.

---

## 2. Authorization, Scope & Absolute Safety Constraints

Stage 2.1A.12B was authorized under strict guardrails:

1. **Mandatory Zero-Commit Strategy:** Execute all live `oliver_db` DML strictly inside an explicit outer transaction with unconditional rollback; no committed canary records permitted.
2. **Protected PostgreSQL Databases:** `oliver_db` (zero persistent mutations), `oliver_test` (untouched during Phases C–G after Phase B proof cleanup), and `oliver_restore_verify` (completely untouched).
3. **Protected Assets & Files:** Preserve `database/oliver.db`, `backend/oliver_dev.db`, all files in `backend/backups/`, `.env`, application source code, Alembic revisions, migrations, tests, and PostgreSQL role permissions.
4. **Credential Hygiene:** Never print, log, or persist passwords, tokens, or credential-bearing `DATABASE_URL` strings.
5. **Git & Stage Boundary:** Do not stage, commit, or push Git changes, and stop immediately upon completing this report without starting Stage 2.1A.13.

---

## 3. Environment & Baseline Verification (Phase A)

Preflight baseline checks established the starting state before executing any live validation:

- **Docker Container:** `44f1d071a3d4` (`oliver_postgres`), image `postgres:16.8`, status `Up About an hour (healthy)`, port mapping `127.0.0.1:5432->5432/tcp` (Docker context `desktop-linux`).
- **Production Database (`oliver_db`):**
  - Alembic revision: `001_initial_schema` (`alembic_version` row count = `1`).
  - Public tables (`6`): `alembic_version`, `conversations`, `devices`, `messages`, `refresh_tokens`, `users`.
  - Application table row counts: `0` across `users`, `conversations`, `messages`, `devices`, and `refresh_tokens`.
- **Git Baseline:**
  - Branch: `main`
  - `HEAD`: `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`
  - `git diff --check`: clean (exit `0`).
  - Tracked working-tree delta carried from Stage 2.1A.11: `M backend/tests/conftest.py`.

---

## 4. Connection, Engine & Session Identity Verification

Live execution used `engine` and `get_db` imported directly from `backend.app.core.database` (configured from `backend/.env` without displaying credentials) and ORM models imported from `backend.app.models` (`User`, `Conversation`, `Message`, `Device`, `RefreshToken`).

Before any DML ran, the wrapped session queried PostgreSQL runtime identity directly inside the active outer transaction:

- `LIVE_IDENTITY`: `db=oliver_db`, `user=oliver_app_user`, `port=5432`, `ver=PostgreSQL 16.8 (Debian 16.8-1.pgdg...`
- Pre-DML empty-table assertions confirmed `SELECT count(*) FROM public.<table>` returned `0` for `users`, `conversations`, `messages`, `devices`, and `refresh_tokens`.

---

## 5. Outer Transaction + Unconditional Rollback Safety Proof (Phase B)

Prior to running against `oliver_db`, the outer-transaction rollback pattern was verified under `SQLAlchemy 2.1.8` and `psycopg 3.3.9` against the isolated `oliver_test` database (`oliver_test_user`):

| Proof Check | Observed Result | Meaning |
| --- | --- | --- |
| `SQLALCHEMY_VERSION` | `2.1.8` | Runtime ORM version matches validation environment |
| `PROOF_1_BOUND_TO_CONNECTION` | `True` | `Session` bound to single connection with `join_transaction_mode="create_savepoint"` |
| `PROOF_2_COMMIT_ISOLATED` | `outer_active=True`, `external_visible_rows=0` | `session.commit()` releases inner `SAVEPOINT` only; outer connection sees active uncommitted state while independent connection sees `0` rows |
| `PROOF_3_INNER_ROLLBACK_SAFE` | `outer_active=True`, `in_tx_rows=1` | Inner rollback leaves outer transaction intact |
| `PROOF_4_NESTED_SAVEPOINT_RECOVERY` | `True` | `with session.begin_nested():` catches DB constraint errors and keeps outer transaction healthy |
| `PROOF_5_CLOSE_DOES_NOT_COMMIT` | `outer_active=True`, `external_visible_rows=0` | Closing ORM `Session` does not commit `outer_tx` |
| `PROOF_6_OUTER_ROLLBACK_CLEAN` | `final_rows_in_oliver_test=0` | `outer_tx.rollback()` leaves zero persisted rows |

> [!NOTE]
> **Engine-Specific Finding Recorded During Phase B:** Earlier testing of `join_transaction_mode="create_savepoint"` on SQLite (`pysqlite` default `BEGIN (implicit)`) leaked a row (`FINAL_COUNT: 1`) without an explicit `BEGIN` event listener. Running Phase B directly on PostgreSQL (`psycopg 3.3.9`) proved that PostgreSQL transactional semantics completely isolate all six properties (`PROOF_1`–`PROOF_6`) under `SQLAlchemy 2.1.8`.

---

## 6. Validation Script Lifecycle & Cleanup Verification

Phases C, D, E, and F ran in a single controlled Python execution script (`validate_oliver_db_dml_12b.py`) placed strictly in the conversation scratch directory rather than the repository working tree:

- **Execution Result:** `Command exited with code 0.`
- **Post-Run Cleanup:** Immediately after capturing output and completing `finally:` cleanup inside the script (`session.close()`, `outer_tx.rollback()`, `connection.close()`, `engine.dispose()`), the temporary script was removed with `Remove-Item ... -Force`. No test harness files remain in the repository.

---

## 7. Controlled Production DML Validation: Users & Conversations (Phase C1–C2)

Executed inside `outer_tx` on `oliver_db` as `oliver_app_user`:

- **C1 (`User` Insert / Select / Update):**
  - Inserted synthetic canary `User` (`dml_canary_2_1a12_<run_id>@oliver-canary.invalid`, non-secret placeholder hash) and flushed.
  - Verified server/model defaults and read-back: `id=ed2da440-6ad1-4f34-81e8-7d01b5a6facf`, `active=True`, `tz=UTC` (timezone-aware `DateTime`).
  - Updated `full_name` to `"Canary User Updated"`, flushed, and confirmed updated read-back.
  - Result tag: `C1_USER_OK: id=ed2da440-6ad1-4f34-81e8-7d01b5a6facf active=True tz=UTC`.
- **C2 (`Conversation` Insert / Select / Relationship Navigation):**
  - Inserted `Conversation` linked to `u.id`, flushed, and verified `conv_read.user_id == u.id` and `conv_read.user.email == canary_email`.
  - Result tag: `C2_CONVERSATION_OK: id=4fecd2da-22e2-4216-a1aa-842132f6d22e user_id=ed2da440-6ad1-4f34-81e8-7d01b5a6facf`.

---

## 8. Controlled Production DML Validation: Messages, Devices & Refresh Tokens (Phase C3–C5)

Executed in the same uncommitted outer transaction on `oliver_db`:

- **C3 (`Message` Insert / Nullable Latency / Ordered Read-Back):**
  - Inserted user message (`latency_ms=None`) and assistant message (`latency_ms=14.25`), verifying `conversation_id`, `user_id`, nullable float handling, and ordered query retrieval.
  - Result tag: `C3_MESSAGE_OK: ids=[e0ac79a2-0f4f-47ad-b206-0406d0646ed4, 7583e9fd-99ba-4dc3-9cc9-a7c0887e80c6] latencies=[None, 14.25]`.
- **C4 (`Device` Insert / Select / Update):**
  - Inserted desktop Windows device (`client_version="3.0.0"`), updated `client_version` to `"3.0.1"`, flushed, and verified persistence within transaction.
  - Result tag: `C4_DEVICE_OK: id=bca0b0d0-d884-4164-8d7d-56bbc762c095 version=3.0.1`.
- **C5 (`RefreshToken` Insert / Select / Revocation Update):**
  - Inserted `RefreshToken` using a synthetic SHA-256 hex digest of a non-secret string and UTC expiration timestamp (`revoked=False`), toggled `revoked=True`, flushed, and verified read-back.
  - Result tag: `C5_REFRESH_TOKEN_OK: id=998dfacf-20b9-49e1-8449-1ab332328d32 revoked=True`.

---

## 9. Schema & Constraint Enforcement: NOT NULL and Unique Constraints (Phase C6)

Each negative constraint probe ran inside `with session.begin_nested():` (`SAVEPOINT`) so constraint rejection left `outer_tx.is_active == True`:

| Probe Tag | Action Tested | SQLAlchemy Wrapper | Driver Exception | SQLSTATE | Constraint / Column |
| --- | --- | --- | --- | --- | --- |
| `C6_NOT_NULL_USER_EMAIL` | `User(email=None, ...)` | `IntegrityError` | `NotNullViolation` | `23502` | `column=email` |
| `C6_UNIQUE_USER_EMAIL` | Duplicate `User.email` | `IntegrityError` | `UniqueViolation` | `23505` | `constraint=ix_users_email` |
| `C6_UNIQUE_TOKEN_HASH` | Duplicate `RefreshToken.token_hash` | `IntegrityError` | `UniqueViolation` | `23505` | `constraint=ix_refresh_tokens_token_hash` |

Post-probe assertion confirmed `outer_tx.is_active is True`.

---

## 10. Foreign-Key Rejection Validation Across All Dependent Tables (Phase D1–D5)

Each orphan foreign-key insertion probe used a non-existent UUID inside a `SAVEPOINT` and was rejected natively by PostgreSQL `23503`:

| Probe Tag | Model / Invalid FK | SQLAlchemy Wrapper | Driver Exception | SQLSTATE | Foreign Key Constraint |
| --- | --- | --- | --- | --- | --- |
| `D1_CONV_BAD_USER` | `Conversation.user_id` | `IntegrityError` | `ForeignKeyViolation` | `23503` | `conversations_user_id_fkey` |
| `D2_MSG_BAD_CONV` | `Message.conversation_id` | `IntegrityError` | `ForeignKeyViolation` | `23503` | `messages_conversation_id_fkey` |
| `D3_MSG_BAD_USER` | `Message.user_id` | `IntegrityError` | `ForeignKeyViolation` | `23503` | `messages_user_id_fkey` |
| `D4_DEV_BAD_USER` | `Device.user_id` | `IntegrityError` | `ForeignKeyViolation` | `23503` | `devices_user_id_fkey` |
| `D5_RT_BAD_USER` | `RefreshToken.user_id` | `IntegrityError` | `ForeignKeyViolation` | `23503` | `refresh_tokens_user_id_fkey` |

---

## 11. Native PostgreSQL `ON DELETE CASCADE` Validation (Phase D6)

With all five populated parent/child tables still present in the uncommitted transaction, `session.execute(text("DELETE FROM public.users WHERE id = :uid"), {"uid": u.id})` executed directly against PostgreSQL (bypassing ORM Python-side cascade so database-level foreign-key cascade triggers were directly exercised).

- Observed post-delete row counts inside `outer_tx`:
  `D6_CASCADE_DELETE_COUNTS: {'users': 0, 'conversations': 0, 'messages': 0, 'devices': 0, 'refresh_tokens': 0}`
- Confirmed `outer_tx.is_active is True`.

---

## 12. Least-Privilege Security Enforcement: DDL & `alembic_version` Write Denial (Phase E1–E6)

Executed inside `SAVEPOINT`s on `oliver_db` as `oliver_app_user`:

| Probe Tag | Operation Attempted | Outcome | Exception / SQLSTATE |
| --- | --- | --- | --- |
| `E1_DDL_DENIED` | `CREATE TABLE public._dml_audit_denied_<id> (id integer)` | Denied | `ProgrammingError` / `InsufficientPrivilege` / `42501` |
| `E2_ALEMBIC_SELECT_OK` | `SELECT version_num FROM public.alembic_version` | Allowed | Returned `001_initial_schema` |
| `E3_AV_INSERT_DENIED` | `INSERT INTO public.alembic_version ...` | Denied | `ProgrammingError` / `InsufficientPrivilege` / `42501` |
| `E4_AV_UPDATE_DENIED` | `UPDATE public.alembic_version ...` | Denied | `ProgrammingError` / `InsufficientPrivilege` / `42501` |
| `E5_AV_DELETE_DENIED` | `DELETE FROM public.alembic_version` | Denied | `ProgrammingError` / `InsufficientPrivilege` / `42501` |
| `E6_AV_TRUNCATE_DENIED` | `TRUNCATE TABLE public.alembic_version` | Denied | `ProgrammingError` / `InsufficientPrivilege` / `42501` |

---

## 13. Cross-Database Isolation Verification: `oliver_app_user` -> `oliver_test` (Phase E7)

After closing the `oliver_db` outer transaction, a throwaway engine built in memory (using `oliver_app_user` password loaded from `backend/.env`, targeting database `oliver_test`) attempted `cross_eng.connect()`:

- Result tag: `E7_CROSS_DB_DENIED: exc=OperationalError orig=OperationalError`
- Confirms `oliver_app_user` cannot connect to `oliver_test`. Engine was disposed cleanly in `finally:`.

---

## 14. Unconditional Outer Rollback & Zero-Persistence Proof (Phase F1–F3)

Before terminating the outer transaction, a fresh canary `User` (`dml_rb_check_<id>@oliver-canary.invalid`) was inserted and flushed explicitly to verify pre-rollback row visibility and full rollback erasure:

1. **Pre-Rollback Active Row Check (`F1_PRE_ROLLBACK_IN_TX_USERS`):**
   - `1` row visible inside `outer_tx`, `outer_tx_active=True`.
2. **Outer Rollback Execution (`F2_OUTER_ROLLBACK_EXECUTED`):**
   - `session.close()`, then `outer_tx.rollback()`, then `connection.close()`.
   - Observed: `was_active=True`, `now_active=False`.
3. **Independent Post-Rollback Query (`F3_POST_ROLLBACK_COUNTS`):**
   - Opened a fresh independent session via `get_db()`, verified `current_database() == 'oliver_db'` and `current_user == 'oliver_app_user'`.
   - Observed exact zero-row state: `{'users': 0, 'conversations': 0, 'messages': 0, 'devices': 0, 'refresh_tokens': 0, 'alembic_version': 1}`, `av=001_initial_schema`, `select1=1`.

---

## 15. FastAPI `get_db()` & SQLAlchemy `QueuePool` Recovery Verification (Phase F4)

While the fresh `get_db()` dependency generator session was open, `engine.pool.checkedout()` measured `1` (`checkedout_open=1`). After advancing `get_db()` to completion (`next(gen)` -> `StopIteration`, triggering its `finally: db.close()` block):

- Observed result: `F4_POOL_AFTER_CLOSE: checkedout=0 in_tx=False`.
- Confirms zero leaked connections or lingering open transactions on the FastAPI application connection pool before `engine.dispose()`.

---

## 16. Protected PostgreSQL Databases Preservation (Phase G)

Independent `psql -U postgres` read-only inspection across all three PostgreSQL databases after Phase F completed:

1. **`oliver_db` (Production):**
   - `alembic_version`: `001_initial_schema` (`1` row)
   - `public` tables (`6`): `alembic_version`, `conversations`, `devices`, `messages`, `refresh_tokens`, `users`
   - Application row counts: `users=0`, `conversations=0`, `messages=0`, `devices=0`, `refresh_tokens=0`
   - `oliver_app_user` privileges on `public.alembic_version`, `public` schema, and `oliver_test`: `sel=t, ins=f, upd=f, del=f, trunc=f, schema_create=f, conn_test=f`.
2. **`oliver_test` (Category B Test Database):**
   - `alembic_version`: `001_initial_schema` (`1` row)
   - Application row counts: `users=0`, `conversations=0`, `messages=0`, `devices=0`, `refresh_tokens=0`.
3. **`oliver_restore_verify` (Recovery Verification Database):**
   - `alembic_version`: `001_initial_schema` (`1` row)
   - `public_tables`: `6`
   - Application row counts: `users=0`, `conversations=0`, `messages=0`, `devices=0`, `refresh_tokens=0`.

---

## 17. Local SQLite Databases, Backup Archives & Git State Preservation (Phase G)

Independent post-validation verification of local storage artifacts and Git state:

- **SQLite Databases (unchanged sizes and timestamps):**
  - `database/oliver.db`: `192512` bytes, LastWriteTime `07-11-2026 19:38:26`
  - `backend/oliver_dev.db`: `94208` bytes, LastWriteTime `07-11-2026 18:12:44`
- **PostgreSQL Backup Archives (`backend/backups/`, unchanged):**
  - `.gitkeep`: `250` bytes (`2026-11-25 15:10:54`)
  - `oliver_db_backup_20261125T211747Z.dump`: `2530` bytes (`2026-11-25 16:17:47`)
  - `oliver_db_backup_20261202T210747Z.dump`: `2530` bytes (`2026-12-02 16:07:47`)
  - `oliver_db_backup_20261205T214042Z.dump`: `16122` bytes (`2026-12-05 16:40:42`)
- **Git State:**
  - Branch: `main`
  - `HEAD`: `6e6aa8674cb53e58b0a819b3875bf1859dad6da3` (zero new commits, no pushes)
  - `git diff --check`: exited `0` (clean)
  - Only expected prior untracked docs/Stage 2.1A.11 `M backend/tests/conftest.py` plus this newly authored Stage 2.1A.12B report (`docs/OLIVER_3_PHASE_2_1A12B_LIVE_POSTGRESQL_DML_TRANSACTION_VALIDATION_REPORT.md`).

---

## 18. Findings, Limitations, Readiness Conclusion & Stage Gate

### Findings & Scope Notes
- **Methodological Coverage:** Production DML, constraint enforcement, native PostgreSQL `ON DELETE CASCADE`, least-privilege denials, and transaction/pool cleanup were directly executed against live `oliver_db` (`PostgreSQL 16.8`) using the exact `oliver_app_user` runtime engine and ORM models. High-level FastAPI router/service methods that call internal `db.commit()` were not invoked directly against `oliver_db` because Phase B proved `session.commit()` works safely only when wrapped inside `Session(bind=connection, join_transaction_mode="create_savepoint")`, whereas endpoint/service behavior itself was already validated in Stage 2.1A.8C and Stage 2.1A.11.
- **No Defects Discovered:** Zero schema mismatches, zero missing foreign keys, zero broken cascades, zero permission leaks, and zero connection-pool leaks were observed on `oliver_db`.

### Readiness Conclusion & Stage Gate
- **Stage 2.1A.12B Status:** **PASS**
- **Next Action:** Stop here and await explicit user authorization before proceeding to **Stage 2.1A.13** (or documentation commit authorization if requested).
