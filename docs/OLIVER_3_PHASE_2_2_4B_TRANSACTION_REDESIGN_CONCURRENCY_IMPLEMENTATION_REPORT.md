# OLIVER 3.0 — Stage 2.2.4B: Database Transaction Redesign & Concurrent Request Protection Implementation Report

**Stage:** Phase 2.2 → Stage 2.2.4B — Database Transaction Redesign & Concurrent Request Protection  
**Report Date:** 2026-12-06  
**Git Branch / HEAD:** `main` @ `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`  
**Final Verdict:** **PASS**

---

## 1. Executive Summary

Stage 2.2.4B redesigned `ChatService.process_chat()` into a **three-phase short-transaction lifecycle** so no database session, SQLAlchemy transaction, or pooled PostgreSQL connection remains open while waiting on AI provider inference (`Phase 2`), and added database-level **optimistic Compare-And-Swap (CAS) concurrency protection** on existing conversations.

Following the final edit (which resolved `DetachedInstanceError` across callers holding ORM `User` instances by expunging loaded ORM instances on Phase 1 release in `ChatService._release_session(db, expunge_loaded=True)` and cleanly detaching test fixtures in `backend/tests/test_reliability_2_2_4a.py`):
- **Category A (`sqlite:///:memory:`):** Focused `test_transactions_concurrency_2_2_4b.py` + `test_reliability_2_2_4a.py` passed **`13/13`** (`2.90s`); full `backend/tests` passed **`44/44`** (`13.36s`).
- **Category B (`oliver_test` PostgreSQL `16.8` as `oliver_test_user` on port `5432`):** Focused `test_transactions_concurrency_2_2_4b.py` passed **`6/6`** (`2.16s`); full `backend/tests` passed **`44/44`** (`27.65s`), including live verification on PostgreSQL `QueuePool` that `checkedout() == 0` throughout Phase 2 inference.
- **Desktop Client Compatibility (`tests/test_api_client.py`):** Passed **`15/15`** (`1.95s`).
- Zero PostgreSQL schema changes, zero Alembic migrations, zero production/recovery DB writes, zero SQLite modifications, and zero Git commits occurred.

---

## 2. Initial State After Stage 2.2.4A

Prior to Stage 2.2.4B implementation (upon Stage 2.2.4A completion):
- **Branch / HEAD:** `main` @ `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`
- **Databases:** `oliver_db`, `oliver_test`, and `oliver_restore_verify` at Alembic revision `001_initial_schema` with `0` application rows.
- **Confirmed PostgreSQL Schema (`oliver_db`):** `conversations.created_at` and `conversations.updated_at` are `timestamp with time zone`, `datetime_precision = 6` (microsecond resolution), `is_nullable = NO`.
- **Open Architectural Risk from 2.2.4A:** `ChatService.process_chat()` still held a synchronous SQLAlchemy session (opened earlier by `get_current_user()` / Phase 1 queries) open across the entire `await` to Ollama, and lacked optimistic concurrency protection against simultaneous distinct requests targeting the same conversation.

---

## 3. Why Transaction Redesign Was Necessary

Holding a synchronous `Session` and active transaction across `await ChatService._invoke_provider(...)` (up to `120s` default `OLLAMA_TIMEOUT`):
1. Pins a pooled PostgreSQL connection (`QueuePool` `pool_size=5, max_overflow=10`) per active chat inference request, enabling pool exhaustion under concurrent slow AI turns.
2. Reads conversation history at turn start, then appends `(user, assistant)` messages much later without verifying whether another turn completed in between — silently intermixing or branching conversation history and producing out-of-order context.
3. Eagerly inserts new `Conversation` rows before knowing whether AI inference will succeed, requiring manual cleanup or leaving empty orphan conversations on failures/cancellations.

---

## 4. Architecture & Design Overview

`ChatService.process_chat(db: Session, user: User, req: ChatRequest)` now executes cleanly in three isolated stages:

1. **Pre-Phase Coalescing (`request_id`):** Idempotency cache hit check + `_InFlightRequest` deduplication runs first using `_monotonic_now()`, TTL eviction, and LRU cache policy from Stage 2.2.4A.
2. **Phase 1 — Short Initial Read Transaction:**
   - Captures `user_id = str(user.id)` upfront.
   - For an existing `req.conversation_id`: verifies ownership (`Conversation.id == cid, Conversation.user_id == user_id`), snapshots `conv_id`, `conv_title`, and `snapshot_updated_at = conversation.updated_at`, and loads bounded chronological `history` (`_get_recent_history`, count `<= CHAT_HISTORY_LIMIT` and `<= CHAT_HISTORY_MAX_CHARS`).
   - For a new conversation (`req.conversation_id` omitted): sets `is_new_conversation = True`, pre-allocates `conv_id = str(uuid.uuid4())` and `conv_title`, sets `history = []`, and **defers all database writes**.
   - **Guaranteed Release (`finally:`):** Calls `ChatService._release_session(db, expunge_loaded=True)`, which expunges loaded ORM objects, rolls back any open implicit read transaction (`db.in_transaction()`), and calls `db.close()`, returning any PostgreSQL connection back to the pool (`checkedout() == 0`) prior to Phase 2.
