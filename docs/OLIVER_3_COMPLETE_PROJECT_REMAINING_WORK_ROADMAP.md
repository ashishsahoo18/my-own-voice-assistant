# OLIVER 3.0 — Complete Project Remaining Work Roadmap

**Roadmap Date:** 2026-12-05  
**Baseline HEAD:** `6e6aa8674cb53e58b0a819b3875bf1859dad6da3` (`main`)  
**Companion Audit:** `docs/OLIVER_3_COMPLETE_PROJECT_CURRENT_STATE_AUDIT.md`

---

## Status Definitions (Strict Part 7 Taxonomy)

Only these six statuses are used in the Completion Matrix below:
- `COMPLETE AND VERIFIED`
- `COMPLETE BUT NOT FULLY VERIFIED`
- `PARTIALLY COMPLETE`
- `NOT STARTED`
- `BLOCKED`
- `NOT APPLICABLE`

---

## 1. Phase 2.1A — PostgreSQL Foundation (Baseline & Final Validation)

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **2.1A.0 – 2.1A.10** | PostgreSQL infra, roles, `001_initial_schema`, `SEC-09`, live FastAPI read-only startup, post-migration backup & empty-schema restore | `COMPLETE AND VERIFIED` | Commits `d466b4b`..`6e6aa86`, Stage `2.1A.8C` & `2.1A.10` live DB/Docker/backup checks | Commit untracked `2.1A.9B`/`2.1A.10` docs when desired; populated-data backup/restore deferred until data exists | None | Populated row recovery not yet exercised (`0` app rows) | Done | Proceed to `2.1A.11` |
| **2.1A.11** | Category B PostgreSQL Test Isolation (`oliver_test`) | `NOT STARTED` | `conftest.py` Category B guard exists; `oliver_test` live table count = `0` (unmigrated) | Run pre-migration readiness check on `oliver_test`, apply `001_initial_schema` to `oliver_test` only, run `OLIVER_TEST_MODE=category_b` pytest suite, verify `oliver_db` untouched | `2.1A.10` | Misrouting tests to `oliver_db` (mitigated by `conftest.py` hard abort) | Low–Medium | **Authorize Stage 2.1A.11 next** |
| **2.1A.12** | PostgreSQL Application DML Validation (`oliver_app_user`) | `NOT STARTED` | Read-only `SELECT` & `get_db()` verified (`2.1A.8C`); no write/FK/rollback tests run on PostgreSQL | Test `INSERT/SELECT/UPDATE/DELETE`, `ON DELETE CASCADE`, rollback, pool recovery, and verify DDL + `alembic_version` write rejection using isolated canary/test DB or rollback | `2.1A.11` | Leaving canary test records in `oliver_db` if not rolled back/cleaned | Low–Medium | Authorize after `2.1A.11` |
| **2.1A.13** | PostgreSQL Foundation Final Closeout | `NOT STARTED` | Consolidated closeout report not yet created | Consolidate `2.1A.0–2.1A.12` evidence, confirm Category A + B + DML + backup/restore, doc-only commit prep | `2.1A.11`, `2.1A.12` | None | Low | Authorize after `2.1A.12` |

---

