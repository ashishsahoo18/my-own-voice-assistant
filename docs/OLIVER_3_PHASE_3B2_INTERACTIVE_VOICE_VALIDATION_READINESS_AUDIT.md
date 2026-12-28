# OLIVER 3.0 — Phase 3B.2: Interactive Voice Validation Readiness & Safe Test Environment Audit

**Stage:** Phase 3B.2 — Interactive Voice Validation Readiness & Safe Test Environment Audit (Strictly Read-Only)  
**Report Date:** 2026-12-23  
**Git Branch / HEAD:** `main` @ `cbd5d806d3480b8f73c9428e5518cff72130216c`  
**Final Verdict:** **READY WITH CONDITIONS**

---

## 1. Executive Summary

Phase 3B.2 audited (strictly read-only) both:
1. **Why Phase 3B.1 recorded zero RMS on ambient frames** — Proven caused by a ~`200 ms` Intel SST / MME DMA warmup (`frame 0` is always `0` RMS, ramping `[0, 6, 10, 17, 1478, ...]` by frame 4 / `~256–320 ms`), **NOT** by Windows privacy blocks (`HKCU`/`HKLM` microphone consent is `Allow`) or mute state; the default microphone Index `1` (`Microphone Array`) IS actively capturing live audio.
2. **How to isolate FastAPI, PostgreSQL, and SQLite safely during manual interactive validation** — Launching FastAPI without overriding `DATABASE_URL` connects directly to **production `oliver_db` (`backend/.env`)**, and launching `python main.py` opens `database/oliver.db` via `UnifiedDatabase` (`core/config.py:166`, `memory/unified_db.py:220`). Safe interactive validation IS achievable using process-level `DATABASE_URL` override to `oliver_test` (`oliver_test_user`) **plus** preserving/isolating `database/oliver.db` and restoring `config/voice_settings.json` afterward.

---

## 2. Phase 3B & Phase 3B.1 Evidence Review

- **Phase 3B ([OLIVER_3_PHASE_3B_LOCAL_ENGLISH_VOICE_PIPELINE_IMPLEMENTATION_REPORT.md](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/docs/OLIVER_3_PHASE_3B_LOCAL_ENGLISH_VOICE_PIPELINE_IMPLEMENTATION_REPORT.md)):** All automated suites passed (`202/202` desktop/voice/UI/API client, `46/46` Category A, `46/46` Category B, static compile/startup checks).
- **Phase 3B.1 ([OLIVER_3_PHASE_3B1_LIVE_HARDWARE_VALIDATION_REPORT.md](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/docs/OLIVER_3_PHASE_3B1_LIVE_HARDWARE_VALIDATION_REPORT.md)):** Non-destructive live probes confirmed PyAudio stream open (`10/10`, avg `621.83 ms`), stream teardown (`112.62 ms`), Vosk English preload (`781.91 ms`), live stream cancellation (`529.58 ms`), and SAPI5 COM shutdown (`7.13 ms`, `0` leaked threads). Remaining manual interactive items:
  1. `10` spoken human end-to-end `/api/chat` + audible SAPI5 playback runs.
  2. UI `🚨 EMERGENCY STOP` during active human speech capture.
  3. Acoustic Microphone Barge-In during live audible SAPI5 output.
  4. UI `Auto Send Voice = OFF` draft review & manual `SEND`.
  5. Full application UI shutdown (`WM_DELETE_WINDOW` / `destroy()`).

---

## 3. Safe Backend & Desktop Environment Isolation Audit

