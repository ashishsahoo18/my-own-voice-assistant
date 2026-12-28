# OLIVER 3.0 — Safe Project Startup & Runtime Validation Report

**Stage:** Safe Project Startup & Runtime Launch (No Code/Schema Modifications)  
**Report Date:** 2026-12-23  
**Git Branch / HEAD:** `main` @ `cbd5d806d3480b8f73c9428e5518cff72130216c`  
**Final Verdict:** **CONDITIONAL PASS** *(Isolated FastAPI on `oliver_test`, Ollama `llama3.2:latest`, verified SQLite backup, and CustomTkinter desktop UI with preloaded Vosk/SAPI5 all started and remain running cleanly; desktop productivity scheduler logs non-fatal pre-existing `idx_reminders_lease` SQLite `database disk image is malformed` warnings, and user authentication remains pending interactive login.)*

---

## 1. Executive Summary

OLIVER 3.0's FastAPI backend and Windows desktop application were safely started and verified without altering application code, voice configuration, `.env`, or production PostgreSQL data:
- **SQLite Protection:** Created and verified `database/backups/oliver_pre_runtime_20261223.db` (`192,512` bytes) via `sqlite3.Connection.backup()` before launching `python main.py` (all 26 tables, zero row count differences against `database/oliver.db`).
- **PostgreSQL Isolation:** Launched FastAPI (`127.0.0.1:8000`, `workers=1`) using process-level `DATABASE_URL` overriding `backend/.env` strictly to **`oliver_test`** as **`oliver_test_user`** (`alembic_version = 001_initial_schema`, `can_connect(oliver_db) = False`).
- **Ollama Online:** `http://127.0.0.1:11434/api/tags` returned HTTP `200` with `llama3.2:latest`.
- **FastAPI Verified & Running:** `/openapi.json` (`200`, `15` paths) and `/api/health` (`200`, `database: "connected"`, `ollama_status: "online"`, `ollama_model: "llama3.2:latest"`) succeeded cleanly.
- **Desktop GUI Verified & Running:** `python main.py` (`BACKEND_MODE=backend`, `BACKEND_URL=http://127.0.0.1:8000`) opened `OLIVER 2.0 — Windows AI Cockpit` (`PID 11548`, `MainWindowHandle 2821152`, `Responding: True`), preloaded local Vosk (`vosk-model-small-en-us-0.15`), and polled `GET /api/health` (`200 OK`) successfully.

---

## 2. Startup Environment & Git Preservation Status

- **OS / Python:** `Windows-11-10.0.26300-SP0`, `Python 3.13.5` (system global Python; `.venv` not used).
- **Docker Container:** `oliver_postgres` (`postgres:16.8`), `Up 12 hours (healthy)`, bound to `127.0.0.1:5432->5432/tcp`.
- **Git Branch / HEAD:** `main` @ `cbd5d806d3480b8f73c9428e5518cff72130216c` (`0` commits, `0` staging, `git diff --check` exited `0`). All `25` modified tracked files and `16` prior untracked files preserved intact (desktop runtime created temporary `database/oliver.db-shm` & `database/oliver.db-wal` WAL sidecars during execution).

---

## 3. PostgreSQL Database Isolation Evidence

| Check | Result |
|---|---|
| **Sanitized Target URL** | `postgresql+psycopg://oliver_test_user:***@127.0.0.1:5432/oliver_test` |
| **Live Connected Database / User / Port** | `oliver_test` / `oliver_test_user` / `5432` |
| **Alembic Revision (`oliver_test`)** | `001_initial_schema` |
| **`oliver_test_user` CONNECT on `oliver_db`** | `False` (`has_database_privilege` verified) |
| **Post-Launch `pg_stat_activity`** | Strictly `1` idle connection (`datname='oliver_test'`, `usename='oliver_test_user'`); **`0` connections on `oliver_db` or `oliver_restore_verify`** |
| **Row Counts (`oliver_db`, `oliver_test`, `oliver_restore_verify`)** | `0` rows across `users`, `conversations`, `messages` |

---

## 4. SQLite Backup Location & Integrity Result