## 2. Phase 2.2 — Complete FastAPI Backend

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **2.2.1** | Backend architecture audit | `PARTIALLY COMPLETE` | `main.py`, `core/`, `models/`, `schemas/`, `routers/`, `services/`, `alembic/` inventoried in `CURRENT_STATE_AUDIT.md` | Produce formal Stage 2.2.1 gap/design spec (`routers/` vs `dependencies/` layout, pagination/sync schemas) | `2.1A.13` | Scope creep / duplicate models | Low | Authorize `2.2.1` after `2.1A.13` |
| **2.2.2** | Authentication & authorization | `COMPLETE BUT NOT FULLY VERIFIED` | `routers/auth.py`, `services/auth_service.py`, `core/security.py`, `dependencies.py` pass Category A (`7/7` + `3/3` token tests) | Verify against PostgreSQL (Category B); optionally add device-scoped token binding & account deactivation tests | `2.1A.11`, `2.2.1` | Naive/tz datetime edge cases on PostgreSQL vs SQLite | Low | Verify on PostgreSQL in `2.2.8` |
| **2.2.3** | Conversation & message APIs | `PARTIALLY COMPLETE` | `POST /api/chat`, `GET /api/conversations`, `GET /api/conversations/{id}/messages` exist | Add `POST /api/conversations`, `PATCH /api/conversations/{id}`, `DELETE /api/conversations/{id}` (CASCADE), pagination (`limit`/`offset`/cursor), consistent timestamps | `2.2.1` | Breaking existing `desktop/api_client` assumptions | Medium | Implement in Phase 2.2 |
| **2.2.4** | Device management | `PARTIALLY COMPLETE` | `POST /api/devices/register`, `GET /api/devices` exist (`routers/devices.py`) | Add `DELETE /api/devices/{id}` revocation, device-to-auth association (`device_id` on sessions/tokens if approved), Windows/Android validation | `2.2.1`, Alembic migration if schema changes | Schema change requires new Alembic revision | Low–Medium | Implement in Phase 2.2 |
| **2.2.5** | Assistant execution API (`ChatService`) | `PARTIALLY COMPLETE` | `ChatService.process_chat()` calls `ai_provider.generate_response(prompt)` and persists messages; `ai_provider.py` connects to Ollama | Load recent conversation history context for multi-turn replies, replace hardcoded `"ollama/llama3.2"` with active model, move `request_id` idempotency out of RAM-only dict if durable sync needed | `2.2.3` | Context window bloat, slow Ollama latency under HTTP timeout | Medium | Upgrade `ChatService` in Phase 2.2 |
| **2.2.6** | Realtime communication (WebSockets) | `NOT STARTED` | No `WebSocket` endpoints or `ws` routes exist in `backend/app/` | Assess whether REST polling + SSE/WS streaming is needed for desktop/Android; implement authenticated `/ws/chat` if justified | `2.2.3`, `2.2.5` | Unnecessary complexity if REST + sync suffices | Medium | Evaluate in `2.2.1` design audit |
| **2.2.7** | Health & observability | `COMPLETE BUT NOT FULLY VERIFIED` | `GET /api/health`, `SensitiveDataFilter`, request timing middleware exist (`main.py`, `health.py`, `logging.py`) | Verify readiness under PostgreSQL + Ollama offline/degraded states; audit URI credential scrubbing in exception logs | `2.1A.11` | Exception trace leaking DB URL if `SensitiveDataFilter` misses URI syntax | Low | Verify & harden in `2.2.7` |
| **2.2.8** | Backend integration testing | `PARTIALLY COMPLETE` | `14/14` Category A tests pass; `0` Category B PostgreSQL integration tests run | Add tests for new conversation/device/context/sync routes; execute full Category A + Category B suite against `oliver_test` | `2.2.2`–`2.2.7` | Flaky async/rate-limiter interactions | Medium | Gate before Phase 3 & 4 |

---