### 3.1 FastAPI Database Target & Override Safety
- **Default `backend/.env` target:** `DATABASE_URL = postgresql+psycopg://oliver_app_user:***@127.0.0.1:5432/oliver_db`. Running `uvicorn backend.app.main:app` directly without env overrides **will connect to and write into production `oliver_db`**.
- **Process-Level Isolation (`oliver_test`):**
  - `backend/app/core/config.py` uses `pydantic_settings.BaseSettings`, where **process environment variables override `backend/.env`**.
  - Setting `$env:DATABASE_URL="postgresql+psycopg://oliver_test_user:<POSTGRES_TEST_PASSWORD>@127.0.0.1:5432/oliver_test"` solely inside the uvicorn launch shell isolates FastAPI cleanly to `oliver_test` without editing `backend/.env`.
  - **PostgreSQL ACL Verification (`oliver_postgres` `16.8`):**
    - `oliver_test_user` **has `CONNECT` on `oliver_test` (`t`)** and **cannot connect to `oliver_db` (`can_connect = f`)**.
    - `oliver_test_user` holds `SELECT,INSERT,UPDATE,DELETE` on `users`, `conversations`, `messages`, `devices`, `refresh_tokens`, and `alembic_version` inside `oliver_test`.
    - *(Note: `oliver_test_user` inherits `PUBLIC CONNECT` on `oliver_restore_verify`, as documented since Phase 2.1A.12A; explicit `DATABASE_URL` targeting `oliver_test` prevents touching `oliver_restore_verify`.)*
  - **Startup Check Safety (`backend/app/main.py`):** `_verify_startup_schema()` runs `SELECT version_num FROM alembic_version` (`001_initial_schema`) — read-only, zero writes to `oliver_db`. No background scheduler inside FastAPI writes to PostgreSQL on startup.
  - **Cleanup After Testing:** Interactive test users/conversations/messages created in `oliver_test` can be cleaned afterward by running the same `DELETE FROM public.<app_table>` sequence used in `backend/tests/conftest.py` (preserving `alembic_version`, `oliver_db`, and `oliver_restore_verify`).
  - **Uvicorn Worker Count:** Keep single-worker default (`--workers 1`) so process-local `_idempotency_cache` / `_inflight_entries` behave deterministically.

### 3.2 CRITICAL Desktop SQLite Side-Effect Finding (`database/oliver.db`)
- Launching `python main.py` creates `OliverApp` -> `AshishAssistant()` -> `UnifiedDatabase()` (`memory/unified_db.py:220`), whose default `db_path` reads `get_config().storage.database_path` (`core/config.py:166`: **`database/oliver.db`**) and calls `_initialize_database()` (opening WAL mode and DDL/index checks on `database/oliver.db`, which carries the known pre-existing `idx_reminders_lease` defect), alongside `ChatStore` opening `database/ayra_chat.db` (`20,480` B).
- **Condition:** Before launching `python main.py` interactively, the operator must either preserve/copy `database/oliver.db` (`192,512` B, `07-11-2026 19:38:26`) as a read-only backup checkpoint or expect its WAL/mtime metadata to change during interactive desktop startup. Do **NOT** launch `python main.py` until that preservation decision is acknowledged.

### 3.3 Desktop Config & Backend Routing Requirements
- `core/config.py` defaults `BACKEND_MODE="local"` and `BACKEND_URL="http://127.0.0.1:8000"`. To route `ai.ask` utterances through FastAPI `/api/chat`, the desktop process shell must set `$env:BACKEND_MODE="backend"` (temporary env var, leaving code/.env untouched), and the operator must register/login a test account inside `oliver_test`.
- Non-AI local tool commands (e.g., time/files/system tools) route locally without hitting `/api/chat`; for the 10 `/api/chat` runs, use natural conversational/AI questions (e.g., *"Explain recursion in two sentences"*) so `oliver_router` selects `ai.ask`.
- `ui/setting.py:save_settings()` writes `config/voice_settings.json`; after testing `Auto Send Voice = OFF`, the operator must restore `auto_send_voice: true` in `Settings` (keeping `wake_word_enabled=false` and `fallback_external_allowed=false`).

---

## 4. Windows Audio Readiness Investigation (Why RMS Was `0.0`)

