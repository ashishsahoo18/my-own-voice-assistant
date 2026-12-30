"""Comprehensive automated test suite for OLIVER 3.0 Phase 3B (Local English Voice Pipeline)."""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import speech_recognition as sr

from core.config import VoiceSettings
from ui.event_bridge import UIEventQueue
from voice.audio_capture import AudioCapture, MicrophoneError
from voice.confirmation_bridge import VoiceConfirmationBridge
from voice.listener import VoiceListener
from voice.speaker import VoiceSpeaker
from voice.states import VoiceState, VoiceStateMachine
from voice.stt.base import TranscriptionResult
from voice.stt.local_first import LocalFirstSTTEngine
from voice.stt.vosk_engine import VoskSTTEngine
from voice.vad import VoiceActivityDetector
from voice.voice_manager import VoiceManager


# ------------------------------------------------------------------------------
# A. Vosk Model Selection, Offline Safety & Streaming Partial/Final Results
# ------------------------------------------------------------------------------


def test_vosk_english_model_selection_ignores_foreign_and_never_downloads(tmp_path):
    """Vosk selects valid local English models only, rejects missing/unsupported langs, and never downloads."""
    # Create fake foreign model directory and verify it is ignored
    foreign_dir = tmp_path / "vosk-model-small-hi-0.22"
    (foreign_dir / "conf").mkdir(parents=True)

    en_dir = tmp_path / "vosk-model-small-en-us-0.15"
    (en_dir / "conf").mkdir(parents=True)

    with patch("voice.stt.vosk_engine.Path.home", return_value=tmp_path / "empty_home"):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(tmp_path / "empty_local")}):
            # 1. Explicit foreign path must be rejected
            eng_foreign = VoskSTTEngine(model_path=foreign_dir, language="en-us")
            assert eng_foreign.is_available() is False
            with pytest.raises(RuntimeError, match="not found locally"):
                eng_foreign.preload_model()

            # 2. Unsupported language rejected explicitly even when English path exists
            eng_hi = VoskSTTEngine(model_path=en_dir, language="hi-IN")
            assert eng_hi.is_available("hi-IN") is False
            with pytest.raises(RuntimeError, match="Unsupported offline"):
                eng_hi.preload_model("hi-IN")

    # 3. Missing local directory fails closed cleanly without calling vosk.Model(lang=...)
    missing_cache = tmp_path / ".cache" / "vosk"
    missing_cache.mkdir(parents=True)
    # Put ONLY a non-English model in cache
    bad_cached = missing_cache / "vosk-model-small-ru-0.22"
    (bad_cached / "conf").mkdir(parents=True)

    with (
        patch("voice.stt.vosk_engine.Path.home", return_value=tmp_path),
        patch.dict("os.environ", {"LOCALAPPDATA": str(tmp_path)}),
        patch("vosk.Model") as mock_vosk_model,
    ):
        eng_missing = VoskSTTEngine(language="en-us")
        assert eng_missing._locate_model_directory("en-us") is None
        assert eng_missing.is_available("en-us") is False
        with pytest.raises(RuntimeError, match="Automatic network download is disabled"):
            eng_missing.preload_model("en-us")
        mock_vosk_model.assert_not_called()

    # 4. Valid English cached model loads cleanly
    real_cache_en = missing_cache / "vosk-model-small-en-us-0.15"
    (real_cache_en / "conf").mkdir(parents=True)
    with (
        patch("voice.stt.vosk_engine.Path.home", return_value=tmp_path),
        patch.dict("os.environ", {"LOCALAPPDATA": str(tmp_path)}),
        patch("vosk.Model", return_value=MagicMock()) as mock_vosk_model,
    ):
        eng_ok = VoskSTTEngine(language="en-us")
        assert eng_ok._locate_model_directory("en-us") == real_cache_en
        eng_ok.preload_model("en-us")
        mock_vosk_model.assert_called_once_with(str(real_cache_en))