## 3. Phase 3 — Windows Desktop Integration

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **3.1** | Desktop architecture audit | `PARTIALLY COMPLETE` | `main.py`, `ui/`, `desktop/api_client/`, `database/`, `voice/`, `browser/`, `productivity/` inspected | Produce dedicated desktop integration & SQLite sync design plan | `2.2.8` | Breaking existing OLIVER 2.0 cockpit workflows | Low | Start after Phase 2.2 |
| **3.2** | Backend connectivity | `PARTIALLY COMPLETE` | `OLIVERBackendClient` + `AuthManager` + `WindowsCredentialStore` exist; `ui/chat.py` handles `/backend login|logout|status` & `ai.ask` | Add registration, device registration (`POST /api/devices/register`), conversation listing/loading, profile/preferences sync, safe login flow without console plaintext password echo | `2.2.3`–`2.2.5`, `3.1` | Plaintext password logged in `/backend login <email> <pw>` command feed | Medium | Complete in Phase 3.2 |
| **3.3** | Offline SQLite support | `PARTIALLY COMPLETE` | `database/oliver.db` (`database/database.py`, `memory/unified_db.py`) + `auto_fallback_local` in `ui/chat.py:637-643` | Persist offline conversations/messages cleanly, detect backend/network state, queue pending ops without duplicate sends, investigate pre-existing `idx_reminders_lease` defect separately | `3.1`, `3.2` | Duplicate messages during flaky network; `oliver.db` index corruption | Medium–High | Design outbox schema before coding |
| **3.4** | Desktop synchronization engine | `NOT STARTED` | Only single-request `AmbiguousTimeoutError` + `reconcile_conversation()` exists | Build persistent pending-op queue, stable UUIDs, idempotent sync worker, retry/backoff, conflict policy, recovery after restart | `2.2.5`, `3.3` | Sync loops or silent overwrites | High | Requires formal conflict policy first |
| **3.5** | Desktop UI integration | `PARTIALLY COMPLETE` | `BACKEND` status badge in `ui/app.py`, `/backend` commands in `ui/chat.py` | Add masked login/register modal, conversation switcher/history panel, sync status & offline indicator, device management settings while preserving HUD | `3.2`–`3.4` | Threading deadlock in CustomTkinter (`UIEventQueue` must be used) | Medium | Implement after `3.4` |
| **3.6** | Desktop integration testing | `PARTIALLY COMPLETE` | `440` root tests collected (`test_api_client.py` + `tests/regression/` + `test_stage*`) | Re-run full 440-test suite; add online/offline/reconnection/sync/device tests with live backend (`oliver_test`) | `3.2`–`3.5` | GUI tests blocked in headless CI without display | Medium | Execute after `3.5` |
| **3.7** | Windows packaging | `NOT STARTED` | `pyinstaller` not installed; zero `.spec`/`setup.py`/installer scripts; `requirements.txt` missing packages noted in `FINAL_RELEASE_AUDIT.md` | Fix `requirements.txt` completeness, create PyInstaller spec/installer, bundle Vosk/assets safely (no `.env`/secrets), test clean-machine startup | `3.6` | Antivirus false positives, missing DLLs (`pyaudio`, `vosk`), bundled secrets | Medium–High | Defer to late Phase 3 / Phase 11 |

---

## 4. Phase 4 — Android Mobile Application (Flutter + Dart)

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **4.1** | Flutter project audit & foundation | `BLOCKED` | Zero Flutter/Dart files in repo; `flutter`, `dart`, `adb` all `NOT_FOUND` on host PATH | Install Flutter SDK + Android SDK/platform-tools; scaffold `mobile/` Flutter app, state management, config, routing, error handling | `2.2.8` + Host SDK install | Missing host SDK blocks all mobile builds | Medium | Install Flutter/Android SDK when starting Phase 4 |
| **4.2** | Android authentication | `NOT STARTED` | No mobile codebase | Implement login/register/logout, `flutter_secure_storage` for refresh tokens, auto token refresh, session restore | `4.1`, `2.2.2` | Plaintext token leak if `SharedPreferences` used mistakenly | Medium | Build in Phase 4.2 |
| **4.3** | Main mobile interface | `NOT STARTED` | No mobile codebase | Build Home, Assistant/Chat, Conversation History, Settings, Profile/Devices, Online/Offline/Sync indicators | `4.1` | Screen-size / dark-theme inconsistency | Medium | Build in Phase 4.3 |
| **4.4** | Chat & conversation integration | `NOT STARTED` | No mobile codebase | Integrate create/list/load/paginate/send/delete conversation APIs + loading & error states | `4.2`, `4.3`, `2.2.3`, `2.2.5` | Timeout/retry duplicates without client UUIDs | Medium | Build in Phase 4.4 |
| **4.5** | Android voice input | `NOT STARTED` | No mobile codebase | Implement Android mic permissions, denial/retry UX, STT plugin (`speech_to_text`), start/stop recording | `4.3` | OEM mic background limits, runtime permission edge cases | Medium | Build in Phase 4.5 |
| **4.6** | Android voice output | `NOT STARTED` | No mobile codebase | Implement Android TTS (`flutter_tts`), start/stop/barge-in interruption, speech settings | `4.3` | Audio focus conflicts with STT | Low–Medium | Build in Phase 4.6 |
| **4.7** | Android device registration | `NOT STARTED` | No mobile codebase | Register Android device via `POST /api/devices/register`, list & revoke devices | `4.2`, `2.2.4` | Duplicate device rows on app reinstall without stable device ID | Low | Build in Phase 4.7 |
| **4.8** | Mobile offline storage | `NOT STARTED` | No mobile codebase | Implement SQLite/Drift local cache for conversations, pending outbox, settings, sync metadata | `4.1` | Unencrypted sensitive cache if not scoped properly | Medium | Build in Phase 4.8 |
| **4.9** | Mobile synchronization | `NOT STARTED` | No mobile codebase | Implement connectivity monitor, outbox queue, idempotent sync, conflict detection, retry/backoff matching Windows sync spec | `3.4`, `4.8` | Sync divergence between Windows and Android specs | High | Share exact sync protocol with Phase 3.4 |
| **4.10** | Android integration & release testing | `NOT STARTED` | `adb` not found; no builds exist | Test auth, chat, voice, device reg, offline/reconnect/sync, permissions, battery, multiple screen sizes; build debug APK first | `4.2`–`4.9` | No emulator or physical Android device attached | Medium–High | Verify on emulator + real Android device |

