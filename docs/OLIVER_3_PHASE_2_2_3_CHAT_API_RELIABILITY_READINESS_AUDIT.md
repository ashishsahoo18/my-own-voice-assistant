# OLIVER 3.0 — Stage 2.2.3: Chat API Reliability, Error Handling & Idempotency Audit

**Audit Stage:** Phase 2.2 → Stage 2.2.3 — Chat API Reliability, Error Handling & Idempotency Audit  
**Audit Date:** 2026-12-06  
**Mode:** Strictly Read-Only Technical Audit (Zero Edits, Zero Writes, Zero Test Runs)  
**Git Branch / HEAD:** `main` @ `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`  
**Reference Report:** `docs/OLIVER_3_PHASE_2_2_2_MULTI_TURN_CHAT_HISTORY_IMPLEMENTATION_REPORT.md`  
**Overall Readiness Verdict:** **READY WITH CONDITIONS**

---

## 1. Executive Summary

This strictly read-only audit evaluated the FastAPI chat implementation after Stages `2.2.1` and `2.2.2` across provider reliability, transaction and persistence atomicity, in-memory vs. durable idempotency, request validation, multi-turn history bounding, security/logging, and test coverage.

The Stage `2.2.2` implementation delivers clean baseline single-worker behavior: bounded chronological history retrieval (`_get_recent_history`), backward-compatible multi-turn `OllamaProvider` payload construction, atomic single-commit turn persistence, offline/exception rollback without polluting DB history, and sanitized provider/database error logs (`type(exc).__name__`).

However, static inspection identified concrete reliability and scalability gaps that should be addressed in prioritized hardening stages before relying on the API under concurrent multi-device load, slow Ollama inference, or multi-worker deployments:
1. **Unbounded In-Memory Idempotency & In-Flight Overwrite Risk:** `_idempotency_cache` (`chat_service.py:33`) never evicts expired entries and has no size cap; concurrent waiters exceeding the `30s` wait window (`line 172`) overwrite the active initiator's `_inflight_events[cache_key]` entry (`line 178`). Process restarts or multiple workers lose all idempotency state.
2. **DB Connection Held Across 120s AI Inference (`Idle in Transaction`):** `chat()` (`routers/chat.py:31-38`) injects synchronous `db: Session` (`get_db`), executes `SELECT` queries (`lines 51, 110`), and holds the `QueuePool` connection checked out while awaiting Ollama (`up to 120s`, `pool_size=5, max_overflow=10`).
3. **Unbounded Prompt & History Byte Size:** `ChatRequest.message` (`schemas/chat.py:19`) lacks a `max_length`, `request_id` lacks length/format limits, and `CHAT_HISTORY_LIMIT` (`config.py:41`) caps message count (`20`) without capping total characters or tokens.
4. **Scalar Timeout & Malformed JSON Type Guards:** `OllamaProvider.generate_response()` (`ai_provider.py:133`) uses a single scalar `timeout=120.0` (blocking connect/read equally), indexes `data.get("message", {}).get("content", "")` without `isinstance(..., dict/str)` checks (`line 139`), relies on `UNAVAILABLE_MESSAGE` string-prefix matching (`line 37`), and `ChatResponse.model` hardcodes `"ollama/llama3.2"` (`chat_service.py:231, 273`).
5. **Test Gaps:** Network timeouts, malformed Ollama JSON, `asyncio.CancelledError`, concurrent duplicate `request_id` races, large prompts, and unsupported `Content-Type` / malformed JSON error contracts are inspected only statically and remain untested.

---

## 2. Overall Readiness Verdict

**Verdict: READY WITH CONDITIONS**

Safe feature/hardening implementation can proceed immediately without architectural rewrites, conditioned on resolving the prioritized **High/Medium reliability items** (bounded idempotency eviction & safe in-flight coalescing, DB connection/session release before AI I/O or explicit pooling bounds, separated connect/read Ollama timeouts with defensive payload parsing, and prompt/history size caps) prior to multi-worker deployment or cross-platform sync (`Phase 3.4` / `Phase 5`).