3. **Phase 2 — AI Provider Execution (Zero DB Connections / Zero Open Transactions):**
   - Calls `await ChatService._invoke_provider(clean_prompt, history)`.
   - Propagates `asyncio.CancelledError`; converts unhandled provider exceptions to HTTP `503`.
   - If `not ai_result.is_success`, returns sanitized `ChatResponse(conversation_id=conv_id if not is_new_conversation else "", ...)` without writing to `_idempotency_cache` or touching the database.
4. **Phase 3 — Short Final Atomic Persistence + Optimistic CAS:**
   - Generates strictly monotonic microsecond-ordered UTC timestamps `(user_ts, assistant_ts)` via `ChatService._next_turn_timestamps(snapshot_updated_at, is_new_conversation)` (`user_ts >= snapshot_updated_at + 1µs` when continuing; `assistant_ts = user_ts + 1µs`).
   - Opens a new short transaction on `db`:
     - If `is_new_conversation`: inserts `Conversation` (`created_at=user_ts, updated_at=assistant_ts`).
     - If existing conversation: executes conditional `UPDATE` CAS statement:
       ```sql
       UPDATE conversations
       SET updated_at = :assistant_ts
       WHERE id = :conv_id AND user_id = :user_id AND updated_at = :snapshot_updated_at
       ```
       If `rowcount != 1`, checks ownership (`SELECT id FROM conversations WHERE id = :conv_id AND user_id = :user_id`), rolls back, and raises **HTTP `404`** if deleted or ownership changed, or **HTTP `409 Conflict`** (`"Conversation was modified concurrently. Please retry."`) if concurrently updated.
   - Adds `user_msg` and `assistant_msg` and executes `db.commit()`.
   - Ensures `finally: ChatService._release_session(db)` closes/releases the session even on `HTTPException`, `asyncio.CancelledError`, or `SQLAlchemyError`.
   - Stores `_idempotency_cache` only **after** successful `db.commit()`.

---

## 5. Optimistic Concurrency Strategy Chosen & Justification

- **Chosen Mechanism:** Compare-And-Swap (`WHERE updated_at = :snapshot_updated_at`) on existing `conversations.updated_at` (`TIMESTAMPTZ`, 6-digit microsecond precision on PostgreSQL, no schema change required).
- **Schema Preservation:** Strictly avoids adding a new `version` column or running Alembic migrations (`001_initial_schema` preserved intact).
- **Timestamp Monotonicity Protection:** `_next_turn_timestamps()` guarantees `assistant_ts > user_ts > snapshot_updated_at` by at least `1µs`, preventing clock tie / same-tick collisions when fast consecutive turns occur in the same microsecond (important on SQLite and fast unit runs).

---

## 6. Deferred New Conversation Creation

- When `req.conversation_id` is omitted, no `INSERT INTO conversations` occurs during Phase 1 or Phase 2.
- If AI inference fails (`503`), returns unavailable status, or is cancelled mid-flight, zero conversation or message rows are ever created.
- On Phase 3 success, the `Conversation` row and both `(user, assistant)` `Message` rows commit together in one atomic transaction.

---

## 7. Files Modified & Created

### Stage 2.2.4B Additions & Updates
| Action | Path | Summary |
|---|---|---|
| **Modified** | `backend/app/services/chat_service.py` | Refactored `process_chat()` into 3-phase short transactions; added `_release_session(db, expunge_loaded=...)`, `_get_owned_conversation_by_id()`, monotonic `_next_turn_timestamps()`, deferred new conversation creation, and conditional CAS `UPDATE` with `404`/`409` distinction |
| **Created** | `backend/tests/test_transactions_concurrency_2_2_4b.py` | Added `6` focused tests covering pool/tx release during inference, simultaneous CAS `409` conflict, HTTP `409` stale update, mid-flight delete/reassign `404`, deferred new conversation & failure cleanup, Phase 2/3 cancellation, commit `SQLAlchemyError`, and duplicate `request_id` coalescing |
| **Modified** | `backend/tests/test_reliability_2_2_4a.py` | Expunged `_create_db_user` test fixture row (`db_session.expunge(u)`) so reused ORM fixture instances remain safe after `ChatService._release_session` closes/rolls back request sessions |
| **Created** | `docs/OLIVER_3_PHASE_2_2_4B_TRANSACTION_REDESIGN_CONCURRENCY_IMPLEMENTATION_REPORT.md` | This Stage 2.2.4B implementation and validation report |