---

## 5. Phase 5 — Cross-Platform Synchronization

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **5.1 – 5.6** | Shared identity, shared conversations, message consistency, concurrent ops, conflict handling, recovery testing | `NOT STARTED` | No multi-device sync engine or Android client exists yet | Define canonical server timestamps/sequence ordering, implement conflict strategy (append/CRDT-like message IDs + LWW metadata), test simultaneous & offline/reconnect Windows↔Android sync | `2.2.8`, `3.4`, `4.9` | Clock skew between Windows/Android, duplicate messages on timeout retries | High | Design protocol before `3.4` & `4.9` |

---

## 6. Phase 6 — AI Intelligence & Assistant Capabilities

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **6.1** | Local AI reliability | `COMPLETE BUT NOT FULLY VERIFIED` | `llama3.2:latest` (`2.0 GB`) verified via `ollama list`; `ai/ai_service.py` + `backend/app/services/ai_provider.py` implemented; `GET /api/health` returned `ollama_status: online` | Stress-test cold model load, timeouts, and unavailable-Ollama recovery under concurrent backend load | `2.2.5` | Slow CPU/GPU inference causing client timeouts | Low–Medium | Verify in `2.2.8` & `6.5` |
| **6.2** | Conversation context | `PARTIALLY COMPLETE` | Desktop `ai/memory*.py` exists; backend `ChatService` does **not** pass conversation history to Ollama | Implement bounded context window retrieval + memory controls in `ChatService` without leaking across users | `2.2.5` | Prompt bloat / cross-tenant context leak if filtering omitted | Medium | Implement in `2.2.5` / `6.2` |
| **6.3** | Assistant task execution | `COMPLETE BUT NOT FULLY VERIFIED` | `agent/executor.py`, `execution/engine.py`, `security/policy_engine.py`, `security/confirmation.py` exist with regression tests | Re-verify desktop task execution & expose/coordinate safe backend/mobile task invocation boundaries if needed | `3.6`, `6.1` | Accidental shell/file side effects without policy gate | Medium | Re-run regression suite & audit |
| **6.4** | Assistant productivity features | `PARTIALLY COMPLETE` | `productivity/` & `skills/builtin/` exist on Windows; backend has no shared reminders/notes/tasks tables or endpoints yet | Decide whether notes/reminders/tasks stay desktop-local or sync via backend (requires new Alembic migrations + mobile UI) | `2.2.3`, `3.3`, `4.3` | Schema expansion & sync conflicts on mutable tasks/reminders | Medium–High | Scope sync boundary in `2.2.1` |
| **6.5** | AI quality testing | `NOT STARTED` | Basic unit tests exist (`test_llm_provider.py`), no end-to-end multi-turn/long-context/latency benchmark run | Run structured live Ollama benchmark across multi-turn conversations, timeouts, and offline fallback | `6.1`–`6.4` | Non-deterministic LLM outputs in assertions | Low–Medium | Execute after `6.2` |