Read-only inspection of Windows registry, PyAudio host APIs, `sounddevice`, and a `20`-frame (`1.28s`) capture buffer on the default input device proved:

1. **Windows Microphone Privacy Permissions (Unblocked):**
   - `HKCU\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone` → **`Allow`**
   - `HKCU\...\ConsentStore\microphone\NonPackaged` → **`Allow`**
   - `HKLM\...\ConsentStore\microphone` → **`Allow`**
2. **Selected Default Devices:**
   - PyAudio default input: Index `1`, `Microphone Array (Intel® Smart Sound Technology for Digital Microphones)` (`MME`, `4` ch, `44100.0 Hz`, `defaultLowInputLatency: 0.09s`; also exposed on `DirectSound` Index `7`, `WASAPI` Index `14`, and `WDM-KS` Indexes `26–29`).
   - `sounddevice.default.device`: `[1, 4]`.
3. **20-Frame Warmup Buffer Measurement (Real Signal Confirmed):**
   Reading `20` consecutive `1024`-sample frames (`64 ms/frame`, `16 kHz` int16) immediately after `pa.open(...)` produced:
   ```text
   WARMUP_20_FRAMES_RMS: [0, 6, 10, 17, 1478, 104, 1989, 1567, 2988, 220, 870, 1018, 11803, 11129, 9024, 3929, 2012, 1115, 104, 34]
   MINMAX: frame[0] = (-1, 1), frame[19] = (-93, 116)
   ```
   - **Root Cause Found:** The Intel SST MME input driver returns zero/near-zero DMA warmup samples during the initial `~200–250 ms` (`frames 0..3`) after opening the stream, then delivers full-amplitude microphone audio (`RMS 104..11803`) from `frame 4` (`~256 ms`) onward.
   - Phase 3B.1 read **only `frame 0`** (`64 ms`) and immediately closed the stream, which deterministically hit the `0`-RMS driver warmup frame on all `10` iterations.
   - **Hardware Conclusion:** The Windows recording device **IS healthy, unmuted, permitted, and actively receiving audio**. For spoken runs, wait `~300 ms` after clicking `🎙️ MIC` (when HUD shows `LISTENING`) before speaking the first word. *(Future optional improvement after validation: discarding initial ~`200 ms` MME warmup frames in `AudioCapture`, out of scope for this read-only audit.)*

---

## 5. Safe Operator Checklist for Remaining Interactive Tests

| Test | Needs Human Operator | Needs Isolated FastAPI (`oliver_test`) | Safe Procedure & Pass Criteria |
|---|:---:|:---:|---|
| **Pre-Flight DB & Config Guard** | Yes | Yes | Verify `oliver_db` unchanged; read `POSTGRES_TEST_PASSWORD` from `backend/.env` in uvicorn shell (`DATABASE_URL -> oliver_test`); ensure `database/oliver.db` preservation precaution is taken. |
| **1. Ten Spoken End-to-End Runs** | Yes | Yes | Start isolated `uvicorn` (`oliver_test`) + `python main.py` with `BACKEND_MODE=backend`. Register/login temporary test user (`/backend login ...`). Click `🎙️ MIC`, pause ~`0.3s`, speak 10 AI questions (`ai.ask` -> `POST /api/chat`). Record Mic Startup, HUD `STT Latency`, Backend `latency_ms`, Audible SAPI5 first audio, Total E2E latency. |
| **2. Audible SAPI5 Playback** | Yes | Preferred | Verify `Microsoft Zira Desktop` speaks all 10 replies clearly over `Speaker (Realtek(R) Audio)` without clipping or UI freeze. |
| **3. Emergency Kill Switch UI** | Yes | Active / Optional | Click `🎙️ MIC`, begin speaking, click `🚨 EMERGENCY STOP` mid-utterance -> confirm capture aborts cleanly, `MIC: CLOSED`, no `/api/chat` emitted, no SAPI5 playback, then reset Kill Switch and confirm voice works again. |
| **4. Microphone Barge-In** | Yes | Yes | While OLIVER is speaking a multi-sentence reply, click `🎙️ MIC` and speak a new question -> confirm ongoing SAPI5 speech stops immediately, no stuck `SPEAKING` state, and new turn succeeds cleanly. |
| **5. Auto Send Voice OFF** | Yes | Optional | Open `⚙️ SETTINGS`, toggle `Auto Send Voice` OFF, `Save`. Speak a sentence -> confirm text enters input box without auto-submitting; manually click `SEND`; restore `Auto Send Voice` ON and `Save`. |
| **6. Clean Application Shutdown** | Yes | Recommended | Close desktop window -> confirm process exits promptly (`UI_CLOSED`), SAPI5 & mic release cleanly, then stop `uvicorn` (`Ctrl+C`) and clean `oliver_test` test rows (`DELETE FROM public.<app_tables>` keeping `alembic_version`). |