---

## 8. Connection Release Proof

`backend/tests/test_transactions_concurrency_2_2_4b.py::test_connection_and_transaction_released_during_provider_inference` instruments SQLAlchemy pool `checkout` and `checkin` events on `db_session.get_bind().pool` around `POST /api/chat` (including prior `get_current_user()` DB work):
- Inside Phase 2 (`inspecting_provider`):
  - `checkouts_before_ai >= 1`
  - `checkins_before_ai == checkouts_before_ai`
  - `active_during_ai == 0`
  - `session_in_tx_during_ai is False`
  - On PostgreSQL `QueuePool` (Category B): `pool_obj.checkedout() == 0` verified directly during Phase 2.
- After Phase 3 completes:
  - Total `checkouts >= checkouts_before_ai + 1` (confirming Phase 3 acquired a fresh short connection after inference)
  - `active == 0` and `pool_obj.checkedout() == 0`.

---

## 9. Concurrency Conflict Handling Behavior

1. **Simultaneous distinct turns to same conversation (`test_concurrent_requests_same_conversation_cas_conflict_409`):** Both tasks read the same snapshot and history in Phase 1; winner commits first in Phase 3 advancing `updated_at`; loser fails `WHERE updated_at == snapshot_updated_at` (`rowcount == 0`), confirms row still owned, rolls back cleanly, and raises HTTP `409` (`"Conversation was modified concurrently. Please retry."`). Exactly `4` ordered messages remain (`Initial Q`, `Initial A`, `First concurrent prompt`, `Winner reply`) — zero duplicates, zero silent history corruption.
2. **Stale HTTP update (`test_http_endpoint_stale_conversation_returns_409`):** External commit mutating conversation during Phase 2 returns HTTP `409` cleanly without populating `_idempotency_cache` or leaking `_inflight_entries`.
3. **Deleted or reassigned mid-flight (`test_conversation_deleted_or_reassigned_mid_inference_returns_404`):** Deleting conversation or changing `user_id` during Phase 2 causes Phase 3 to roll back cleanly and return HTTP `404` with zero orphan `Message` rows.
4. **Duplicate concurrent `request_id` (`test_cancellation_during_phase2_and_phase3_and_persistence_failure` subcase 4):** Coalesces via `_InFlightRequest` before Phase 1 so the provider runs once (`dup_calls == 1`) and both callers receive identical `ChatResponse` with **no false `409` conflict**.

---

## 10. Failure, Timeout & Cancellation Cleanup Behavior

- **Phase 2 cancellation:** `asyncio.CancelledError` propagates, Phase 1 session was already closed cleanly, `_idempotency_cache` stays empty, `_inflight_entries` removes initiator and wakes any waiters, `db.in_transaction() is False`.
- **Phase 3 cancellation & `SQLAlchemyError` on `commit()`:** Transaction rolls back cleanly (`db.in_transaction() is False`), session closes, `_idempotency_cache` stays unpopulated, `_inflight_entries` cleans up; `SQLAlchemyError` translates to sanitized HTTP `500` (`"Database error while saving chat turn."`).
- **Provider unavailable on new conversation:** Zero `Conversation` or `Message` rows written; returns empty `conversation_id=""`.

---

## 11. Single-Worker vs Multi-Worker Compatibility Boundaries

- **Multi-worker / DB concurrency safe:** Phase 1/3 short transactions and database CAS (`UPDATE ... WHERE updated_at = :snapshot_updated_at`) operate at PostgreSQL row level and hold across multiple Uvicorn/FastAPI workers sharing `oliver_db`.
- **Process-local cache boundary unchanged:** `_idempotency_cache` and `_inflight_entries` remain process-local RAM (from Stage 2.2.4A), so duplicate `request_id` coalescing/replay is guaranteed per worker process, not shared across separate worker processes without a future durable store.

---

## 12. Test Commands Executed (Post-Final Edit)

1. **Category A focused (`test_transactions_concurrency_2_2_4b.py` + `test_reliability_2_2_4a.py`) & full (`backend/tests`):**
   ```powershell
   $env:OLIVER_TEST_MODE="category_a"; $env:DATABASE_URL="sqlite:///:memory:"; python -m pytest backend/tests/test_transactions_concurrency_2_2_4b.py backend/tests/test_reliability_2_2_4a.py -v; if ($LASTEXITCODE -eq 0) { python -m pytest backend/tests -v }
   ```
2. **Category B (`oliver_test` PostgreSQL `16.8` as `oliver_test_user`, port `5432`) focused & full:**
   - Verified identity pre-run: `SELECT current_database(), current_user, inet_server_port(), version()` → `oliver_test`, `oliver_test_user`, `5432`, `PostgreSQL 16.8`.
   - Executed `pytest backend/tests/test_transactions_concurrency_2_2_4b.py -v` followed by `pytest backend/tests -v` under `OLIVER_TEST_MODE=category_b`.