---

## 7. Phase 7 — Voice System Completion

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **7.1 – 7.4** | Windows mic validation, wake-word (`Hey/Hello OLIVER`), STT (`Vosk`/Google), TTS (`pyttsx3`) | `COMPLETE BUT NOT FULLY VERIFIED` | `voice/` modules + `test_stage2a/2d/2e` exist; unit/mock tests collected; **no physical hardware mic/speaker test performed in Stage 2.1A** | Execute real Windows microphone, dual wake-phrase, noise, barge-in, and `pyttsx3`/audio-device-switch hardware validation | None (can test on Windows anytime) | Host mic permissions, Vosk model path availability, audio feedback loops | Medium | Schedule dedicated hardware test pass |
| **7.5 – 7.6** | Android voice validation & cross-platform voice behavior | `NOT STARTED` | No Android app exists | Validate Android STT/TTS on physical phone & ensure unified voice-to-conversation pipeline | `4.5`, `4.6`, `7.1` | OEM background audio limits, Android permission denial recovery | Medium | Execute during Phase 4.10 / Phase 7 |

---

## 8. Phase 8 — Automation & Operating-System Integration

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **8.1 – 8.2** | Windows automation & automation safety | `COMPLETE BUT NOT FULLY VERIFIED` | `browser/`, `skills/builtin/`, `productivity/scheduler.py`, `security/` implemented with regression tests; Windows Task Scheduler OS registration not verified | Audit existing automation allowlists/confirmations, verify Windows Task Scheduler registration if required, re-run regression tests | `3.6` | Destructive OS/file/browser action if confirmation bypassed | Low–Medium | Audit & verify alongside `3.6` |
| **8.3** | Android-specific automation | `NOT STARTED` | No Android app exists | Implement supported Android-safe intents/notifications/reminders respecting Android permissions & battery limits | `4.1`, `4.7` | Android background execution restrictions | Medium | Implement in Phase 8 after Phase 4 |
| **8.4** | Automation integration testing | `NOT STARTED` | Desktop regression tests collected (`test_browser_skill.py`, `test_productivity_skill.py`, `test_security_policy.py`); Android untested | Run full desktop + Android automation integration suite | `8.1`–`8.3` | Display/device dependencies | Medium | Run in Phase 8 |

---

## 9. Phase 9 — Security, Reliability & Performance

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **9.1 – 9.3** | Auth security, API security, Database security | `PARTIALLY COMPLETE` | `2.1A.9` verified DB roles/ACL/`SEC-09`; `backend/tests` verified auth/token reuse/isolation on SQLite | Re-audit after new Phase 2.2 endpoints, WebSockets, and Android client; test rate limiting & PostgreSQL pool exhaustion | `2.2.8`, `4.10` | New endpoints bypassing `get_current_user` or rate limits | Medium | Audit after Phase 2.2 & 4 |
| **9.4** | Local data security | `PARTIALLY COMPLETE` | `WindowsCredentialStore` uses DPAPI `keyring`; `database/oliver.db` has pre-existing `idx_reminders_lease` defect | Audit desktop SQLite permissions/logging, repair `idx_reminders_lease` if authorized, audit Android `flutter_secure_storage` & local cache | `3.3`, `4.8` | Plaintext refresh tokens or PII in logs/local storage | Medium | Audit in Phase 9 |
| **9.5 – 9.6** | Reliability & performance | `NOT STARTED` | Only `GET /api/health` timing observed (`1.33s`) | Measure startup/API/DB/Ollama/voice/sync latencies; test crash, DB restart, Ollama offline, and interrupted sync recovery | `5.6`, `7.6`, `8.4` | Unbounded sync backlog or pool starvation | Medium–High | Execute in Phase 9 |

---

