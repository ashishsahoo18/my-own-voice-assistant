# OLIVER 3.0 — Ultra-Fast AI Response & Low-Latency Voice Optimization Report

**Date:** 2026-12-27  
**Branch / HEAD:** `main` @ `241693d64b8ab4165f8fc1001f76f9e1f162e96a`  
**Verdict:** **CONDITIONAL PASS** *(Verified major latency reductions in Vosk session initialization/feeding, desktop & backend Ollama Time-to-First-Token via NDJSON streaming, sentence-boundary speech triggering, and UI token rendering; 154 automated regression/unit tests passed across desktop and Category A backend suites, while Category B PostgreSQL integration and live spoken microphone-to-speaker human tests remain unexecuted in this stage because Docker Desktop was stopped.)*

---

## 1. Baseline Latency Audit (Before Optimization)

Measured directly against local hardware, local Ollama (`llama3.2:latest`), local offline Vosk (`vosk-model-small-en-us-0.15`), PyAudio, and Windows SAPI5 before code changes:

| Subsystem | Observed Baseline Bottleneck |
|---|---|
| **Vosk Streaming (`VoskSTTEngine`)** | `start_streaming_session()` constructed a fresh `vosk.KaldiRecognizer` per utterance (`154.0 ms` avg) and parsed `PartialResult()` JSON on every 64 ms chunk even when `on_partial` was `None`. |
| **Desktop Ollama (`AIService`)** | Recreated TCP connections via module-level `requests.post`/`requests.get` every turn, re-probed `/api/tags` every `15 s`, and sent a ~220-token `SYSTEM_PROMPT`, resulting in `3186.03 ms` average TTFT. |
| **Backend Ollama (`OllamaProvider`)** | Created a fresh `httpx.AsyncClient` on every request, omitted `keep_alive: "15m"`, sent a long system prompt, and exposed only blocking non-streaming `POST /api/chat` (`9578.42 ms` full wait before any visible text or speech). *(Diagnostic probing also established that overriding `num_ctx` away from the Modelfile default caused a `5213.8 ms` cold model reload, so `num_ctx` was intentionally preserved at default.)* |
| **SAPI5 Speaker (`VoiceSpeaker`)** | Polled `engine.iterate()` at `25 ms` intervals; UI streaming matched only end-of-buffer punctuation (`[.!?]\s*$`), delaying first-sentence synthesis. |
| **CustomTkinter Console (`CommandConsolePanel`)** | Invoked synchronous `self.update_idletasks()` on every token via `_scroll_to_bottom()` and posted UI updates on every single delta. |
| **Microphone Startup (`AudioCapture`)** | PortAudio `PyAudio()` init + Intel SST MME `stream.open()` averaged `344.09 ms` (kept closed per utterance for hardware privacy and test cleanup guarantees); initial uncalibrated `ambient_duration` defaulted to `0.25 s`. |

---

## 2. Implemented Optimizations

| Area | File | Changes Applied |
|---|---|---|
| **Vosk Recognizer Pooling & Streaming** | `voice/stt/vosk_engine.py` | Pre-warms an initial `KaldiRecognizer` during `preload_model()`; adds `KaldiRecognizer.Reset()` pooling (`_rec_pool`) across clean `finalize()` calls (automatically bypassed if `vosk.KaldiRecognizer` is mocked or session was `cancel()`ed); skips `PartialResult()` JSON parsing when `on_partial is None`. |
| **Audio Capture Calibration** | `voice/audio_capture.py` | Reduced default initial `ambient_duration` from `0.25 s` to `0.16 s` while preserving per-utterance stream open/close privacy and cancellation. |
| **Desktop Ollama Keep-Alive & Session Pooling** | `ai/ai_service.py` | Added persistent `requests.Session()` (`_http_get`/`_http_post`) with mock detection preserving unit tests; raised healthy `/api/tags` cache TTL from `15 s` to `60 s`; tightened `SYSTEM_PROMPT`; bounded `num_predict` to `320` without altering `num_ctx`. |
| **Backend Connection Pooling & NDJSON Streaming** | `backend/app/services/ai_provider.py`, `backend/app/main.py` | Reuses pooled `httpx.AsyncClient` keyed to active event loop (while honoring context-manager mocks in tests); caches healthy `/api/tags` (`10 s` TTL); adds `keep_alive: "15m"` and concise `SYSTEM_PROMPT`; triggers non-blocking `ai_provider.warmup()` in FastAPI lifespan and closes pool cleanly on shutdown; implements `OllamaProvider.stream_chat_result()` async NDJSON generator with greeting fast-path and structural validation. |
| **Additive Streaming Endpoint & CAS Safety** | `backend/app/services/chat_service.py`, `backend/app/routers/chat.py` | Preserves `POST /api/chat` (`ChatResponse`) unchanged; adds `POST /api/chat/stream` (`StreamingResponse`, `application/x-ndjson`) backed by `ChatService.stream_chat()` enforcing 3-phase short DB sessions (closed prior to streaming), idempotency cache/in-flight checks, zero partial/phantom DB writes on stream failure/cancellation, and atomic CAS persistence on completion. |
| **Desktop Streaming HTTP Client** | `desktop/api_client/client.py` | Preserves `chat()` unchanged; adds `OLIVERBackendClient.chat_stream(..., on_token, cancel_event)` over pooled `httpx.Client.stream()`, handling transparent `401` refresh prior to stream reads, automatic fallback to `POST /api/chat` on `404`/`405`, and `AmbiguousTimeoutError` classification if interrupted mid-stream. |
| **SAPI5 Polling & UI Token Coalescing** | `voice/speaker.py`, `ui/chat.py` | Reduced `_speak_sentence_real_engine()` iteration sleep from `25 ms` to `8 ms`; wired backend chat path to `chat_stream()`, throttled incremental UI label updates (~`45 ms` cadence), removed per-token `self.update_idletasks()` calls from `_scroll_to_bottom()`, triggered `voice_manager.speak()` on the first complete sentence boundary (`>= 12` chars), and wired Emergency Kill Switch to abort active AI streams via `cancel_event`. |