---

## 3. Provider Reliability Findings (`backend/app/services/ai_provider.py`, `backend/app/core/config.py`)

| Area | Inspected Implementation | Finding / Gap |
|---|---|---|
| **Connection vs. Generation Timeout** | `check_health()` uses `timeout=2.0` (`ai_provider.py:72`). `generate_response()` uses scalar `timeout=self.timeout` (`120.0s`, `config.py:40`, `ai_provider.py:133`). | **Finding (Medium):** Scalar `120.0s` allows TCP connect stalls to hang for 2 minutes instead of failing fast (e.g., `httpx.Timeout(connect=5.0, read=self.timeout, write=10.0, pool=5.0)`). Also `desktop/api_client/client.py:31` defaults to `read_timeout=30.0s`, so backend runs >30s trigger client `AmbiguousTimeoutError` even while backend continues generating. |
| **Network Error Handling** | `except Exception as exc:` (`ai_provider.py:143-146`) catches all `httpx` and decode errors, logs `type(exc).__name__`, and returns `(UNAVAILABLE_MESSAGE, elapsed_ms)`. | **Safe Behavior + Note:** Consistently degrades to `UNAVAILABLE_MESSAGE` on non-200 HTTP or network errors without crashing. |
| **Malformed Provider Responses** | `data = resp.json()` and `data.get("message", {}).get("content", "").strip()` (`ai_provider.py:138-140`). | **Finding (Low–Medium):** Non-dict JSON (`[]`), `{"message": null}`, or `{"message": {"content": 123}}` raises `AttributeError` caught by `except Exception:` (`line 143`), emitting `"Ollama connection exception (AttributeError)"` and `"Local AI is offline..."` instead of a specific malformed-payload warning. |
| **Unavailable vs. Real Answer Distinction** | `is_unavailable_response()` (`ai_provider.py:30-39`) checks `not isinstance(str)`, empty/whitespace, `startswith(UNAVAILABLE_MESSAGE)`, or `== EMPTY_AI_RESPONSE_MESSAGE`. | **Finding (Low):** String-prefix heuristic could misclassify a legitimate LLM reply that starts verbatim with `"Local AI is offline. Please start Ollama."` as an outage. Typed provider outcome metadata (internal DTO or status flag) avoids string collisions. |
| **Hardcoded Model Name in Response** | `ChatResponse.model = "ollama/llama3.2"` (`chat_service.py:231, 273`). | **Finding (Low):** Does not reflect `settings.OLLAMA_MODEL` if reconfigured in `backend/.env`. |
| **Sensitive Info & Error Logs** | `ai_provider.py:86, 145` log/return only `type(exc).__name__`. | **Pass:** Zero credentials, tokens, prompts, or base URLs leaked in logs or return strings. |
| **Cancellation / Interrupted Requests** | Neither `OllamaProvider` (`line 143`) nor `ChatService` (`line 215`) catches `asyncio.CancelledError` (`BaseException`). | **Safe Baseline + Note:** `httpx.AsyncClient.__aexit__` closes outbound socket on cancel, zero DB writes happen prior to line 255, `ChatService` `finally:` clears `_inflight_events`, and `get_db()` `finally: db.close()` returns/rolls back the SQLAlchemy connection. Still untested at runtime. |

---

## 4. Transaction & Persistence Findings (`backend/app/services/chat_service.py`, `backend/app/core/database.py`)