def test_vosk_streaming_partial_final_empty_invalid_and_cancel():
    """Verify streaming partials, single final delivery, malformed JSON, empty output, and cancel."""
    engine = VoskSTTEngine(language="en-us")
    engine._is_initialized = True
    engine._model = MagicMock()

    mock_rec = MagicMock()
    mock_rec.AcceptWaveform.side_effect = [False, True, False]
    mock_rec.PartialResult.side_effect = [
        json.dumps({"partial": "open"}),
        json.dumps({"partial": "notepad now"}),
    ]
    mock_rec.Result.return_value = json.dumps({
        "text": "open",
        "result": [{"word": "open", "conf": 0.9}],
    })
    mock_rec.FinalResult.return_value = json.dumps({
        "text": "notepad",
        "result": [{"word": "notepad", "conf": 0.8}],
    })

    partials: list[str] = []
    with patch("vosk.KaldiRecognizer", return_value=mock_rec):
        session = engine.start_streaming_session(language="en-us")
        session.feed_pcm(b"\x01\x00" * 512, on_partial=partials.append)
        session.feed_pcm(b"\x02\x00" * 512, on_partial=partials.append)
        session.feed_pcm(b"\x03\x00" * 512, on_partial=partials.append)
        final_res = session.finalize()
        with pytest.raises(RuntimeError, match="already finalized"):
            session.finalize()

    assert partials == ["open", "open", "open notepad now"]
    assert final_res.text == "open notepad"
    assert final_res.confidence == pytest.approx(0.85, rel=1e-3)
    assert final_res.is_offline is True

    # Empty & malformed recognizer output
    bad_rec = MagicMock()
    bad_rec.AcceptWaveform.return_value = False
    bad_rec.PartialResult.return_value = "NOT_JSON"
    bad_rec.FinalResult.return_value = "{bad"
    with patch("vosk.KaldiRecognizer", return_value=bad_rec):
        s_bad = engine.start_streaming_session(language="en-us")
        assert s_bad.feed_pcm(b"\x01\x00" * 256) is None
        bad_res = s_bad.finalize()
    assert bad_res.text == ""
    assert bad_res.confidence is None

    # Cancellation drops recognizer and never leaks text
    cancel_rec = MagicMock()
    with patch("vosk.KaldiRecognizer", return_value=cancel_rec):
        s_can = engine.start_streaming_session(language="en-us")
        s_can.cancel()
        cancel_res = s_can.finalize()
    assert cancel_res.text == ""
    assert cancel_res.details.get("cancelled") is True
    cancel_rec.FinalResult.assert_not_called()


# ------------------------------------------------------------------------------
# B. Non-Blocking Chunked Audio Capture & Resource Cleanup
# ------------------------------------------------------------------------------


def _make_fake_pyaudio_factory(chunks: list[bytes], *, device_count: int = 1, read_delay: float = 0.0):
    created_instances = []
    created_streams = []

    class FakeStream:
        def __init__(self):
            self._idx = 0
            self.stopped = False
            self.closed = False

        def read(self, num_frames: int, exception_on_overflow: bool = False) -> bytes:
            if read_delay:
                time.sleep(read_delay)
            if self._idx < len(chunks):
                out = chunks[self._idx]
                self._idx += 1
                return out
            return b"\x00\x00" * num_frames

        def stop_stream(self):
            self.stopped = True

        def close(self):
            self.closed = True

    class FakePyAudio:
        def __init__(self):
            self.terminated = False
            created_instances.append(self)

        def get_device_count(self):
            return device_count

        def get_device_info_by_index(self, idx: int):
            return {"name": "Fake Mic", "maxInputChannels": 1}

        def open(self, **kwargs):
            st = FakeStream()
            created_streams.append(st)
            return st

        def terminate(self):
            self.terminated = True

    return FakePyAudio, created_instances, created_streams