- **Source File Preserved:** `database/oliver.db` (`192,512` bytes, `07-11-2026 19:38:26`), `backend/oliver_dev.db` (`94,208` bytes, `07-11-2026 18:12:44`).
- **Backup Created (`sqlite3.Connection.backup()`):** `database/backups/oliver_pre_runtime_20261223.db` (`192,512` bytes, `23-12-2026 20:23:35`).
- **Row Parity Verification:** `ROW_COUNT_DIFFS: []` across all 26 tables (`data_migration_log`: 9, `messages`: 8, `schema_migrations`: 4, `sessions`: 1, `sqlite_sequence`: 3).
- **SQLite Integrity Check (`PRAGMA quick_check` / `PRAGMA integrity_check`):** Both source and backup identically report ONLY the pre-existing `idx_reminders_lease` btree defect (`*** in database main *** Tree 47 page 47: btreeInitPage() returns error code 11`, confirmed on `sqlite_master` as `('index', 'idx_reminders_lease', 'reminders', 47)`), intentionally left unrepaired per preservation rules.

---

## 5. Ollama Status

- Endpoint `http://127.0.0.1:11434/api/tags` responded **`200 OK`** with `models=['llama3.2:latest']`. No models downloaded or modified.

---

## 6. FastAPI Backend Status

- **Task / Process:** Daemon `task-5876` (`uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1`, server `PID 20596`).
- **Startup Log:** Verified `Alembic migration head verified successfully: revision 001_initial_schema` with zero exceptions.
- **Endpoint Probes:**
  - `GET /openapi.json` → `200 OK` (`15` route paths)
  - `GET /api/health` → `200 OK` (`status="ok"`, `version="3.0.0"`, `database="connected"`, `ollama_status="online"`, `ollama_model="llama3.2:latest"`)
- **State:** Remains running on `127.0.0.1:8000`.

---

## 7. Desktop UI & Authentication Status

- **Task / Process:** Daemon `task-5883` (`BACKEND_MODE=backend BACKEND_URL=http://127.0.0.1:8000 python main.py`, GUI `PID 11548`).
- **Window Status:** `MainWindowHandle: 2821152`, `MainWindowTitle: OLIVER 2.0 — Windows AI Cockpit`, `Responding: True`.
- **Connectivity:** Desktop telemetry successfully polled `GET http://127.0.0.1:8000/api/health` (`200 OK`, verified in FastAPI access log at `20:26:36`).
- **Authentication State:** Unauthenticated at cold startup (`oliver_test` contains `0` users). Interactive testing must register/sign in a test user (`/api/auth/register` + `/backend login <email> <password>`).

---

## 8. Voice Subsystem & Audio Hardware Status

- **Vosk Local STT:** Desktop startup log confirms `vosk-model-small-en-us-0.15` preloaded asynchronously (`Reading i-vector extractor`, `HCLr.fst`, `Gr.fst`, `word_boundary.int`) without blocking the UI thread.
- **Audio Hardware / SAPI5 / Kill Switch / Config (Verified Prior to Launch):** Default recording device Index `1` (`Microphone Array (Intel® Smart Sound Technology)`), default playback device Index `3` (`Speaker (Realtek(R) Audio)`), `2` SAPI5 voices (`Microsoft David Desktop`, `Microsoft Zira Desktop`), Kill Switch inactive (`False`), and `config/voice_settings.json` preserved (`fallback_external_allowed=false`, `wake_word_enabled=false`, `auto_send_voice=true`). Clean shutdown verified earlier in `7.13 ms` (left running now for interactive testing).

---

## 9. Warnings & Observations

- **Non-Fatal Pre-Existing Scheduler Warning (`database/oliver.db`):** `task-5883` stderr logs `Unexpected error in scheduler loop: database disk image is malformed` (`productivity/scheduler.py:99` → `productivity/store.py:437` `claim_due_reminders`), caused by the pre-existing `idx_reminders_lease` defect in `database/oliver.db`. The transaction rolled back safely and did **not** crash or block the CustomTkinter UI or voice/backend integration.

---

## 10. Running Processes Left Active

| Task ID | Component | Host / Target | PID | Status |
|---|---|---|---|---|
| `task-5876` | FastAPI (`uvicorn backend.app.main:app`) | `127.0.0.1:8000` → `oliver_test` (`oliver_test_user`) | `20596` | Running (Daemon) |
| `task-5883` | OLIVER Desktop (`python main.py`) | `BACKEND_MODE=backend` (`OLIVER 2.0 — Windows AI Cockpit`) | `11548` | Running (Daemon, `Responding: True`) |

---

## 11. Final Verdict

**Verdict: CONDITIONAL PASS**

Both FastAPI (`oliver_test`) and the OLIVER desktop GUI (`BACKEND_MODE=backend`) started cleanly, remain running and connected without modifying production data, and are ready for interactive testing. Condition noted: pre-existing `idx_reminders_lease` scheduler rollback errors in `database/oliver.db` remain unrepaired by rule, and test authentication (`/backend login`) is left for interactive operator entry.