- **Atomic Turn Persistence:** `conversation` (if new), `user_msg`, `assistant_msg`, and `conversation.updated_at` are persisted together in one `db.commit()` (`lines 255-260`) strictly after AI generation returns a valid reply.
- **Failed Generation / Offline Rollback:** Unhandled provider exceptions call `db.rollback()` (`line 216`) and raise sanitized HTTP `503`; `is_unavailable_response()` calls `db.rollback()` (`line 226`) and returns HTTP `200` banner without writing partial turns or phantom new conversations (`conversation_id=""`).
- **Database Error Rollback:** `SQLAlchemyError` on `commit()` triggers `db.rollback()` (`line 262`) and raises sanitized HTTP `500` (`line 264-267`).
- **Timestamp Monotonicity:** `_next_turn_timestamps()` (`lines 140-153`) guarantees `user_ts < assistant_ts` and `conversation.updated_at == assistant_ts > prev_ts`.
- **Reliability Gap A — Synchronous DB Connection Held During Slow AI I/O:**
  - `process_chat()` queries `Conversation` / `Message` (`lines 51, 110`), which starts an implicit DB transaction (`BEGIN` on PostgreSQL `psycopg`) and then holds that checked-out `QueuePool` connection (`pool_size=5, max_overflow=10`) **idle in transaction** for the entire Ollama `/api/chat` duration (`up to 120s`). Under `>15` concurrent chats, new API calls block for `30s` (`pool_timeout=30`) and fail with `QueuePool limit ... overflow ... reached`.
- **Reliability Gap B — Concurrent Distinct Requests to One Conversation:**
  - Two concurrent non-duplicate requests (`req1`, `req2`) to the same `conversation_id` both read the same pre-turn `history` (`line 195`) concurrently, call Ollama independently, and commit sequentially without optimistic concurrency control (`updated_at`/version check or per-conversation lock), creating out-of-context parallel replies (`[user1, asst1]` blind to `[user2, asst2]`).

---

## 5. Idempotency Analysis (`backend/app/services/chat_service.py:33-45, 158-180, 276-284`)

| Property | Observed Behavior | Risk / Classification |
|---|---|---|
| **Key Generation & Scope** | Optional client `ChatRequest.request_id` (`schemas/chat.py:21`), keyed internally as `f"{user.id}:{req.request_id}"` (`line 162`). | User-scoped cleanly (no cross-user cache collision), but `request_id` has no `max_length` or format check, and payload parameters (`conversation_id`, `message`) are not verified against cached key. |
| **Cache Expiration & Eviction** | TTL checked lazily on lookup (`if now - ts < 600:`, `line 166`). | **High Risk (Memory Leak):** Expired entries are **never removed** on read or write, and `_idempotency_cache` has **no max-entry cap**. Long-running processes accumulate arbitrary numbers of `ChatResponse` objects in RAM permanently. |
| **Concurrent Duplicate Waiters (`_inflight_events`)** | Duplicate B awaits `_inflight_events[cache_key].wait()` with `timeout=30.0` (`lines 169-179`). Initiator pops & sets event in `finally:` (`lines 281-284`). | **High Risk (Race on >30s / Failure):** If Initiator A takes `>30s` (valid up to `120s`), Duplicate B times out (`pass`), **overwrites `_inflight_events[cache_key]`** (`line 178`), runs a second duplicate AI inference, and pops Initiator A's key! Additionally, if Initiator A raises `503` or gets `UNAVAILABLE_MESSAGE`, Duplicate B wakes up with empty cache and re-runs Ollama immediately. |
| **Retries After Provider Failure** | Failed/unavailable paths do not write `_idempotency_cache` (`line 276` skipped). | **Correct for sequential retry:** Once Ollama recovers, sequential retry with the same `request_id` succeeds cleanly without duplicates. |
| **Multi-Worker & Process Restart** | `_idempotency_cache` and `_inflight_events` are Python module globals (`lines 33-34`). | **Structural Limitation (In-Memory Only):** Zero durability across process restarts and zero sharing across `uvicorn --workers > 1` (requires PostgreSQL `idempotency_keys` table / unique constraint via dedicated Alembic migration for true durable multi-worker idempotency). |

---

## 6. Request Validation & API Behavior (`backend/app/schemas/chat.py`, `backend/app/routers/chat.py`)