def test_audio_capture_missing_mic_duplicate_cancel_and_cleanup():
    """Verify missing mic error, duplicate capture guard, fast cancellation, cleanup, and shutdown."""
    # 1. Missing microphone
    NoMicPA, pa_list, st_list = _make_fake_pyaudio_factory([], device_count=0)
    with patch("voice.audio_capture.pyaudio.PyAudio", new=NoMicPA):
        cap = AudioCapture()
        with pytest.raises(MicrophoneError, match="No audio input microphone"):
            cap.capture_pcm_stream(timeout=0.5)
    assert pa_list[0].terminated is True
    assert cap.is_active is False

    # 2. Fast cancellation & resource cleanup
    silent_chunk = b"\x00\x00" * 1024
    SlowPA, pa_list2, st_list2 = _make_fake_pyaudio_factory([silent_chunk] * 50, read_delay=0.02)
    with patch("voice.audio_capture.pyaudio.PyAudio", new=SlowPA):
        cap2 = AudioCapture()
        cap2._has_calibrated = True
        cap2._calibrated_energy = 100.0
        result_box = {}

        def run_cap():
            result_box["out"] = cap2.capture_pcm_stream(timeout=5.0)

        t = threading.Thread(target=run_cap, daemon=True)
        t.start()
        deadline = time.monotonic() + 1.0
        while not cap2.is_active and time.monotonic() < deadline:
            time.sleep(0.005)
        assert cap2.is_active is True

        # Duplicate capture session rejected while first is active (without blocking on _lock)
        with pytest.raises(MicrophoneError, match="already active"):
            cap2.capture_pcm_stream(timeout=0.2)

        t_cancel = time.monotonic()
        cap2.cancel()
        t.join(timeout=1.0)
        elapsed = time.monotonic() - t_cancel

    assert elapsed < 0.5
    assert result_box["out"] == (b"", True)
    assert cap2.is_active is False
    assert st_list2[0].stopped is True and st_list2[0].closed is True
    assert pa_list2[0].terminated is True

    # 3. Worker/capture shutdown refuses new capture cleanly
    cap2.shutdown()
    assert cap2.capture_pcm_stream(timeout=0.5) == (b"", True)


# ------------------------------------------------------------------------------
# C. VAD Integration (Speech, Silence Timeout, End-of-Speech, Reset)
# ------------------------------------------------------------------------------


def test_vad_state_transitions_and_listener_integration():
    """Verify VAD detects speech start/end, resets between sessions, and runs inside VoiceListener."""
    vad = VoiceActivityDetector(energy_threshold=200.0, min_speech_frames=2, silence_timeout_s=0.18)
    loud = (b"\x00\x30" + b"\x00\xd0") * 512
    silence = b"\x00\x00" * 1024

    # Speech start after 2 frames, then end-of-speech after accumulated silence
    d1 = vad.process_frame(loud, frame_duration_s=0.064)
    assert d1.is_speech is True and d1.speech_started is False
    d2 = vad.process_frame(loud, frame_duration_s=0.064)
    assert d2.speech_started is True and d2.speech_ended is False

    for _ in range(3):
        d_end = vad.process_frame(silence, frame_duration_s=0.064)
    assert d_end.speech_ended is True

    # Reset clears session state cleanly
    vad.reset(silence_timeout_s=0.5)
    assert vad.speech_started is False

    # Listener connects VAD + AudioCapture + VoskStreamingSession
    chunks = [loud, loud, loud, silence, silence, silence]
    SpeechPA, _, _ = _make_fake_pyaudio_factory(chunks)
    mock_rec = MagicMock()
    mock_rec.AcceptWaveform.return_value = False
    mock_rec.PartialResult.return_value = json.dumps({"partial": "hello oliver"})
    mock_rec.FinalResult.return_value = json.dumps({
        "text": "hello oliver",
        "result": [{"word": "hello", "conf": 0.9}, {"word": "oliver", "conf": 0.95}],
    })

    vosk_eng = VoskSTTEngine(language="en-us")
    vosk_eng._is_initialized = True
    vosk_eng._model = MagicMock()

    partials = []
    with (
        patch("voice.audio_capture.pyaudio.PyAudio", new=SpeechPA),
        patch("vosk.KaldiRecognizer", return_value=mock_rec),
    ):
        listener = VoiceListener(stt_engine=vosk_eng)
        listener.capture._has_calibrated = True
        listener.capture._calibrated_energy = 100.0
        res = listener.listen_once_result(timeout=2, silence_timeout=0.15, on_partial=partials.append)

    assert res.text == "hello oliver"
    assert res.confidence == pytest.approx(0.925, rel=1e-3)
    assert partials

    # Silence timeout raises cleanly via listener -> empty result (no infinite loop)
    SilentPA, _, _ = _make_fake_pyaudio_factory([silence] * 20, read_delay=0.02)
    with (
        patch("voice.audio_capture.pyaudio.PyAudio", new=SilentPA),
        patch("vosk.KaldiRecognizer", return_value=mock_rec),
    ):
        listener2 = VoiceListener(stt_engine=vosk_eng)
        listener2.capture._has_calibrated = True
        listener2.capture._calibrated_energy = 100.0
        t_res = listener2.listen_once_result(timeout=0.08, silence_timeout=0.15)
    assert t_res.text == ""
    assert listener2.capture.is_active is False