---

## 6. Exact Safe Isolated Launch Sequence (For Future Authorized Validation)

*(Read-only reference — DO NOT run automatically during Phase 3B.2.)*

1. **Terminal 1 — Isolated FastAPI Backend (`oliver_test` ONLY):**
   ```powershell
   python -c "import os, subprocess, sys; from dotenv import dotenv_values; pw = dotenv_values('backend/.env')['POSTGRES_TEST_PASSWORD']; env = dict(os.environ); env['DATABASE_URL'] = f'postgresql+psycopg://oliver_test_user:{pw}@127.0.0.1:5432/oliver_test'; sys.exit(subprocess.call([sys.executable, '-m', 'uvicorn', 'backend.app.main:app', '--host', '127.0.0.1', '--port', '8000', '--workers', '1'], env=env))"
   ```
2. **Terminal 2 — Register temporary test user on `oliver_test` (`POST /api/auth/register`) & launch Desktop in Backend Mode:**
   ```powershell
   $env:BACKEND_MODE="backend"; $env:BACKEND_URL="http://127.0.0.1:8000"; python main.py
   ```
3. **Post-Test `oliver_test` Cleanup (leaving `alembic_version` and `oliver_db` untouched):**
   Run `DELETE FROM public.messages; DELETE FROM public.refresh_tokens; DELETE FROM public.devices; DELETE FROM public.conversations; DELETE FROM public.users;` inside `oliver_test` via `oliver_test_user`.

---

## 7. Git & Database Preservation Evidence

Verified at completion of Phase 3B.2:
- **Files Modified in Phase 3B.2:** **None** (`0` code, test, config, or `.env` files edited).
- **PostgreSQL (`oliver_postgres` `16.8`):** `oliver_db`, `oliver_test`, and `oliver_restore_verify` untouched at `001_initial_schema` with `0` rows in `users`, `conversations`, `messages`.
- **SQLite:** `database/oliver.db` (`192,512` B, `07-11-2026 19:38:26`) and `backend/oliver_dev.db` (`94,208` B, `07-11-2026 18:12:44`) untouched.
- **Git:** `main` @ `cbd5d806d3480b8f73c9428e5518cff72130216c`, zero commits/staging/pushes, zero changes to Windows settings.

---

## 8. Final Readiness Verdict

**Verdict: READY WITH CONDITIONS**

Both the Windows audio hardware (`Microphone Array` live RMS proven active after `~200–250 ms` MME DMA warmup; privacy `Allow`) and isolated FastAPI testing (`oliver_test` override via `DATABASE_URL` env var) are ready for interactive operator validation **once the prerequisites in Sections 3 and 5 are observed** (explicit `DATABASE_URL` override to `oliver_test`, SQLite preservation checkpoint for `database/oliver.db`, temporary `BACKEND_MODE=backend` flag, restoring `auto_send_voice: true`, and operator speaking after `~0.3s` stream warmup).