3. **Desktop compatibility:** `python -m pytest tests/test_api_client.py -v`
4. **DB / SQLite / Git verification:** `docker --context desktop-linux exec oliver_postgres psql ...`, `Get-Item`, `git branch`, `git rev-parse HEAD`, `git status --short`, `git diff --check`, `git diff --stat`.

---

## 13. Individual Test Results (`backend/tests/test_transactions_concurrency_2_2_4b.py`)

| Test Function | Category A | Category B |
|---|---|---|
| `test_connection_and_transaction_released_during_provider_inference` | PASSED | PASSED |
| `test_concurrent_requests_same_conversation_cas_conflict_409` | PASSED | PASSED |
| `test_http_endpoint_stale_conversation_returns_409` | PASSED | PASSED |
| `test_conversation_deleted_or_reassigned_mid_inference_returns_404` | PASSED | PASSED |
| `test_new_conversation_deferred_during_phase2_and_failure_cleanup` | PASSED | PASSED |
| `test_cancellation_during_phase2_and_phase3_and_persistence_failure` | PASSED | PASSED |

---

## 14. Category A Results (`sqlite:///:memory:`)

- Focused (`test_transactions_concurrency_2_2_4b.py` + `test_reliability_2_2_4a.py`): **`13 passed, 1 warning in 2.90s`**
- Full `backend/tests`: **`44 passed, 1 warning in 13.36s`** (`0` failed, `0` skipped; pre-existing `StarletteDeprecationWarning` at `backend/tests/conftest.py:223`).

---

## 15. Category B Results (`oliver_test` PostgreSQL `16.8`)

- Verified identity prior to execution: `CAT_B_IDENTITY: db=oliver_test user=oliver_test_user port=5432` (`PostgreSQL 16.8`)
- Focused (`test_transactions_concurrency_2_2_4b.py`): **`6 passed, 1 warning in 2.16s`**
- Full `backend/tests`: **`44 passed, 1 warning in 27.65s`** (`0` failed, `0` skipped).

---

## 16. Desktop Client Compatibility Results

- `tests/test_api_client.py`: **`15 passed in 1.95s`** (`exit 0`), including `test_09_backend_chat_service_idempotency` (verifying `ChatService.process_chat` with `MagicMock()` DB session remains backward compatible).

---

## 17. Database, Migration & SQLite Preservation Evidence

- **PostgreSQL Revisions & Row Counts (`oliver_db`, `oliver_test`, `oliver_restore_verify`):**
  - `oliver_db|001_initial_schema|0|0|0|0|0` (`users`, `conversations`, `messages`, `devices`, `refresh_tokens`)
  - `oliver_test|001_initial_schema|0|0|0|0|0`
  - `oliver_restore_verify|001_initial_schema|0|0|0|0|0`
- **Alembic Migrations:** `backend/alembic/versions/` unchanged (`001_initial_schema.py`, `6,067` B, `22-11-2026 16:33:26`).
- **SQLite Untouched:** `database/oliver.db` (`192,512` B, `07-11-2026 19:38:26`), `backend/oliver_dev.db` (`94,208` B, `07-11-2026 18:12:44`).

---

## 18. Git Preservation Evidence

- **Branch / HEAD:** `main` @ `6e6aa8674cb53e58b0a819b3875bf1859dad6da3` (zero commits, staging, resets, or pushes).
- **`git diff --check`:** Exited `0`.
- **Modified Tracked Files (`9` cumulative across Phase 2.2):** `backend/app/core/config.py`, `backend/app/core/logging.py`, `backend/app/main.py`, `backend/app/routers/chat.py`, `backend/app/schemas/__init__.py`, `backend/app/schemas/chat.py`, `backend/app/services/ai_provider.py`, `backend/app/services/chat_service.py`, `backend/tests/conftest.py` (`1122 insertions(+), 153 deletions(-)` cumulative).
- **Untracked Files Preserved + Added:** `test_conversations.py`, `test_chat_history.py`, `test_reliability_2_2_4a.py`, `test_transactions_concurrency_2_2_4b.py`, `14` pre-existing `docs/` reports intact + this Stage 2.2.4B report.

---

## 19. Known Limitations & Remaining Risks

1. Process-local `_idempotency_cache` / `_inflight_entries` remain RAM-scoped per worker (durable distributed idempotency requires a DB-backed idempotency table / Alembic migration in a later stage if multi-worker deployment is enabled).
2. A client receiving `409 Conflict` after concurrent mutation must retry or re-fetch conversation history; no automatic server-side turn merging is attempted, by design.
3. Synchronous SQLAlchemy driver/pool remains in use; scaling concurrency well above pool capacity later may merit asyncpg/AsyncSession migration.

---

## 20. Final Verdict

**Verdict: PASS**