# ------------------------------------------------------------------------------
# D. SAPI5 COM Thread Safety, Barge-In & Worker Shutdown
# ------------------------------------------------------------------------------


def test_speaker_com_thread_ownership_barge_in_and_shutdown():
    """COM init/uninit and engine calls stay on worker thread; shutdown is idempotent and handles init failure."""
    worker_tids = []
    uninit_tids = []
    voice_stub = MagicMock()
    voice_stub.id = "TTS_ZIRA"
    voice_stub.name = "Microsoft Zira Desktop - English (United States)"

    fake_engine = MagicMock()
    fake_engine.getProperty.return_value = [voice_stub]

    fake_pythoncom = types.SimpleNamespace(
        CoInitialize=lambda: worker_tids.append(threading.get_ident()),
        CoUninitialize=lambda: uninit_tids.append(threading.get_ident()),
    )

    with (
        patch.dict(sys.modules, {"pythoncom": fake_pythoncom}),
        patch("voice.speaker.pyttsx3.init", return_value=fake_engine),
    ):
        sp = VoiceSpeaker(voice="TTS_ZIRA")
        assert len(sp.get_available_voices()) == 1
        sp.speak("Hello world.", wait=True)
        fake_engine.say.assert_called_with("Hello world.")
        fake_engine.runAndWait.assert_called()

        # Barge-in / stop from caller thread NEVER invokes engine.stop() on wrong thread directly
        fake_engine.stop.reset_mock()
        sp.barge_in()
        fake_engine.stop.assert_not_called()

        # Idempotent clean shutdown joins worker and runs CoUninitialize on same worker TID
        sp.shutdown()
        sp.shutdown()
        assert sp.is_shutdown is True
        assert not sp._worker_thread.is_alive()

        # No new speech starts after shutdown
        calls_before = fake_engine.say.call_count
        sp.speak("Should not speak", wait=True)
        assert fake_engine.say.call_count == calls_before

    assert len(worker_tids) == 1
    assert worker_tids == uninit_tids
    assert worker_tids[0] != threading.get_ident()

    # Engine init failure keeps UI/caller responsive and unblocked
    with (
        patch.dict(sys.modules, {"pythoncom": fake_pythoncom}),
        patch("voice.speaker.pyttsx3.init", side_effect=RuntimeError("SAPI COM failure")),
    ):
        sp_fail = VoiceSpeaker()
        sp_fail.speak("Graceful fallback", wait=True)
        assert sp_fail.get_available_voices() == []
        sp_fail.shutdown()