| Input / Condition | Current Behavior | Verdict / Gap |
|---|---|---|
| Empty `message` (`""`) | Rejected (`422`) via `Field(min_length=1)` (`schemas/chat.py:19`). | Pass |
| Whitespace-only `message` (`"   \t\n "`) | Rejected (`422`) via `@field_validator("message")` (`lines 23-29`). | Pass |
| Excessively long `message` | **No `max_length` defined** (`schemas/chat.py:19`). | **Gap (Medium):** Megabyte prompts accepted into schema, DB `TEXT`, and Ollama `/api/chat`. |
| `conversation_id` / `request_id` length & format | Optional `str` (`lines 20-21`) and path `conversation_id: str` (`routers/chat.py:83,97,113,127`) without `max_length` or UUID format validation. | Invalid DB IDs safely miss `SELECT` and return `404`; `request_id` accepts unbounded strings as dict keys. |
| Unsupported `Content-Type` / malformed JSON | FastAPI/Pydantic returns standard `422 Unprocessable Entity`. | Pass (not explicitly tested in `backend/tests/`). |
| Missing/invalid JWT / inactive user | `get_current_user()` returns `401` (`dependencies.py:22-52`) or `403` (`lines 54-58`). | Pass |
| Foreign-owned or nonexistent `conversation_id` | `_get_owned_conversation()` (`chat_service.py:47-63`) returns uniform `404` (`"Conversation not found or access denied."`). | **Pass:** Zero cross-user existence leakage. |

---

## 7. Multi-Turn History Reliability (`config.py`, `chat_service.py`, `ai_provider.py`)

- `settings.CHAT_HISTORY_LIMIT` (`config.py:41-46`): default `20`, validated `ge=0, le=200`.
- `_get_recent_history()` (`chat_service.py:99-124`): strictly queries `Message.conversation_id == conversation_id` AND `Message.user_id == user.id`, sorted `(Message.created_at.desc(), Message.id.desc())`, bounded by `.limit(effective_limit)`, reversed into chronological order, keeping only `("user", "assistant")` non-whitespace messages. Empty conversations yield `[]`.
- **Context-Size Gap (Medium):** `CHAT_HISTORY_LIMIT` bounds **message count only**, not total character or token length. `20` verbose turns plus a long prompt can overflow Ollama `llama3.2`'s context window without deterministic character-budget trimming (oldest turns first) or prompt-size limits.
- **Detail Retrieval Unbounded (`Stage 2.2.1` deferred note):** `GET /api/conversations/{conversation_id}/messages` (`chat_service.py:363-393`) returns all messages without `limit`/`offset` pagination.

---

## 8. Security & Logging Findings (`core/logging.py`, `main.py`, `routers/chat.py`, `services/`)

- **Passwords, DB URLs, JWTs, Refresh Tokens:** `main.py:101-110` omits `str(e)` on PostgreSQL `OperationalError`; `chat_service.py:90, 217, 263, 329, 350` and `ai_provider.py:86, 145` log only `type(exc).__name__`. `logging.py` installs `SensitiveDataFilter` redacting `password=`, `token=`, `secret=`, `bearer `, `refresh_token=`.
- **Prompts, Replies & Provider Bodies:** Neither `chat_service.py` nor `ai_provider.py` logs user prompts, assistant replies, or raw Ollama JSON responses.
- **Stack Traces & Filesystem Paths:** All handled `HTTPException` responses emit sanitized `detail` messages.
- **Two Hardening Observations (Low–Medium):**
  1. `SensitiveDataFilter` (`logging.py:11-17`) lacks a regex for URI-embedded credentials (`://user:password@host`), should any logger emit a raw database connection exception string.
  2. `main.py` registers `RateLimitExceeded` (`line 166`) but has no global fallback `@app.exception_handler(Exception)` guaranteeing structured JSON `ErrorResponse` (`500`) + scrubbed logging on unexpected unhandled exceptions.

---

## 9. Test Coverage Audit (Read-Only Inspection of `backend/tests/`)