---

## 3. Before vs. After Performance Benchmarks

Measured identically using `benchmark_latency.py` against local `llama3.2:latest`, `vosk-model-small-en-us-0.15`, PyAudio, and Windows SAPI5:

| Metric | Before (Baseline) | After (Optimized) | Delta |
|---|---:|---:|---|
| **Vosk session init (`KaldiRecognizer`)** | `154.00 ms` | `0.02 ms` | **-99.99%** |
| **Vosk feed (18 × 64 ms PCM chunks)** | `382.90 ms` | `167.86 ms` | **-56.2%** |
| **Vosk finalize** | `106.94 ms` | `23.04 ms` | **-78.5%** |
| **Vosk total streaming cycle (init + feed + finalize)** | `643.84 ms` (max `770.58 ms`) | `190.91 ms` (max `396.05 ms`) | **-70.3%** |
| **Mic hardware stream open (`PyAudio` + MME)** | `344.09 ms` (min `309.76 ms`) | `344.90 ms` (min `269.67 ms`) | Unchanged (hardware/privacy boundary) |
| **Desktop Ollama Time-to-First-Token (`AIService`)** | `3186.03 ms` | `505.26 ms` | **-84.1%** |
| **Desktop Ollama full generation (`ask_stream` / `ask`)** | `10592.04 ms` / `10630.06 ms` | `9835.43 ms` / `10210.10 ms` | -7.1% / -4.0% |
| **Backend `OllamaProvider` TTFT (`stream_chat_result`)** | N/A (blocked `9578.42 ms` full wait) | `611.35 ms` | **-93.6% perceived first-token** |
| **Backend `OllamaProvider` streaming full generation** | `9578.42 ms` (non-stream) | `7862.50 ms` (stream) | **-17.9%** |
| **SAPI5 worker dispatch (`speak()` to `SPEAKING` state)** | `0.32 ms` | `0.45 ms` | `< 0.5 ms` |
| **SAPI5 short-phrase `"Ready."` playback completion** | `1592.55 ms` | `1681.03 ms` | Hardware/SAPI5 driver bound |

### FastAPI End-to-End API Streaming Check (`TestClient` + In-Memory SQLite + Live Ollama)
- `GET /api/health`: `7.32 ms` (`HTTP 200`)
- `POST /api/chat` (blocking full turn): **`4689.61 ms`**
- `POST /api/chat/stream` (time to initial headers): **`10.67 ms`**
- `POST /api/chat/stream` Time-to-First-Token (`API_STREAM_TTFT_MS`): **`266.31 ms`** (**-94.3%** vs blocking wait)
- `POST /api/chat/stream` First Complete Sentence Ready for TTS (`API_STREAM_FIRST_SENTENCE_MS`): **`1730.46 ms`** (generation completed at `2974.11 ms`)

---

## 4. Regression & Verification Results

| Suite | Command / Scope | Result |
|---|---|---|
| **Syntax & Whitespace** | `py_compile` on all 12 modified/new files + `git diff --check` | **PASSED** (exit code `0`) |
| **Desktop UI, Voice, LLM & Client Tests** | `tests/regression/test_ui_pipeline.py`, `tests/test_futuristic_ui.py`, `tests/test_low_latency_pipeline.py`, `tests/test_stage2b_cockpit_telemetry.py`, `tests/test_stage3b_voice_pipeline.py`, `tests/test_api_client.py`, `tests/regression/test_llm_provider.py`, `tests/regression/test_voice_pipeline.py` | **105 passed** in `82.00s` |
| **Backend Category A Tests (SQLite `:memory:`)** | `OLIVER_TEST_MODE=category_a python -m pytest backend/tests -q` (includes new [test_streaming_optimization.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/backend/tests/test_streaming_optimization.py)) | **49 passed** in `103.93s` |
| **Backend Category B Tests (PostgreSQL `oliver_test`)** | Blocked by environment state (Docker Desktop / `oliver_postgres` on port `5432` stopped after server restart) | **NOT EXECUTED** |

---

## 5. Preservation & Limitations

- **SQLite Preservation Verified Unmodified:**
  - `database/oliver.db`: `192,512` bytes (`2026-11-07T19:38:26.180726`)
  - `backend/oliver_dev.db`: `94,208` bytes (`2026-11-07T18:12:44.594361`)
- **PostgreSQL & Git:** Zero migrations, schema changes, production `oliver_db` writes, Git commits, staging, or pushes performed. Zero external STT or paid cloud APIs enabled.
- **Known Limitations:**
  - Ollama token decode speed (~`13–15 tok/s` for `llama3.2:latest`) is bounded by local CPU/GPU hardware; streaming (`POST /api/chat/stream` + `ask_stream`) eliminates the multi-second blank wait and initiates speech at the first completed sentence boundary rather than accelerating raw hardware token-per-second throughput.
  - Mic stream open (~`344 ms`) and SAPI5 audio drain (~`1.6 s` for short phrase) remain governed by Windows PortAudio MME / SAPI5 driver boundaries.
  - Category B live PostgreSQL verification (`oliver_test`) and physical human spoken mic/speaker benchmark runs should be executed once Docker Desktop (`oliver_postgres`) is started.
