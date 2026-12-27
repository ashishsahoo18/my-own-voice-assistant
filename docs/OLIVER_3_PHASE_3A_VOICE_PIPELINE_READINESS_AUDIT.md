# OLIVER 3.0 — Phase 3A: Voice Pipeline Readiness Audit

**Stage:** Phase 3A — Voice Pipeline Readiness Audit (Strictly Read-Only)  
**Report Date:** 2026-12-23  
**Git Branch / HEAD:** `main` @ `cbd5d806d3480b8f73c9428e5518cff72130216c`  
**Final Verdict:** **READY WITH CONDITIONS**

---

## 1. Executive Summary

Phase 3A conducted a strictly read-only technical readiness audit of OLIVER 3.0's Windows desktop voice subsystem, dependencies, local speech/TTS models, UI/backend integration, concurrency/interruption safety, language support, privacy/logging posture, and test coverage prior to Phase 3 implementation.

The repository already contains a well-structured modular desktop voice layer (`voice/` — `11` modules), UI cockpit integration ([ui/app.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/app.py), [ui/chat.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/chat.py), [ui/setting.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/setting.py), [ui/telemetry_utils.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/telemetry_utils.py)), installed Python `3.13.5` audio bindings (`vosk 0.3.45`, `pyaudio 0.2.14`, `sounddevice 0.5.3`, `SpeechRecognition 3.14.4`, `pyttsx3 2.98`, `comtypes 1.4.11`, `pywin32 310`, `audioop-lts`, `numpy 2.3.3`), `37` enumerated Windows audio device entries, a cached local English Vosk model (`vosk-model-small-en-us-0.15`, `70,898,967` bytes across `19` files), and `2` Windows SAPI5 English voices (`Microsoft David Desktop`, `Microsoft Zira Desktop`).

However, the audit identified **critical implementation gaps, concurrency hazards, privacy risks, and missing models/packages**:
- `piper-tts`, `piper.exe`, `openai-whisper`, `faster-whisper`, `webrtcvad`, `silero-vad`, `scipy`, `espeak`/`espeak-ng`, and `ffmpeg` are **NOT installed**.
- **Zero local STT or TTS models exist for Hindi or Odia**; worse, `VoskSTTEngine._locate_model_directory()` returns the English model regardless of `language`, or invokes `vosk.Model(lang=...)` (attempting an external download).
- `VoiceActivityDetector` (`voice/vad.py`) is instantiated in `VoiceListener` (`voice/listener.py:39`) and **never called**. `WakeWordDetector` is wired in `VoiceManager`, but `start_wake_word_listener()` is **never called** in `ui/app.py`, `ui/chat.py`, or `main.py`. `auto_send_voice` in `config/voice_settings.json` / `ui/setting.py` is **never honored** by `ui/chat.py:_handle_voice_input()`.
- `AudioCapture.capture_audio()` uses blocking `sr.Recognizer.listen()` under `self._lock` (`RLock`), preventing mid-utterance cancellation and disabling Vosk `PartialResult()` streaming.
- `VoiceSpeaker` uses `pyttsx3` (`SAPI5`) without explicit `pythoncom.CoInitialize()` on its worker thread, invokes `engine.stop()` cross-thread on `barge_in()`, and has no worker shutdown sentinel invocation (`VoiceManager` never shuts down `VoiceSpeaker`). Note also that in restricted environments `pyttsx3.init()` raised `_ctypes.COMError: (-2147200967)` inside sandboxed COM/registry lookup whereas direct `win32com.client.Dispatch('SAPI.SpVoice')` succeeded outside sandbox.
- `VoiceManager`, `VoskSTTEngine`, and `GoogleSTTEngine` log **full verbatim transcripts** to `logs/voice.log` (`123,813` bytes) without redaction, and `config/voice_settings.json` defaults `"fallback_external_allowed": true` (sending unmatched audio to Google Speech API).

**Readiness Verdict:** **READY WITH CONDITIONS** for local English push-to-talk/wake-word/SAPI5 pipeline hardening once those codebase defects are addressed; Piper TTS, Whisper STT, and offline Hindi/Odia voice packs are **BLOCKED** pending explicit authorization to install packages and provision offline models.