## 10. Phase 10 — Complete System Testing

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **10.1 – 10.5** | Backend, Windows, Android, E2E cross-platform journey (15 steps) & full regression campaign | `NOT STARTED` | Only Stage `2.1A` unit/startup/backup checks completed | Execute full backend + Windows + Android + 15-step cross-platform test campaign using dedicated test accounts (`oliver_test` / test users) + re-run all 440+14 regression tests | Phases `2.2`–`9` | Cross-device race conditions & regression failures | High | Execute only after Phases `2.2`–`9` pass |

---

## 11. Phase 11 — Packaging and Release

| Stage ID | Task | Current Status | Evidence | Remaining Work | Dependencies | Risks | Estimated Complexity | Recommended Next Action |
|---|---|---|---|---|---|---|---|---|
| **11.1 – 11.5** | Windows packaging, Android debug/release build, backend deployment docs, final docs, release audit | `NOT STARTED` | `pyinstaller`, `flutter`, `dart`, `adb` absent; `README.md` outdated (`FINAL_RELEASE_AUDIT.md`); backup runbook exists (`docs/OLIVER_3_POSTGRESQL_BACKUP_RECOVERY_RUNBOOK.md`) | Build Windows dist/installer, Android signed APK/AAB (with separate approval), deployment & user docs, and run final zero-defect release audit | Phase `10` | Missing signing keys, broken packaged paths, accidentally bundling `.env`/DBs | High | Execute only after Phase 10 passes |

---

## 12. Phase Dependencies, Execution Order & Effort Estimates

### Critical-Path Dependency Chain
```text
Stage 2.1A.11 (Category B oliver_test)
  └─► Stage 2.1A.12 (PostgreSQL App DML)
        └─► Stage 2.1A.13 (2.1A Closeout)
              └─► Phase 2.2 (Complete FastAPI Backend: Context, CRUD, Pagination, Sync, WS)
                    ├──► Phase 3 (Windows Desktop UI + Outbox/Sync + Tests)
                    └──► Phase 4 (Install Flutter/Android SDK + Build Android App)
                                └─► Phase 5 (Cross-Platform Windows ↔ Android Sync)
                                      └─► Phases 6–9 (AI, Hardware Voice, Automation, Security/Perf)
                                            └─► Phase 10 (Full System & 15-Step E2E Testing)
                                                  └─► Phase 11 (Windows/Android Packaging & Release)
```
*(Note: Stage 7.1 Windows hardware microphone validation and `database/oliver.db` `idx_reminders_lease` inspection/repair can run in parallel whenever authorized.)*

### Estimated Remaining Effort by Phase
- **Phase 2.1A Remaining (`2.1A.11–2.1A.13`):** **Small** (focused test & verification stages; 3 incremental stages).
- **Phase 2.2 (Complete FastAPI Backend):** **Medium** (conversation CRUD/pagination, `ChatService` multi-turn context, device revocation, durable idempotency/sync endpoints, Category B tests).
- **Phase 3 (Windows Desktop Integration):** **Medium–Large** (already has `desktop/api_client/` & `/backend` commands; needs GUI auth/history, offline outbox/SQLite sync engine, packaging).
- **Phase 4 (Android Mobile App — Flutter):** **Large** (greenfield: requires installing Flutter/Android SDKs plus building auth, UI, chat, STT/TTS, device reg, offline SQLite, sync, APK testing).
- **Phase 5 (Cross-Platform Sync):** **Medium–Large** (protocol unification, conflict resolution, concurrency & recovery testing).
- **Phase 6–8 (AI, Voice Hardware & Automation):** **Medium** (most desktop modules already exist; needs backend context, physical Windows mic/speaker verification, and Android voice/automation).
- **Phase 9–11 (Security/Perf, Full System Testing, Packaging & Release):** **Medium–Large** (E2E campaign, Windows installer, Android release build, documentation suite).

### Exact Next Stage to Authorize
**Authorize `Stage 2.1A.11 — Category B PostgreSQL Test Isolation`** (inspect `conftest.py`, verify `oliver_test_user` privileges, apply `001_initial_schema` to `oliver_test` only, run `OLIVER_TEST_MODE=category_b pytest`, and verify `oliver_db` and SQLite files remain untouched).

---

*End of OLIVER 3.0 Complete Project Remaining Work Roadmap — Read-only planning artifact; no code or database changes made.*