| Scenario | Current Coverage (`backend/tests/` & `tests/`) | Status |
|---|---|---|
| Provider HTTP 500 error | `test_chat_history.py:323-330` (`OllamaProvider` mocked `httpx`) | **Tested** (mocked) |
| Provider exception (`503`) & offline non-persistence | `test_chat_history.py:163-244` | **Tested** (mocked) |
| Failed DB commit rollback | `test_conversations.py:245-256`, `test_chat_history.py:246-256` | **Tested** (mocked) |
| Sequential duplicate `request_id` retry | `test_chat_history.py:220-243`, `tests/test_api_client.py:198-237` | **Tested** |
| History chronological order & `CHAT_HISTORY_LIMIT` truncation | `test_chat_history.py:33-85, 122-143` | **Tested** (count limit only) |
| Cross-user history & CRUD isolation | `test_isolation.py`, `test_conversations.py`, `test_chat_history.py:87-120` | **Tested** |
| **Provider network timeout (`ReadTimeout` / `ConnectTimeout`)** | Not tested in `OllamaProvider` | **MISSING** |
| **Malformed provider response (`None` message, non-JSON, int content)** | Not tested in `OllamaProvider` | **MISSING** |
| **Request / task cancellation (`asyncio.CancelledError`)** | Not tested | **MISSING** |
| **Concurrent duplicate `request_id` requests & `>30s`/failure race** | Not tested (`_inflight_events` never exercised concurrently) | **MISSING** |
| **Concurrent distinct requests to one conversation** | Not tested | **MISSING** |
| **Large / excessive prompt & character-budget truncation** | No prompt `max_length` or byte-budget test | **MISSING** |
| **Idempotency cache TTL expiry & bounded eviction** | Not tested | **MISSING** |
| **Multi-worker / restart idempotency** | Not supported by RAM cache | **ARCHITECTURAL GAP** |
| **Malformed JSON / unsupported `Content-Type` error consistency** | Not explicitly tested | **MISSING** |

---

## 10. Git Preservation Report

Verified read-only at audit completion:
- **Branch / HEAD:** `main` @ `6e6aa8674cb53e58b0a819b3875bf1859dad6da3`
- **Staged Files:** `0`
- **`git diff --check`:** Exited `0` (clean whitespace)
- **Modified Tracked Files (`7`, `556 insertions(+), 89 deletions(-)` — all preserved verbatim):**
  - `backend/app/core/config.py`, `backend/app/routers/chat.py`, `backend/app/schemas/__init__.py`, `backend/app/schemas/chat.py`, `backend/app/services/ai_provider.py`, `backend/app/services/chat_service.py`, `backend/tests/conftest.py`
- **Untracked Files Preserved:** `backend/tests/test_conversations.py`, `backend/tests/test_chat_history.py`, `11` pre-existing `docs/` reports, plus this newly created `docs/OLIVER_3_PHASE_2_2_3_CHAT_API_RELIABILITY_READINESS_AUDIT.md`.

---

## 11. Prioritized Implementation Roadmap