# ------------------------------------------------------------------------------
# E. State Machine, Auto-Send Voice & Wake-Word Opt-In
# ------------------------------------------------------------------------------


def test_voice_state_machine_and_cancel_barge_in_flow(tmp_path):
    """Verify validated state transitions including IDLE, CANCELLING, and terminal SHUTTING_DOWN."""
    sm = VoiceStateMachine(initial_state=VoiceState.READY)
    assert sm.can_transition_to(VoiceState.LISTENING) is True
    sm.transition_to(VoiceState.LISTENING)
    sm.transition_to(VoiceState.CANCELLING)
    assert sm.current_state == VoiceState.CANCELLING
    sm.transition_to(VoiceState.READY)
    sm.transition_to(VoiceState.SHUTTING_DOWN)
    # Invalid transition out of SHUTTING_DOWN is rejected
    sm.transition_to(VoiceState.READY)
    assert sm.current_state == VoiceState.SHUTTING_DOWN

    settings_file = tmp_path / "vs.json"
    with patch("voice.voice_manager.VoiceSpeaker"):
        vm = VoiceManager(settings_path=settings_file)
        assert vm.settings["wake_word_enabled"] is False
        assert vm.settings["fallback_external_allowed"] is False

        # Wake word must NOT start without explicit opt-in
        cb = MagicMock()
        vm.start_wake_word_listener(cb)
        assert vm.wake_detector.is_alive is False

        vm.cancel_voice_input()
        vm.shutdown()
        assert vm.current_state == VoiceState.SHUTTING_DOWN


def test_ui_auto_send_enabled_disabled_empty_error_and_conv_preservation(tmp_path):
    """Verify auto_send_voice=True vs False, empty/error non-submission, and conversation_id preservation."""
    import customtkinter as ctk
    from ui.chat import CommandConsolePanel

    settings_file = tmp_path / "ui_vs.json"
    with (
        patch("voice.voice_manager.VoiceSpeaker"),
        patch("voice.voice_manager.WakeWordDetector"),
    ):
        vm = VoiceManager(settings_path=settings_file)

    bridge = UIEventQueue()
    mock_assistant = MagicMock()
    mock_store = MagicMock()

    with (
        patch.object(ctk.CTkFrame, "__init__", return_value=None),
        patch.object(CommandConsolePanel, "_build_ui"),
        patch.object(CommandConsolePanel, "_load_history"),
        patch("customtkinter.StringVar"),
    ):
        panel = CommandConsolePanel(
            master=MagicMock(),
            assistant=mock_assistant,
            store=mock_store,
            voice_manager=vm,
            event_bridge=bridge,
        )
        panel.transcript_var = MagicMock()
        panel.status_var = MagicMock()
        panel.telemetry_engine_var = MagicMock()
        panel.telemetry_status_var = MagicMock()
        panel.telemetry_conf_var = MagicMock()
        panel.telemetry_latency_var = MagicMock()
        panel.entry = MagicMock()
        panel._process_command = MagicMock()
        panel._active_conversation_id = "conv-keep-42"

        # 1. auto_send_voice = True -> submits non-empty transcript
        vm.settings["auto_send_voice"] = True
        with patch.object(vm, "listen_once", return_value="hello oliver") as mock_listen:
            vm.last_transcription_result = TranscriptionResult(text="hello oliver", confidence=0.9, engine="vosk_local")
            panel._handle_voice_input()
        bridge.process_events()
        panel._process_command.assert_called_once_with("hello oliver")
        assert panel._active_conversation_id == "conv-keep-42"

        # 2. auto_send_voice = False -> inserts into entry WITHOUT submitting
        panel._process_command.reset_mock()
        vm.settings["auto_send_voice"] = False
        with patch.object(vm, "listen_once", return_value="draft message"):
            vm.last_transcription_result = TranscriptionResult(text="draft message", confidence=0.9, engine="vosk_local")
            panel._handle_voice_input()
        bridge.process_events()
        panel._process_command.assert_not_called()
        panel.entry.insert.assert_called_with(0, "draft message")

        # 3. Empty / whitespace / failed recognition never submits & preserves conversation_id
        for transcript, engine in (("   ", "vosk_local"), ("", "error")):
            panel._process_command.reset_mock()
            vm.settings["auto_send_voice"] = True
            with patch.object(vm, "listen_once", return_value=transcript):
                vm.last_transcription_result = TranscriptionResult(text=transcript, confidence=0.0, engine=engine)
                panel._handle_voice_input()
            bridge.process_events()
            panel._process_command.assert_not_called()
            assert panel._active_conversation_id == "conv-keep-42"