---

## 2. Existing Voice Architecture

Current desktop voice orchestration follows a synchronous capture + event-bridge model on Windows:
1. **Trigger:** User clicks `🎙️ MIC` ([ui/chat.py:441-453](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/chat.py#L441-L453)) or clicks the center Orb ([ui/app.py:737](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/app.py#L737)), invoking `CommandConsolePanel.start_voice_input()`.
2. **Thread Spawning & Barge-In:** `start_voice_input()` checks Kill Switch state, calls `self.voice_manager.barge_in()`, guards with `_voice_listening_in_flight`, and spawns daemon thread `OliverVoiceInputThread` running `_handle_voice_input()`.
3. **Orchestration (`VoiceManager`):** Enforces single-listener mutex (`_is_listening`), pauses `wake_detector` if running, transitions `VoiceStateMachine` to `LISTENING`, and delegates to `VoiceListener.listen_once_result()`.
4. **Capture & STT:** `AudioCapture.capture_audio()` opens `sr.Microphone` (calibrates once for `0.3s`), blocks in `sr.Recognizer.listen(timeout=10, phrase_time_limit=15)`, returns in-memory `sr.AudioData`, then calls `LocalFirstSTTEngine.transcribe()` (`VoskSTTEngine` primary -> `GoogleSTTEngine` fallback if `fallback_external_allowed=True`).
5. **Dispatch & Execution:** `_handle_voice_input()` updates `telemetry_box` via `UIEventQueue`, then unconditionally posts `self._process_command(text)` onto `OliverAssistantCommandThread`.
   - `ai.ask` routes check `backend_mode == "backend"`; when authenticated, calls `OLIVERBackendClient.chat()` -> FastAPI `POST /api/chat` -> `ai_provider` / PostgreSQL. Otherwise uses local `assistant.ai_service.ask_stream()` or `assistant.handle_result()`.
6. **TTS Playback:** Replies invoke `self.voice_manager.speak()`, queueing cleaned sentence-split text into `VoiceSpeaker`'s single daemon thread (`OliverVoiceSpeakerWorker`) running `pyttsx3`/`SAPI5`.

---

## 3. Source-File Inventory

| Component | Path | Status | Verified Role & Notes |
|---|---|---|---|
| Package exports | [voice/__init__.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/__init__.py) | Implemented | Exports voice classes and `VoiceManager` |
| Central coordinator | [voice/voice_manager.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/voice_manager.py) | Implemented (Gaps) | Coordinates listener, speaker, wake detector, settings JSON, unredacted `voice.log` |
| Microphone lifecycle | [voice/audio_capture.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/audio_capture.py) | Implemented (Blocking) | Holds audio in RAM; blocking `sr.Recognizer.listen()` under `RLock` |
| Listener orchestrator | [voice/listener.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/listener.py) | Implemented (VAD unused) | Applies `0.25` confidence floor; instantiates `VoiceActivityDetector` without calling it |
| Energy VAD | [voice/vad.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/vad.py) | Implemented (Unwired) | `audioop.rms()` adaptive threshold; works via `audioop-lts` on Py 3.13, unused at runtime |
| Wake-word detector | [voice/wakeword.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/wakeword.py) | Implemented (Unstarted) | Dual phrases `"hey oliver"`, `"hello oliver"`, `2.0s` cooldown, ref-counted `pause()`; never started in UI |
| TTS engine | [voice/speaker.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/speaker.py) | Implemented (SAPI5 only) | Single `pyttsx3` worker thread; no Piper, no COM init, no `close()` |
| Pipeline state machine | [voice/states.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/states.py) | Implemented | Thread-safe `READY`/`LISTENING`/`PROCESSING`/`EXECUTING`/`SPEAKING`/`ERROR` transitions |
| Language mapping | [voice/language.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/language.py) | Partial (Mapping only) | Maps `en`/`hi`/`or`; zero model discovery verification |
| Security bridge | [voice/confirmation_bridge.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/confirmation_bridge.py) | Implemented | Token-bound voice confirmation via `ConfirmationManager` |
| STT base schema | [voice/stt/base.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/stt/base.py) | Implemented | `TranscriptionResult` + `SpeechToTextEngine` ABC |
| Hybrid STT router | [voice/stt/local_first.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/stt/local_first.py) | Implemented | Offline Vosk first, external Google fallback when `fallback_external_allowed=True` |
| Vosk local STT | [voice/stt/vosk_engine.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/stt/vosk_engine.py) | Implemented (Gaps) | Parses genuine word confidences; ignores `self.language` in model lookup, no partial streaming |
| Google fallback STT | [voice/stt/google_engine.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/stt/google_engine.py) | Implemented | External `recognize_google()` with audit log & warning disclosure |
| Voice config JSON | [config/voice_settings.json](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/config/voice_settings.json) | Implemented | Persists Zira voice ID, rate `185`, `auto_send_voice: true`, `fallback_external_allowed: true` |
| UI integration | [ui/app.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/app.py), [ui/chat.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/chat.py), [ui/setting.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/setting.py), [ui/telemetry_utils.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/telemetry_utils.py) | Implemented (Gaps) | PTT + HUD telemetry + Settings modal; wake word never started, `auto_send_voice` ignored |

---

## 4. Speech-to-Text (STT) Readiness

- **Vosk (`0.3.45`):** Installed and importable. Local model `vosk-model-small-en-us-0.15` exists in `C:\Users\ASHISH\.cache\vosk\` (`19` files, `70,898,967` bytes across `am/`, `conf/`, `graph/`, `ivector/`, `README`). Project-local `models/vosk/` and `%LOCALAPPDATA%\vosk\` do **NOT** exist (`NOT_FOUND`).
- **Whisper:** **NOT integrated & NOT installed** (`openai-whisper`: `NOT_INSTALLED`, `faster-whisper`: `NOT_INSTALLED`, `ffmpeg`: `None`, zero Whisper modules in `voice/stt/`).
- **Microphone Capture:** Implemented via `pyaudio 0.2.14` + `SpeechRecognition 3.14.4` (`sounddevice 0.5.3` is installed but unused). PyAudio enumerated `37` host device entries (including `Microphone Array (Intel® Smart Sound Technology for Digital Microphones)` and Bluetooth hands-free inputs).
- **Non-Blocking UI Behavior:** Capture and STT run inside daemon thread `OliverVoiceInputThread` (`ui/chat.py`), keeping Tkinter responsive during listening. However, `AudioCapture.capture_audio()` blocks until `timeout` (`10s`) or `phrase_time_limit` (`15s`) and holds `AudioCapture._lock` (`RLock`), preventing prompt mid-utterance cancellation.
- **Silence / Noise Handling:** Relies on `sr.Recognizer` (`dynamic_energy_threshold=True`, `pause_threshold=1.0`, `non_speaking_duration=0.5`, single `0.3s` calibration on first capture). Empty results cleanly map to `text="", confidence=0.0, confidence_available=True` (`N/A` in HUD).
- **Partial & Final Results:** `VoskSTTEngine.transcribe()` feeds one complete `raw_pcm` buffer to `AcceptWaveform()` and calls `FinalResult()`. **Live streaming `PartialResult()` is not implemented.**
- **Model Selection Defect (`voice/stt/vosk_engine.py:42-93`):** `_locate_model_directory()` accepts any folder containing `"vosk-model"` in `~/.cache/vosk` without matching `self.language`; if absent, `_ensure_model_loaded()` calls `vosk.Model(lang=self.language)` which triggers an online download. Model loading is also lazy on the first utterance, adding cold-start latency.

---

## 5. Text-to-Speech (TTS) Readiness

- **Piper:** **NOT installed & NOT available** (`piper-tts`: `NOT_INSTALLED`, `piper` / `piper.exe`: `None`, `espeak` / `espeak-ng`: `None`, zero `.onnx` voice models in workspace).
- **Windows SAPI5 (`pyttsx3 2.98`, `comtypes 1.4.11`, `pywin32 310`):** Present on host with `2` installed English voices verified via `win32com.client.Dispatch("SAPI.SpVoice")`:
  - `Microsoft David Desktop - English (United States)`
  - `Microsoft Zira Desktop - English (United States)`
  - *(Note: inside restricted sandbox registry access `pyttsx3.init()` raised `_ctypes.COMError: (-2147200967)`, whereas `win32com.client` outside sandbox enumerated both voices cleanly.)*
- **Asynchronous Playback:** `VoiceSpeaker` spawns daemon worker thread `OliverVoiceSpeakerWorker` reading `(clean_text, done_event)` tuples from `queue.Queue`. `VoiceManager.speak(..., wait=False)` returns immediately without blocking the CustomTkinter main loop.
- **Interruption & COM Thread-Safety Gaps (`voice/speaker.py`):**
  1. `_speech_loop()` calls `pyttsx3.init()` without `pythoncom.CoInitialize()`.
  2. `stop()` / `barge_in()` sets `_stopped`, drains pending queue items, and calls `self.engine.stop()` **from the caller thread** on a COM object created by `OliverVoiceSpeakerWorker`, which can stall or fail depending on SAPI5 COM marshaling.
  3. Sentence splitting (`re.split(r"(?<=[.!?])\s+", text)`) calls blocking `engine.runAndWait()` per sentence; code blocks or unpunctuated long answers delay sentence-boundary checks.
  4. **Resource Cleanup Gap:** `VoiceSpeaker` expects a `None` sentinel on `self._queue` to exit `_speech_loop()`, but neither `VoiceSpeaker` nor `VoiceManager` exposes or calls `shutdown()`/`close()` in `ui/app.py:destroy()` (`barge_in()` only clears queued speech, leaving the daemon thread and COM engine open until process exit).
- **Settings Persistence & Failure Safety:** `config/voice_settings.json` persists `voice_id`, `speech_rate` (`185`), `volume` (`1.0`), etc. `VoiceSpeaker` catches initialization/playback exceptions safely and logs warnings without crashing UI responsiveness.

---

## 6. VAD and Interruption Readiness

| Capability | Current Implementation Status | Key Technical & Concurrency Risk |
|---|---|---|
| Energy VAD (`voice/vad.py`) | Implemented, **UNWIRED** at runtime | `VoiceListener` creates `self.vad` (`voice/listener.py:39`) and never calls it; real VAD uses `sr.Recognizer` energy threshold. `webrtcvad`/`silero-vad` not installed. |
| Silence & End-of-Speech | Implemented via `sr.Recognizer` | Single `0.3s` ambient calibration (`_has_calibrated`) does not recalibrate if background noise rises later in session. |
| Duplicate Speech Prevention | Partial | `VoiceManager._is_listening` and `ui/chat.py:_voice_listening_in_flight` block overlapping mic capture; rapid `speak(wait=False)` calls still queue behind earlier assistant utterances unless preempted. |
| Ongoing Recognition Cancel | **MISSING** | `AudioCapture.capture_audio()` blocks inside `recognizer.listen()` + `self._lock`; Emergency Kill Switch cannot abort an in-progress `listen_once()` immediately. |
| Speech Playback Interruption | Partial (`barge_in()`) | Stops between sentences via `_stopped` + cross-thread `engine.stop()`; lacks thread-safe COM command dispatch or true frame-level audio playback abort. |
| Wake-Word Mutual Exclusion | Implemented, **UNSTARTED** | `WakeWordDetector.pause()`/`resume()` use ref-counting + `2.0s` timeout and tests pass, but `start_wake_word_listener()` is never called in `ui/` or `main.py`. |
| Hardware Resource Release | Partial | `AudioCapture.capture_audio()` closes `mic` in `with mic as source:`; `AudioCapture` holds single `sr.Microphone` ref, and `VoiceSpeaker` never calls `engine.stop()`/`CoUninitialize()` on shutdown. |

---

## 7. English, Hindi, and Odia Support Matrix

| Dimension | English (`en` / `en-US`) | Hindi (`hi` / `hi-IN`) | Odia (`or` / `or-IN`) |
|---|---|---|---|
| **Code Config Mapping** | Implemented (`VoiceLanguage.PRODUCTION`) | Implemented (`VoiceLanguage.MEASURED_EXTERNAL`) | Implemented (`VoiceLanguage.EXPERIMENTAL`) |
| **Local STT Model Present** | **Locally Available** (`vosk-model-small-en-us-0.15`, `67.6 MB`) | **NOT AVAILABLE** (0 local models) | **NOT AVAILABLE** (0 local models) |
| **Offline STT Runtime** | Implemented (misroutes other langs if not guarded) | **NOT AVAILABLE Offline** (would mis-route to EN Vosk model or fail) | **NOT AVAILABLE** |
| **Cloud Fallback STT** | Available (`GoogleSTTEngine` if allowed + online) | Implemented in code via `GoogleSTTEngine` (Requires internet; not tested) | **NOT YET TESTED** / unverified |
| **Local TTS Engine/Voice** | **Locally Available** (SAPI5 `David` & `Zira`; Piper absent) | **NOT AVAILABLE** (0 Hindi SAPI5/Piper voices) | **NOT AVAILABLE** (0 Odia SAPI5/Piper voices) |
| **Hardware Live Verification** | **NOT YET TESTED** (unit tests use mocks) | **NOT YET TESTED** | **NOT YET TESTED** |

*Summary Verdict:* Only **English** has local offline STT + local TTS models/voices on disk today. Hindi offline STT/TTS and Odia STT/TTS are **not available locally**.

---

## 8. Desktop & Backend Integration Findings

- **Chat Pipeline Reuse ([ui/chat.py:570-675](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/chat.py#L570-L675)):** Voice transcripts from `_handle_voice_input()` feed into the **exact same** `_process_command(text)` -> `_run_assistant_command(text)` pipeline as typed text. When `oliver_router` matches `ai.ask` and `backend_mode == "backend"` with authenticated `OLIVERBackendClient`, requests flow cleanly through `POST /api/chat` (`OLIVERBackendClient.chat()` with idempotency `request_id` and `401` refresh), preserving multi-turn conversation history and PostgreSQL persistence without duplicating AI logic.
- **Integration Gaps Found:**
  1. **`auto_send_voice` Setting Ignored:** `ui/setting.py` exposes the `Auto Send Voice` switch and `config/voice_settings.json` stores `"auto_send_voice": true`, yet `ui/chat.py:_handle_voice_input()` always submits `_process_command(text)` instead of populating `self.entry` for user review when `auto_send_voice=False`.
  2. **Wake-Word Callback Unused:** `VoiceManager.start_wake_word_listener()` is never wired in `OliverApp` (`ui/app.py`) to trigger `console_panel.start_voice_input()` on `"hey oliver"` / `"hello oliver"`.
  3. **Backend Response Latency vs Streaming:** Local mode (`ai_service.ask_stream`) speaks incrementally per sentence as tokens stream, whereas backend mode (`POST /api/chat`) waits for the full HTTP response before calling `voice_manager.speak(reply_text)`. Future **WebSocket** (or SSE) streaming in a post-Phase-3 stage will need: JWT handshake authentication, per-frame/sentence cancellation signals matching `asyncio.CancelledError`, `conversation_id` CAS handling, and reconnect/idempotency `request_id` alignment. (No WebSockets are added in Phase 3A.)

---

## 9. Performance and Reliability Readiness

**Current Measured Baselines Available:** Zero hardware microphone/speaker measurements exist in repository telemetry (`logs/voice.log` timestamps were not parsed for statistical benchmarks, and existing Stage 2 tests use deterministic mocks). Latency instrumentation currently tracks **only** `TranscriptionResult.latency_s` (`VoskSTTEngine.transcribe()` / `GoogleSTTEngine.transcribe()`), while capture latency, AI round-trip TTS handoff, TTS synthesis latency, barge-in stop latency, and end-to-end voice latency are **UNMEASURED**.

**Reproducible 10-Run Phase 3 Implementation Benchmark Plan (Required Before Phase 3 Sign-Off):**
1. Instrument monotonic timestamps (`time.perf_counter()`) at stage boundaries: `t_mic_open`, `t_speech_end`, `t_stt_done`, `t_ai_first_sentence`, `t_ai_done`, `t_tts_first_audio`, `t_tts_done`, and `t_barge_in_abort`.
2. Execute **10 controlled sequential runs** on Windows host (`5` local-mode AI queries + `5` backend PostgreSQL queries, plus dedicated barge-in & silent-timeout runs) measuring:
   - Microphone capture & VAD end-of-speech latency (`t_speech_end - t_mic_open` excluding spoken phrase duration).
   - STT latency (`t_stt_done - t_speech_end`), distinguishing cold model load (`Run 1`) from warm cached runs (`Runs 2–10`).
   - AI response latency (`t_ai_done - t_stt_done`).
   - TTS synthesis/startup latency (`t_tts_first_audio - t_ai_first_sentence`).
   - Total end-to-end voice-response latency (`t_tts_first_audio - t_speech_end`).
   - Barge-in / cancellation stop latency (target `< 250 ms`) and UI frame-loop responsiveness (`UIEventQueue` tick jitter `< 50 ms`).
3. Record min / median / p95 / max latency tables without altering production DB state.

---

## 10. Security and Privacy

- **Microphone Control & Telemetry:** Mic only opens on explicit click (`🎙️ MIC` / Orb canvas), never runs continuously today (wake listener is not started), and `ui/app.py` truthfully reports `MIC: ACTIVE` vs `MIC: CLOSED`.
- **Audio Retention:** `AudioCapture` keeps captured PCM solely inside in-memory `sr.AudioData` (`capture_audio`) — zero `.wav` files are written to disk.
- **Privacy Risk 1 — Unredacted Voice Logs (`logs/voice.log`):** `VoiceManager._create_logger()` creates logger `"oliver.voice"` writing directly to `logs/voice.log` (`123,813` bytes, `propagate=False`) **without** `RedactingFormatter` (`core/logging.py`) or `SensitiveDataFilter` (`backend/app/core/logging.py`). Furthermore, `VoiceManager.listen_once_result()`, `VoskSTTEngine.transcribe()`, `GoogleSTTEngine.transcribe()`, and `VoiceConfirmationBridge` log full raw user transcripts and token strings (`INFO`), risking PII/secret leakage onto disk.
- **Privacy Risk 2 — Default External STT Fallback:** `config/voice_settings.json` sets `"fallback_external_allowed": true`. Whenever local Vosk produces empty output (or fails), user microphone audio is transmitted to Google's external Speech Recognition service (with an audit warning, but active by default).
- **Action Execution Safety:** Sensitive commands and external URLs enforce single-use token confirmation via `VoiceConfirmationBridge` / `ConfirmationModal`; however, ignoring `auto_send_voice=False` reduces user review safety against misrecognitions.

---

## 11. Existing Test Coverage

Existing desktop voice-related test files (located in `tests/`, using mocks rather than hardware mic/speakers or real Vosk models):
- [tests/test_stage2a_vosk_confidence.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/tests/test_stage2a_vosk_confidence.py) — Vosk confidence JSON parsing, NaN/Inf/bool sanitization, structured `TranscriptionResult` preservation.
- [tests/test_stage2b_cockpit_telemetry.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/tests/test_stage2b_cockpit_telemetry.py) — HUD telemetry formatting (`N/A` on silence, colors, `UIEventQueue` thread-safety).
- [tests/test_stage2d_dual_wake_phrases.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/tests/test_stage2d_dual_wake_phrases.py) — Dual wake phrase normalization, token subsequence matching, cooldown, confidence filtering.
- [tests/test_stage2e_integration_reliability.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/tests/test_stage2e_integration_reliability.py) — Reference-counted wake pause/resume, PTT lock, barge-in state transitions, browser confirmation pipeline, UI shutdown.

### Recommended Phase 3 Test Matrix

| Scenario | Automated Mocked Unit/Integration | Manual Hardware / Live Mic+Speaker Check |
|---|---|---|
| Valid English speech capture -> STT -> Chat -> TTS | Yes (`Mock` PCM / `Vosk` dict / `pyttsx3` mock) | Yes (10-run live mic/speaker benchmark) |
| Empty / silent input & `WaitTimeoutError` | Yes | Yes |
| Noisy ambient input & dynamic recalibration | Yes (synthetic PCM SNR) | Yes |
| Unsupported language / missing offline model fallback | Yes | Optional manual check |
| STT failure / corrupted Vosk JSON | Yes | No |
| TTS COM/init failure leaves UI responsive | Yes | Yes |
| AI / backend unavailable fallback handling | Yes (`tests/test_api_client.py` + `ui/chat.py`) | Yes |
| Duplicate mic clicks / rapid concurrent wake triggers | Yes | Yes |
| Mid-utterance cancel / Emergency Kill Switch abort | Yes (streaming chunk abort) | Yes |
| Speech playback barge-in interruption (`< 250 ms`) | Yes | Yes |
| `UIEventQueue` frame responsiveness under load | Yes | Yes |
| Full shutdown cleanup (`AudioCapture` + `VoiceSpeaker` + `WakeWordDetector`) | Yes | Yes |
| 100% offline local operation (`fallback_external_allowed=False`) | Yes | Yes (Wi-Fi disabled test) |

---

## 12. Missing Functionality (Prioritized Gaps)

1. **Chunked / Streaming Microphone Capture + Real VAD Integration:** Replace blocking `sr.Recognizer.listen()` with chunked frame reads (`AudioCapture`) driving `VoiceActivityDetector` + Vosk `KaldiRecognizer` so partial transcripts stream, mid-utterance cancellation aborts cleanly within `< 100 ms`, and ambient noise floor adapts safely.
2. **Language-Aware Vosk Lookup (No Unintended Downloads):** Fix `VoskSTTEngine._locate_model_directory()` to match the configured language tag (`en-us`, `hi`, etc.), preload model cleanly off the UI thread, and fail closed offline instead of calling `vosk.Model(lang=...)` to download unrequested models when missing.
3. **Thread-Safe SAPI5 COM Lifecycle & Preemptive Playback:** Ensure `pythoncom.CoInitialize()` / `CoUninitialize()` on `OliverVoiceSpeakerWorker`, marshal `stop()` commands through the speaker thread or chunked audio playback, expose explicit `VoiceManager.shutdown()` called by `ui/app.py:destroy()`, and optionally support Piper once `.onnx` + `piper-tts` are authorized.
4. **Privacy Redaction & Local-First Default:** Attach `RedactingFormatter` to `logs/voice.log` and stop logging raw private voice transcripts at `INFO` level; clarify local-only privacy toggle (`fallback_external_allowed`) in UI settings.
5. **Honor `auto_send_voice` & Wire Wake Word Setting cleanly:** Respect `auto_send_voice` in `ui/chat.py` and optionally wire `start_wake_word_listener()` strictly gated behind explicit user enablement + Privacy badge.
6. **Piper / Whisper / Hindi / Odia Provisioning:** Not present in current environment; requires explicit package/model installation decision.

---

## 13. Dependencies and Blockers

### Conditions Allowing Phase 3 Hardening (English Local Pipeline)
1. Must fix `VoskSTTEngine._locate_model_directory()` language-tag bug and prevent silent network downloads (`vosk.Model(lang=...)`).
2. Must resolve `VoiceSpeaker` SAPI5 COM thread safety, `shutdown()` cleanup, and non-blocking/cancellable `AudioCapture` streaming before enabling live continuous wake-word mode.
3. Must sanitize `logs/voice.log` so verbatim user speech transcripts and security tokens are redacted or suppressed.

### Hard Blockers (Cannot Work Without External Packages or Models)
1. **Piper TTS:** **BLOCKED** — `piper-tts` Python package, `piper.exe`, `espeak-ng`, and `.onnx` voice models are absent (`NOT_INSTALLED`).
2. **Whisper STT:** **BLOCKED** — `openai-whisper`, `faster-whisper`, and `ffmpeg` are absent (`NOT_INSTALLED`), and no adapter exists in `voice/stt/`.
3. **Hindi Offline STT / Local TTS:** **BLOCKED Locally** — zero local Hindi Vosk model and zero Hindi Windows SAPI5 voices (`only David & Zira en-US` installed). External Google STT fallback requires internet and explicit privacy consent.
4. **Odia Offline STT / Local TTS:** **BLOCKED** — zero local Odia Vosk model, zero Odia TTS voices, zero automated validation tests, and unverified external STT support.
5. **`webrtcvad` / `silero-vad`:** **NOT AVAILABLE** (would require package installation if chosen over pure-Python/`numpy` energy + ZCR VAD).

---

## 14. Proposed Phase 3 Implementation Sequence

1. **Stage 3.1 — Streaming Chunked Capture, Energy VAD & Cancellable Recognition:**
   - Convert `AudioCapture` to cancellable PCM frame streaming (`stop_event`), wire `VoiceActivityDetector`, expose Vosk `AcceptWaveform` + `PartialResult()` without blocking on `sr.Recognizer.listen()`, preload English Vosk model, and enforce language-aware model discovery (`VoskSTTEngine`) failing closed offline without unintended downloads.
2. **Stage 3.2 — SAPI5 COM Thread Safety, Interruption & Resource Cleanup:**
   - Add `pythoncom.CoInitialize()`/`CoUninitialize()`, safe worker-owned `engine.stop()` / interruptible synthesis queue, `VoiceSpeaker.shutdown()` + `VoiceManager.shutdown()` wired into `ui/app.py:destroy()`, and optional `piper-tts` adapter interface behind availability check (only if Piper is installed later).
3. **Stage 3.3 — Privacy Hardening, `auto_send_voice`, Wake-Word Gating & Language Truthfulness:**
   - Attach redaction filter + stop verbatim transcript logging in `logs/voice.log`, wire `auto_send_voice` in `ui/chat.py`, explicitly gate `start_wake_word_listener()` on user setting & mic privacy consent, and update UI/settings language selector to accurately display offline availability vs missing models for Hindi/Odia.
4. **Stage 3.4 — Automated Tests, Hardware 10-Run Benchmark & Phase 3 Closure:**
   - Add automated tests for all 13 matrix cases (`tests/`), execute the 10-run live microphone/speaker latency & barge-in benchmark on Windows host, verify PostgreSQL/SQLite/Git preservation, and publish the Phase 3 closure report.

---

## 15. Exact Files Likely to Require Modification in Phase 3

- [voice/audio_capture.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/audio_capture.py)
- [voice/vad.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/vad.py)
- [voice/listener.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/listener.py)
- [voice/stt/vosk_engine.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/stt/vosk_engine.py)
- [voice/stt/local_first.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/stt/local_first.py)
- [voice/stt/google_engine.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/stt/google_engine.py)
- [voice/speaker.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/speaker.py)
- [voice/voice_manager.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/voice_manager.py)
- [voice/language.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/voice/language.py)
- [ui/chat.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/chat.py)
- [ui/app.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/app.py)
- [ui/setting.py](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/ui/setting.py)
- [config/voice_settings.json](file:///c:/Users/ASHISH/OneDrive/Desktop/Documents/my%20own%20voice%20assistant/config/voice_settings.json)
- New/updated tests under `tests/` (leaving PostgreSQL `backend/` untouched unless explicitly requested)

---

## 16. Git and Database Preservation Evidence

Verified after writing this report:
- **Source / Config / Tests Modified in Phase 3A:** **None** (`0` files edited; all `10` tracked Stage 2.2.5 modifications + `13` prior `docs/` reports preserved intact).
- **Packages Installed / Models Downloaded:** **None**.
- **PostgreSQL (`oliver_postgres` `16.8`):** `oliver_db`, `oliver_test`, and `oliver_restore_verify` remain at Alembic revision `001_initial_schema` with `0` application rows.
- **SQLite:** `database/oliver.db` (`192,512` bytes, `07-11-2026 19:38:26`) and `backend/oliver_dev.db` (`94,208` bytes, `07-11-2026 18:12:44`) untouched (`idx_reminders_lease` intentionally untouched).
- **Git Branch / HEAD:** `main` @ `cbd5d806d3480b8f73c9428e5518cff72130216c` (`0` commits/pushes/staging).

---

## 17. Final Readiness Verdict

**Verdict: READY WITH CONDITIONS**

Phase 3 can begin immediately for **local English (`en-US`) voice pipeline hardening** (chunked cancellable capture, wired energy VAD, Vosk partial/language-safe loading, SAPI5 COM thread safety and clean shutdown, privacy log redaction, and `auto_send_voice` / wake-word wiring fixes) under the conditions in Section 13. Enabling Piper TTS, Whisper STT, or offline Hindi/Odia voice support remains **BLOCKED** unless the user separately authorizes dependency installation and offline model provisioning.