| Priority | Task & Objective | Exact Files Likely Changed | Dependencies | Required Tests | Security & Data Integrity Impact | Migration Needed? | Completion Criteria |
|---|---|---|---|---|---|---|---|
| **P1 (High)** | **Harden In-Memory Idempotency & In-Flight Coalescing:** Purge expired TTL entries, enforce bounded LRU/max cache size, validate `request_id` max length (`<=128`), align wait timeout (`>= OLLAMA_TIMEOUT`), prevent `_inflight_events` overwrite on timeout, and coalesce/propagate in-flight waiter behavior safely. | `backend/app/services/chat_service.py`, `backend/app/schemas/chat.py`, `backend/app/core/config.py` | Stage `2.2.2` | Concurrent duplicate `asyncio.gather` tests (hit, timeout, failure), TTL expiry & max-size eviction tests | Eliminates RAM memory leak and duplicate inference race under concurrent retries | **No** *(RAM hardening only)* | Concurrent duplicate & eviction tests pass in Category A & B |
| **P1 (High)** | **Release DB Session Before AI Wait / Eliminate `Idle in Transaction`:** Fetch conversation + history cleanly (`db.rollback()` or close/commit read transaction before `await`), run AI inference without holding an active PostgreSQL transaction, then persist turn atomically (re-checking conversation existence if needed). | `backend/app/services/chat_service.py`, *(optionally `routers/chat.py`)* | None | High-concurrency mocked AI wait test confirming `checkedout == 0` during inference wait; missing-on-commit (deleted mid-flight) clean `404` handling | Prevents PostgreSQL `QueuePool` starvation and `idle in transaction` locks under slow Ollama calls | **No** | Pool connections released during inference wait; Category A & B pass |
| **P2 (Medium)** | **Enforce Prompt & Multi-Turn Context Size Bounds:** Add `max_length` (e.g., `8000`–`16000` chars) on `ChatRequest.message` and `CHAT_HISTORY_MAX_CHARS` trimming oldest history turns if aggregate size exceeds budget. | `backend/app/schemas/chat.py`, `backend/app/core/config.py`, `backend/app/services/chat_service.py` | Stage `2.2.2` | Oversized prompt (`422`), character-budget history truncation keeping newest turns + current prompt intact | Prevents DoS memory/DB bloat and silent Ollama context overflow | **No** | Prompt/history size tests pass in Category A & B |
| **P2 (Medium)** | **Provider Timeout Split, Safe Payload Parsing & Typed Outage Result:** Use `httpx.Timeout(connect=5.0, read=self.timeout, write=10.0, pool=5.0)`, type-check `data` / `message` / `content` defensively, replace string-prefix outage detection with structured flag/status, and populate `ChatResponse.model` dynamically from `settings.OLLAMA_MODEL`. | `backend/app/services/ai_provider.py`, `backend/app/services/chat_service.py`, `backend/tests/conftest.py` | None | `ReadTimeout`, `ConnectTimeout`, malformed JSON (`{"message": null}`, non-JSON, int content), legitimate prompt echoing unavailable string, `CancelledError` cleanup | Eliminates fail-slow connect hangs, `AttributeError` misdiagnosis, and string-collision outages | **No** | Provider resilience tests pass in Category A & B |
| **P2 (Medium)** | **Logging & Exception Handler Hardening + Error Contract Tests:** Add URI credential regex (`://[^:@/\s]+:[^@/\s]+@`) to `SensitiveDataFilter`, optional global `Exception` handler in `main.py` returning sanitized `ErrorResponse(500)`, and tests for malformed JSON / `Content-Type`. | `backend/app/core/logging.py`, `backend/app/main.py` | None | Log scrubbing test for DB URLs, malformed JSON / non-JSON `422` tests, unhandled `500` sanitization test | Defense-in-depth against credential/path leakage | **No** | Security & logging tests green |
| **P3 (Optional / Phase 3–5 Prep)** | **Message Pagination & Durable Multi-Worker Idempotency:** Add `limit`/`offset` to `GET /api/conversations/{id}/messages`, per-conversation optimistic lock/versioning, and PostgreSQL `idempotency_keys` table for restart/multi-worker durability. | `routers/chat.py`, `services/chat_service.py`, `models/`, new Alembic `002_*.py` | Separate migration authorization (`oliver_migrator`) | Multi-worker idempotency & message pagination tests in Category B (`oliver_test`) | Enables safe Windows/Android multi-device sync (`Phase 3.4` / `Phase 5`) | **Yes** (`002_*` migration, separate auth required) | Authorized migration + Category B tests pass |

---

## 12. Explicit Operations NOT Performed

Per strict Stage `2.2.3` read-only authorization:
1. **No application source code, schemas, config, or tests modified.**
2. **No pytest suites executed** (neither Category A, Category B, nor desktop suites).
3. **No PostgreSQL DML, DDL, migrations, or role/permission changes executed.**
4. **No live Ollama calls or FastAPI server runs executed.**
5. **No SQLite files opened or repaired, and no Git staging, commits, resets, or pushes executed.**