# ------------------------------------------------------------------------------
# F. Privacy: No Raw Transcript Logging & No External Network Speech Fallback
# ------------------------------------------------------------------------------


def test_privacy_no_raw_transcripts_logged_and_no_external_fallback(tmp_path):
    """Voice logs never write raw speech text, and external Google STT never runs via VoiceManager."""
    vs_cfg = VoiceSettings()
    assert vs_cfg.fallback_external_allowed is False

    settings_file = tmp_path / "priv_vs.json"
    log_records: list[str] = []

    class MemoryHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(self.format(record))

    test_logger = logging.getLogger(f"oliver.voice.test.{tmp_path.name}")
    test_logger.handlers.clear()
    test_logger.setLevel(logging.INFO)
    h = MemoryHandler()
    test_logger.addHandler(h)

    secret_spoken = "PRIVATE_VOICE_TRANSCRIPT_991122 password='secret'"

    with patch("voice.voice_manager.VoiceSpeaker"):
        # Even if user settings JSON tries to enable external fallback, VoiceManager forces offline-only
        settings_file.write_text(
            json.dumps({"fallback_external_allowed": True, "wake_word_enabled": False}),
            encoding="utf-8",
        )
        vm = VoiceManager(settings_path=settings_file, logger=test_logger)
        assert vm.settings["fallback_external_allowed"] is False
        assert vm.listener.stt_engine.fallback_external_allowed is False

        with patch.object(vm.listener.stt_engine.fallback_engine, "transcribe") as mock_google:
            # 1. Local engine fails -> Google fallback must NEVER be called
            with (
                patch.object(vm.listener.capture, "capture_audio", return_value=MagicMock(spec=sr.AudioData)),
                patch.object(vm.listener.stt_engine.local_engine, "is_available", return_value=True),
                patch.object(vm.listener.stt_engine.local_engine, "transcribe", side_effect=RuntimeError("Vosk offline fail")),
            ):
                res_fail = vm.listen_once_result()
            assert res_fail.text == ""
            mock_google.assert_not_called()

            # 2. Local engine succeeds -> transcript NEVER appears in logs
            mock_res = TranscriptionResult(text=secret_spoken, confidence=0.91, engine="vosk_local", is_offline=True)
            with (
                patch.object(vm.listener.capture, "capture_audio", return_value=MagicMock(spec=sr.AudioData)),
                patch.object(vm.listener.stt_engine.local_engine, "is_available", return_value=True),
                patch.object(vm.listener.stt_engine.local_engine, "transcribe", return_value=mock_res),
            ):
                res_ok = vm.listen_once_result()
            assert res_ok.text == secret_spoken
            mock_google.assert_not_called()

    # Confirmation bridge also omits raw spoken transcript from logs
    with patch("voice.confirmation_bridge.get_audit_logger") as mock_audit:
        bridge = VoiceConfirmationBridge(logger=test_logger)
        bridge.process_voice_response("tok-123", secret_spoken)
        audit_kwargs = mock_audit.return_value.record_event.call_args.kwargs
        assert "transcript" not in audit_kwargs["details"]

    joined = "\n".join(log_records)
    assert "PRIVATE_VOICE_TRANSCRIPT_991122" not in joined
    assert "password='secret'" not in joined
    assert "Recognition started" in joined
    assert "Recognition completed" in joined
