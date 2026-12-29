"""Tests for OLIVER 3.0 Futuristic AI Desktop Interface components, real telemetry, and navigation."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ui.components import SidebarNavigation, SystemInsightsPanel, TopNavigation
from ui.smart_chat import ChatView, MessageBubble
from ui.theme import OLIVER_THEME, gradient_color_at, lerp_hex, make_neon_icon
from ui.views import DashboardView, VoiceSettingsView
from ui.voice_widget import AudioWaveform, VOICE_STATE_COPY, VoiceAssistantWidget
from voice.audio_capture import AudioCapture
from voice.voice_manager import VoiceManager


def test_design_system_colors_gradients_and_icons() -> None:
    """Verify exact color tokens, gradient interpolation, and icon generation."""
    assert OLIVER_THEME.BG == "#070817"
    assert OLIVER_THEME.SIDEBAR == "#080B1C"
    assert OLIVER_THEME.PANEL == "#101329"
    assert OLIVER_THEME.PANEL_SECONDARY == "#151A35"
    assert OLIVER_THEME.PURPLE == "#8B42F5"
    assert OLIVER_THEME.VIOLET == "#B44BFF"
    assert OLIVER_THEME.CYAN == "#19D8FF"
    assert OLIVER_THEME.PINK == "#EC55D8"
    assert OLIVER_THEME.TEXT_PRIMARY == "#F4F5FF"
    assert OLIVER_THEME.TEXT_SECONDARY == "#9298B8"

    assert lerp_hex("#000000", "#ffffff", 0.0) == "#000000"
    assert lerp_hex("#000000", "#ffffff", 1.0) == "#ffffff"
    assert gradient_color_at(0.25).startswith("#")

    for name in ("logo", "dashboard", "assistant", "conversations", "mic", "analytics", "integrations", "settings"):
        icon = make_neon_icon(name, OLIVER_THEME.CYAN, size=18)
        assert icon is not None


def test_audio_waveform_no_fake_mic_activity_and_real_rms_scaling() -> None:
    """Verify AudioWaveform stays flat during IDLE/READY and scales with real RMS during LISTENING."""
    wf = AudioWaveform(num_bars=16)

    idle_bars = wf.sample_heights("IDLE", raw_audio_level=0.9, phase=1.2)
    assert all(b == pytest.approx(0.04) for b in idle_bars)

    ready_bars = wf.sample_heights("READY", raw_audio_level=0.8, phase=2.0)
    assert all(b == pytest.approx(0.04) for b in ready_bars)

    silent_listen = wf.sample_heights("LISTENING", raw_audio_level=0.0, phase=0.5)
    assert max(silent_listen) <= 0.065

    active_listen = wf.sample_heights("LISTENING", raw_audio_level=0.75, phase=1.0)
    assert max(active_listen) > 0.45

    speaking_bars = wf.sample_heights("SPEAKING", raw_audio_level=0.0, phase=0.8)
    assert max(speaking_bars) > 0.25


def test_voice_capture_and_manager_real_audio_level() -> None:
    """Verify AudioCapture and VoiceManager expose 0.0 when inactive and track real level safely."""
    cap = AudioCapture()
    assert cap.current_audio_level == 0.0

    with cap._lock:
        cap._is_active = True
    cap._current_audio_level = 0.62
    assert cap.current_audio_level == pytest.approx(0.62)

    with cap._lock:
        cap._is_active = False
    assert cap.current_audio_level == 0.0

    with (
        patch("voice.voice_manager.VoiceListener") as mock_listener_cls,
        patch("voice.voice_manager.VoiceSpeaker"),
        patch("voice.voice_manager.WakeWordDetector"),
    ):
        mock_cap = MagicMock()
        mock_cap.is_active = False
        mock_cap.current_audio_level = 0.5
        mock_listener_cls.return_value.capture = mock_cap
        vm = VoiceManager()
        assert vm.current_audio_level == 0.0
        mock_cap.is_active = True
        assert vm.current_audio_level == pytest.approx(0.5)


def test_voice_state_copy_and_shutdown_stops_ring() -> None:
    """Verify required state texts and SHUTTING_DOWN callback cancellation."""
    assert VOICE_STATE_COPY["IDLE"][0] == "Hello, I am OLIVER."
    assert VOICE_STATE_COPY["IDLE"][1] == "Tap to speak"
    assert VOICE_STATE_COPY["LISTENING"][0] == "Listening..."
    assert VOICE_STATE_COPY["PROCESSING"][0] == "Processing your request..."
    assert VOICE_STATE_COPY["SPEAKING"][0] == "Speaking..."

    from ui.voice_widget import AnimatedVoiceRing

    ring = object.__new__(AnimatedVoiceRing)
    ring._state = "READY"
    ring._anim_job = "job_abc"
    ring._stopped = False
    ring.after_cancel = MagicMock()

    ring.set_state("SHUTTING_DOWN")
    assert ring._stopped is True
    assert ring._anim_job is None
    ring.after_cancel.assert_called_once_with("job_abc")


def test_gui_shell_navigation_resizing_insights_chat_and_clean_shutdown(tmp_path: Path) -> None:
    """Instantiate real AshishApp headlessly (hidden window), switch views, test controls, and shut down cleanly."""
    import tkinter as tk
    from ui.app import AshishApp

    try:
        test_root_probe = tk.Tk()
        test_root_probe.withdraw()
        test_root_probe.destroy()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")

    # Isolate settings and SQLite store cleanly inside tmp_path
    vm_settings_path = tmp_path / "voice_settings.json"
    chat_db_path = tmp_path / "test_chat.db"

    with (
        patch("voice.voice_manager.VoiceListener"),
        patch("voice.voice_manager.VoiceSpeaker"),
        patch("voice.voice_manager.WakeWordDetector"),
        patch("ui.app.AshishAssistant") as mock_asst_cls,
        patch("ui.app.VoiceManager", side_effect=lambda *a, **kw: VoiceManager(settings_path=vm_settings_path)),
        patch("ui.app.ChatStore", side_effect=lambda *a, **kw: __import__("database.chat_db", fromlist=["ChatStore"]).ChatStore(db_path=chat_db_path)),
    ):
        mock_asst = mock_asst_cls.return_value
        mock_asst.ai_service.check_health.return_value = (True, "http://127.0.0.1:11434", "llama3.2:latest", ["llama3.2:latest"], "")

        app = AshishApp()
        try:
            app.withdraw()
            app.update_idletasks()

            # 1. Initial dashboard screen & widgets exist
            assert app._active_page == "dashboard"
            assert isinstance(app.dashboard_view, DashboardView)
            assert isinstance(app.dashboard_view.voice_widget, VoiceAssistantWidget)
            assert isinstance(app.sidebar, SidebarNavigation)
            assert isinstance(app.top_bar, TopNavigation)
            assert isinstance(app.dashboard_view.insights_panel, SystemInsightsPanel)
            assert isinstance(app.chat_view, ChatView)
            assert isinstance(app.voice_settings_view, VoiceSettingsView)

            # 2. Verify initial truthful Insight defaults ("Unavailable" before turns)
            assert app.dashboard_view.insights_panel.cards["activity"].value_lbl.cget("text") == "Unavailable"

            # 3. Verify Navigation across all 7 screens
            for key in ("assistant", "conversations", "voice_settings", "analytics", "integrations", "app_settings", "dashboard"):
                app.navigate_to(key)
                app.update_idletasks()
                assert app._active_page == key

            # 4. Verify Voice state transitions update widget copy
            for st, expected_headline in (
                ("LISTENING", "Listening..."),
                ("PROCESSING", "Processing your request..."),
                ("SPEAKING", "Speaking..."),
                ("READY", "Hello, I am OLIVER."),
            ):
                app.set_state(st)
                assert app.dashboard_view.voice_widget.headline_label.cget("text") == expected_headline

            # 5. Verify Auto Send OFF draft notification path without auto-submitting
            app.console_panel._process_command = MagicMock()
            app.console_panel._populate_voice_draft("open calculator")
            app.console_panel._process_command.assert_not_called()
            assert app.console_panel.entry.get() == "open calculator"

            # 6. Verify real AI turn updates insight metrics
            app._on_ai_turn_completed({"source": "backend", "status": "VERIFIED", "latency_ms": 215.0})
            assert app.dashboard_view.insights_panel.cards["activity"].value_lbl.cget("text") == "215 ms"

            # 7. Verify conversation list rendering & MessageBubble
            app.chat_view._apply_conversations(
                [{"id": "conv-1", "title": "Stage 3 Test Thread", "updated_at": "2026-12-26T08:00:00"}],
                source="backend",
                has_more=False,
            )
            assert app.dashboard_view.insights_panel.cards["conversations"].value_lbl.cget("text") == "1"
            app.console_panel.render_history_messages(
                [
                    {"role": "user", "content": "Hello OLIVER", "created_at": "2026-12-26T08:00:00"},
                    {"role": "assistant", "content": "Hello! Ready to assist.", "created_at": "2026-12-26T08:00:01"},
                ],
                conversation_id="conv-1",
            )
            bubbles = [w for w in app.console_panel.console_feed.winfo_children() if isinstance(w, MessageBubble)]
            assert len(bubbles) == 2

            # 8. Verify Voice Settings persistence without touching repo defaults
            app.navigate_to("voice_settings")
            app.voice_settings_view.auto_send_voice.deselect()
            app.voice_settings_view.save_to_manager()
            assert vm_settings_path.exists()
            assert app.voice_manager.settings["auto_send_voice"] is False

            # 9. Verify smaller desktop resize does not raise geometry errors
            app.geometry("1080x700")
            app.update_idletasks()
        finally:
            app.destroy()
            assert app._is_destroyed is True
            assert app._shutdown_status in ("UI_CLOSED", "SHUTDOWN_INCOMPLETE")
