"""Main desktop shell for OLIVER 3.0 — Futuristic AI Desktop Interface."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable, Optional

import customtkinter as ctk

try:
    import psutil
except ImportError:
    psutil = None

from ai.assistant import AshishAssistant
from config.settings import AppSettings
from core.config import OliverConfig, get_config
from database.chat_db import ChatStore
from ui.components import SidebarNavigation, TopNavigation
from ui.event_bridge import UIEventQueue
from ui.setting import VoiceSettingsWindow
from ui.smart_chat import ChatView
from ui.theme import OLIVER_THEME
from ui.views import (
    AnalyticsView,
    AppSettingsView,
    ConversationsView,
    DashboardView,
    IntegrationsView,
    LoginModal,
    VoiceSettingsView,
)
from voice.voice_manager import VoiceManager


ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class ConfirmationModal(ctk.CTkToplevel):
    """Modal dialog for dangerous commands, WhatsApp, Email, and safety confirmations."""

    def __init__(
        self,
        parent: ctk.CTk,
        title: str,
        message: str,
        on_confirm,
        on_cancel,
        confirm_text: str = "CONFIRM",
        accent_color: str = "#ff3b30",
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.geometry("520x280")
        self.resizable(False, False)
        self.configure(fg_color=OLIVER_THEME.SIDEBAR)

        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self._handled = False

        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 10))

        ctk.CTkLabel(
            header,
            text=f"⚠️ {title.upper()}",
            font=("Segoe UI", 14, "bold"),
            text_color=accent_color,
        ).pack(anchor="w")

        msg_frame = ctk.CTkFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=12,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        msg_frame.grid(row=1, column=0, padx=24, pady=10, sticky="nsew")

        ctk.CTkLabel(
            msg_frame,
            text=message,
            font=("Segoe UI", 12),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            wraplength=450,
            justify="left",
            anchor="w",
        ).pack(padx=14, pady=12, fill="both", expand=True)

        button_bar = ctk.CTkFrame(self, fg_color="transparent")
        button_bar.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 20))
        button_bar.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            button_bar,
            text="CANCEL",
            height=42,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
            font=("Segoe UI", 12, "bold"),
            command=self._cancel,
        ).grid(row=0, column=0, padx=(0, 8), sticky="ew")

        ctk.CTkButton(
            button_bar,
            text=confirm_text,
            height=42,
            corner_radius=10,
            fg_color=accent_color,
            hover_color="#33ddff" if accent_color in ("#00d2ff", OLIVER_THEME.CYAN) else "#B44BFF",
            font=("Segoe UI", 12, "bold"),
            command=self._confirm,
        ).grid(row=0, column=1, padx=(8, 0), sticky="ew")

    def _confirm(self) -> None:
        if self._handled:
            return
        self._handled = True
        self.destroy()
        if self.on_confirm:
            self.on_confirm()

    def _cancel(self) -> None:
        if self._handled:
            return
        self._handled = True
        self.destroy()
        if self.on_cancel:
            self.on_cancel()


class AgentTaskMonitorCard(ctk.CTkFrame):
    """Cockpit HUD card monitoring live multi-step agent planning and execution."""

    def __init__(self, parent: ctk.CTkFrame, on_cancel: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(
            parent,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.on_cancel = on_cancel
        self.active_task_id: Optional[str] = None

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=14, pady=(10, 4))

        ctk.CTkLabel(
            header,
            text="🎯 AGENT TASK MONITOR",
            font=("Segoe UI", 11, "bold"),
            text_color=OLIVER_THEME.CYAN,
            anchor="w",
        ).pack(side="left")

        self.status_badge = ctk.CTkLabel(
            header,
            text="IDLE",
            font=("Segoe UI", 10, "bold"),
            text_color=OLIVER_THEME.TEXT_MUTED,
        )
        self.status_badge.pack(side="right")

        self.goal_label = ctk.CTkLabel(
            self,
            text="Goal: Standby (No active agent task)",
            font=("Segoe UI", 11, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
            wraplength=340,
            justify="left",
        )
        self.goal_label.pack(fill="x", padx=14, pady=(0, 3))

        self.step_label = ctk.CTkLabel(
            self,
            text="Step: -- / -- • Tool: None",
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        )
        self.step_label.pack(fill="x", padx=14, pady=(0, 5))

        self.progress_bar = ctk.CTkProgressBar(
            self,
            height=7,
            corner_radius=4,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            progress_color=OLIVER_THEME.CYAN,
        )
        self.progress_bar.set(0.0)
        self.progress_bar.pack(fill="x", padx=14, pady=(0, 8))

        self.cancel_btn = ctk.CTkButton(
            self,
            text="⏹  CANCEL TASK",
            height=28,
            corner_radius=8,
            fg_color="#334155",
            hover_color="#475569",
            text_color="#94a3b8",
            font=("Segoe UI", 10, "bold"),
            state="disabled",
            command=self._handle_cancel_click,
        )
        self.cancel_btn.pack(fill="x", padx=14, pady=(0, 10))

    def update_progress(
        self,
        task_id: str,
        step: int,
        total_steps: int,
        tool_name: str,
        description: str,
        status: str,
    ) -> None:
        """Update monitor card state with truthful progress data."""
        self.active_task_id = task_id
        normalized_status = status.upper()

        badge_colors = {
            "PLANNING": ("PLANNING", "#00d2ff"),
            "EXECUTING_STEP": ("EXECUTING", "#38f7a6"),
            "WAITING_FOR_CONFIRMATION": ("NEED CONFIRM", "#f59e0b"),
            "COMPLETED": ("COMPLETED", "#10b981"),
            "FAILED": ("FAILED", "#ef4444"),
            "CANCELLED": ("CANCELLED", "#64748b"),
        }
        badge_text, badge_color = badge_colors.get(normalized_status, (normalized_status, "#8da5cc"))
        try:
            self.status_badge.configure(text=badge_text, text_color=badge_color)

            if total_steps > 0:
                pct = min(1.0, max(0.0, step / float(total_steps)))
                self.progress_bar.set(pct)
                self.step_label.configure(
                    text=f"Step {step}/{total_steps} • Tool: {tool_name} ({description[:40]})"
                )
            else:
                self.progress_bar.set(0.0)
                self.step_label.configure(text=f"Tool: {tool_name} • {description[:40]}")

            if normalized_status in ("PLANNING", "EXECUTING_STEP", "WAITING_FOR_CONFIRMATION"):
                self.cancel_btn.configure(
                    state="normal",
                    fg_color="#7f1d1d",
                    hover_color="#991b1b",
                    text_color="#ffffff",
                )
            else:
                self.cancel_btn.configure(
                    state="disabled",
                    fg_color="#334155",
                    hover_color="#475569",
                    text_color="#94a3b8",
                )
        except Exception:
            pass

    def set_goal(self, goal: str) -> None:
        try:
            self.goal_label.configure(text=f"Goal: {goal}")
        except Exception:
            pass

    def _handle_cancel_click(self) -> None:
        if self.active_task_id and self.on_cancel:
            self.on_cancel(self.active_task_id)


class ReminderItemCard(ctk.CTkFrame):
    """Interactive card representing a single reminder in the HUD."""

    def __init__(
        self,
        parent: ctk.CTkFrame,
        reminder: Any,
        on_acknowledge: Optional[Callable[[int], None]] = None,
    ) -> None:
        st_val = getattr(reminder.status, "value", str(reminder.status)).upper() if hasattr(reminder, "status") else "PENDING"
        is_dispatched = st_val == "DISPATCHED"
        border_col = "#D97706" if is_dispatched else OLIVER_THEME.BORDER
        bg_col = OLIVER_THEME.PANEL_SECONDARY if is_dispatched else OLIVER_THEME.INPUT_BG

        super().__init__(
            parent,
            fg_color=bg_col,
            corner_radius=10,
            border_width=1,
            border_color=border_col,
        )
        self.pack(fill="x", padx=6, pady=3)
        self.reminder = reminder
        self.on_acknowledge = on_acknowledge

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(6, 2))

        title_text = getattr(reminder, "title", "Reminder")
        ctk.CTkLabel(
            header,
            text=f"⏰ {title_text}",
            font=("Segoe UI", 11, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        ).pack(side="left")

        st_color = "#f59e0b" if is_dispatched else ("#10b981" if st_val in ("ACKNOWLEDGED", "COMPLETED") else "#64748b")

        self.status_lbl = ctk.CTkLabel(
            header,
            text=st_val,
            font=("Segoe UI", 9, "bold"),
            text_color=st_color,
        )
        self.status_lbl.pack(side="right")

        bottom_row = ctk.CTkFrame(self, fg_color="transparent")
        bottom_row.pack(fill="x", padx=10, pady=(2, 6))

        remind_at = getattr(reminder, "remind_at", "") or ""
        time_str = remind_at[:16].replace("T", " ") if remind_at else "--"
        recurrence = getattr(reminder, "recurrence_rule", None)
        recur_str = f" • 🔁 {recurrence}" if recurrence else ""

        ctk.CTkLabel(
            bottom_row,
            text=f"{time_str}{recur_str}",
            font=("Segoe UI", 9),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        ).pack(side="left")

        self.ack_btn = ctk.CTkButton(
            bottom_row,
            text="ACKNOWLEDGE",
            height=24,
            width=88,
            corner_radius=6,
            font=("Segoe UI", 9, "bold"),
            fg_color="#065f46" if is_dispatched else "#1e293b",
            hover_color="#047857" if is_dispatched else "#334155",
            text_color="#ffffff",
            command=self._handle_ack,
        )
        self.ack_btn.pack(side="right")

    def _handle_ack(self) -> None:
        self.ack_btn.configure(state="disabled", text="ACKNOWLEDGED", fg_color="#1e293b", text_color="#64748b")
        self.status_lbl.configure(text="ACKNOWLEDGED", text_color="#10b981")
        if self.on_acknowledge:
            rem_id = getattr(self.reminder, "id", None)
            if rem_id is not None:
                self.on_acknowledge(rem_id)


class ReminderFeedPanel(ctk.CTkFrame):
    """HUD panel displaying active, due, and dispatched reminders."""

    def __init__(
        self,
        parent: ctk.CTkFrame,
        productivity_service: Optional[Any] = None,
        event_bridge: Optional[UIEventQueue] = None,
        on_count_changed: Optional[Callable[[int], None]] = None,
    ) -> None:
        super().__init__(
            parent,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.service = productivity_service
        self.event_bridge = event_bridge
        self.on_count_changed = on_count_changed
        self._cards: dict[int, ReminderItemCard] = {}

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=14, pady=(10, 4))

        ctk.CTkLabel(
            header,
            text="🔔 REMINDERS & SCHEDULE",
            font=("Segoe UI", 11, "bold"),
            text_color=OLIVER_THEME.CYAN,
            anchor="w",
        ).pack(side="left")

        self.container = ctk.CTkFrame(
            self,
            fg_color="transparent",
        )
        self.container.pack(fill="x", padx=4, pady=(0, 6))

        if self.service:
            try:
                self.service.add_dispatch_listener(self._on_reminder_dispatched)
            except Exception:
                pass
            self.refresh_reminders()

    def _on_reminder_dispatched(self, reminder: Any) -> None:
        """Called from scheduler background thread: dispatches to UI main thread via bridge."""
        if self.event_bridge:
            self.event_bridge.post(self.handle_dispatched_reminder, reminder)
        else:
            self.handle_dispatched_reminder(reminder)

    def handle_dispatched_reminder(self, reminder: Any) -> None:
        """Update or add dispatched reminder card on main thread."""
        self.refresh_reminders()

    def refresh_reminders(self) -> None:
        """Reload pending and dispatched reminders from ProductivityService."""
        if not self.service:
            if self.on_count_changed:
                self.on_count_changed(0)
            return
        try:
            reminders = self.service.list_reminders()
        except Exception:
            if self.on_count_changed:
                self.on_count_changed(0)
            return

        for child in self.container.winfo_children():
            child.destroy()
        self._cards.clear()

        active_items = [
            r for r in reminders
            if getattr(r.status, "value", str(r.status)).upper() in ("PENDING", "DISPATCHED")
        ]
        if self.on_count_changed:
            try:
                self.on_count_changed(len(active_items))
            except Exception:
                pass

        if not active_items:
            ctk.CTkLabel(
                self.container,
                text="No upcoming reminders scheduled.",
                font=("Segoe UI", 10),
                text_color=OLIVER_THEME.TEXT_MUTED,
            ).pack(pady=10)
            return

        for r in active_items[:2]:
            card = ReminderItemCard(
                self.container,
                reminder=r,
                on_acknowledge=self.acknowledge_reminder,
            )
            rem_id = getattr(r, "id", None)
            if rem_id is not None:
                self._cards[rem_id] = card

    def acknowledge_reminder(self, reminder_id: int) -> None:
        """Idempotently acknowledge a reminder via ProductivityService."""
        if self.service:
            try:
                self.service.acknowledge_reminder(reminder_id)
                self.refresh_reminders()
            except Exception:
                pass


PAGE_META: dict[str, tuple[str, str]] = {
    "dashboard": ("Dashboard", "Animated Voice Centerpiece, Live System Insights & Recent Chats"),
    "assistant": ("AI Assistant", "Multi-Turn Smart Chat, Command Console & Voice Input"),
    "conversations": ("Conversations", "Searchable Conversation History & Pagination"),
    "voice_settings": ("Voice Settings", "Offline Vosk STT & Windows SAPI5 Speech Synthesis"),
    "analytics": ("Analytics", "Real-Time Hardware Telemetry, STT & AI Turn Metrics"),
    "integrations": ("Integrations", "FastAPI, PostgreSQL, Ollama, Voice & Security Subsystems"),
    "app_settings": ("Application Settings", "Desktop Connection Mode, Model & Environment Info"),
}


class AshishApp(ctk.CTk):
    """OLIVER 3.0 Futuristic Desktop Application Shell."""

    def __init__(self, config: Optional[OliverConfig] = None) -> None:
        super().__init__()

        self.config: OliverConfig = config or get_config()
        self.settings = self.config

        self.title(self.config.cockpit_title)
        self.geometry("1420x860")
        self.minsize(1060, 680)

        self.assistant = AshishAssistant()
        self.store = ChatStore()
        self.voice_manager = VoiceManager()

        if hasattr(self.assistant, "ai_service") and hasattr(self.assistant.ai_service, "warmup"):
            self.assistant.ai_service.warmup()

        self.status_var = ctk.StringVar(value="SYSTEM ONLINE")
        self.ai_state_var = ctk.StringVar(value="READY")
        self.theme_var = ctk.StringVar(value="Cyber Violet")

        self.current_state = "READY"
        self._active_page = "dashboard"
        self._start_mono = time.monotonic()

        self._orb_job = None
        self._monitor_job = None
        self._is_destroyed = False
        self._telemetry_counter = 0
        self._telemetry_in_flight = False

        self._cpu_samples: list[float] = []
        self._ram_samples: list[float] = []
        self._ai_latency_samples: list[float] = []
        self._session_turn_count: int = 0
        self._last_stt_summary: str = "Ready (Offline Vosk)"
        self._last_conv_total: Optional[int] = None
        self._last_conv_source: str = "local"
        self._last_conv_has_more: bool = False

        self.metric_labels: dict[str, ctk.CTkLabel] = {}

        self.event_bridge = UIEventQueue()
        self.event_bridge.bind_root(self)
        self.event_bridge.start_polling()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._configure_window()
        self._build_layout()
        self._start_system_monitoring()
        self._start_orb_animation()

        if hasattr(self.voice_manager, "preload_models_async"):
            self.voice_manager.preload_models_async()
        if hasattr(self.voice_manager, "start_wake_word_listener"):
            self.voice_manager.start_wake_word_listener(self._on_wake_word_detected)

    def _on_wake_word_detected(self) -> None:
        """Dispatch opt-in wake word trigger safely onto the CustomTkinter main thread."""
        if self.__dict__.get("_is_destroyed", False):
            return
        console = getattr(self, "console_panel", None)
        bridge = getattr(self, "event_bridge", None)
        if console is not None and bridge is not None:
            bridge.post(console.start_voice_input)

    def _configure_window(self) -> None:
        self.configure(fg_color=OLIVER_THEME.BG)
        self.grid_columnconfigure(0, minsize=236, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, minsize=68, weight=0)
        self.grid_rowconfigure(1, weight=1)

    def _build_layout(self) -> None:
        self.state_label = ctk.CTkLabel(self, textvariable=self.ai_state_var)

        # 1. Fixed Left Vertical Sidebar Navigation
        self.sidebar = SidebarNavigation(
            self,
            on_navigate=self.navigate_to,
            on_account_click=self.open_account_modal,
            on_theme_change=self._on_accent_theme_changed,
        )
        self.sidebar.grid(row=0, column=0, rowspan=2, sticky="nsew")

        # 2. Top Navigation Bar
        self.top_bar = TopNavigation(
            self,
            on_notifications_click=lambda: self.navigate_to("dashboard"),
            on_profile_click=self.open_account_modal,
            on_kill_switch_click=self.toggle_kill_switch,
        )
        self.top_bar.grid(row=0, column=1, sticky="ew")
        self.kill_switch_btn = self.top_bar.kill_switch_btn

        # 3. Main Responsive Content Container (stacked screens via grid)
        self.content_area = ctk.CTkFrame(self, fg_color=OLIVER_THEME.BG, corner_radius=0)
        self.content_area.grid(row=1, column=1, sticky="nsew", padx=16, pady=14)
        self.content_area.grid_columnconfigure(0, weight=1)
        self.content_area.grid_rowconfigure(0, weight=1)

        try:
            from productivity.service import get_productivity_service
            prod_srv = get_productivity_service()
        except Exception:
            prod_srv = None

        # Instantiate ChatView early so self.console_panel is ready for all screens
        self.chat_view = ChatView(
            self.content_area,
            assistant=self.assistant,
            store=self.store,
            voice_manager=self.voice_manager,
            event_bridge=self.event_bridge,
            on_state_change=self.set_state,
            request_confirmation=self.show_confirmation_modal,
            on_kill_switch_click=self.toggle_kill_switch,
            on_account_click=self.open_account_modal,
            on_telemetry_update=self._on_console_telemetry,
            on_turn_complete=self._on_ai_turn_completed,
            on_conversations_changed=self._on_conversations_updated,
        )
        self.console_panel = self.chat_view.console_panel

        def _make_agent_monitor(parent: ctk.CTkBaseClass) -> AgentTaskMonitorCard:
            return AgentTaskMonitorCard(parent, on_cancel=self.cancel_agent_task)

        def _make_reminder_feed(parent: ctk.CTkBaseClass) -> ReminderFeedPanel:
            return ReminderFeedPanel(
                parent,
                productivity_service=prod_srv,
                event_bridge=self.event_bridge,
                on_count_changed=self.top_bar.set_reminder_count,
            )

        self.dashboard_view = DashboardView(
            self.content_area,
            user_name=self.config.user_name,
            voice_manager=self.voice_manager,
            agent_monitor_widget=_make_agent_monitor,
            reminder_feed_widget=_make_reminder_feed,
            on_activate_voice=self._activate_voice_from_ui,
            on_cancel_voice=self._cancel_voice_from_ui,
            on_open_conversation=self._open_conversation_in_assistant,
            on_new_chat=self._start_new_conversation,
            on_view_conversations=lambda: self.navigate_to("conversations"),
            on_check_status=self._trigger_manual_status_probe,
            on_open_voice_settings=lambda: self.navigate_to("voice_settings"),
            on_review_draft=self._review_voice_draft_in_assistant,
        )
        self.agent_monitor = self.dashboard_view.agent_monitor
        self.reminder_feed = self.dashboard_view.reminder_feed

        self.conversations_view = ConversationsView(
            self.content_area,
            on_open_conversation=self._open_conversation_in_assistant,
            on_new_chat=self._start_new_conversation,
            on_refresh=lambda: self.chat_view.refresh_conversations(reset_offset=True),
            on_load_more=self.chat_view.load_more_conversations,
        )
        self.voice_settings_view = VoiceSettingsView(self.content_area, voice_manager=self.voice_manager)
        self.analytics_view = AnalyticsView(self.content_area)
        self.integrations_view = IntegrationsView(
            self.content_area,
            on_account_click=self.open_account_modal,
            on_refresh_status=self._trigger_manual_status_probe,
        )
        self.app_settings_view = AppSettingsView(
            self.content_area,
            config=self.config,
            on_account_click=self.open_account_modal,
            on_open_voice_modal=self.open_voice_settings,
        )

        self._views: dict[str, ctk.CTkBaseClass] = {
            "dashboard": self.dashboard_view,
            "assistant": self.chat_view,
            "conversations": self.conversations_view,
            "voice_settings": self.voice_settings_view,
            "analytics": self.analytics_view,
            "integrations": self.integrations_view,
            "app_settings": self.app_settings_view,
        }
        self.navigate_to("dashboard")
        self._refresh_user_identity()
        self.chat_view.refresh_conversations(reset_offset=True)

    def _start_orb_animation(self) -> None:
        """Start centerpiece AnimatedVoiceRing loop cleanly."""
        dash = self.__dict__.get("dashboard_view")
        if dash is not None and hasattr(dash, "voice_widget"):
            dash.voice_widget.voice_ring.start_animation()

    def navigate_to(self, page_key: str) -> None:
        """Switch main workspace screen cleanly and synchronize sidebar & top bar."""
        if page_key not in self._views:
            page_key = "dashboard"
        self._active_page = page_key
        for key, frame in self._views.items():
            if key == page_key:
                frame.grid(row=0, column=0, sticky="nsew")
                frame.tkraise()
            else:
                frame.grid_forget()

        if hasattr(self, "sidebar"):
            self.sidebar.set_active(page_key)
        if hasattr(self, "top_bar"):
            title, subtitle = PAGE_META.get(page_key, ("OLIVER 3.0", ""))
            self.top_bar.set_page_title(title, subtitle)

        if page_key == "voice_settings" and hasattr(self, "voice_settings_view"):
            self.voice_settings_view.load_from_manager()
        elif page_key in ("conversations", "assistant"):
            self.chat_view.refresh_conversations(reset_offset=True)
        elif page_key == "dashboard":
            dash = self.__dict__.get("dashboard_view")
            if dash is not None and hasattr(dash, "_parent_canvas"):
                try:
                    self.after_idle(lambda: dash._parent_canvas.yview_moveto(0.0))
                except Exception:
                    pass

    def _activate_voice_from_ui(self) -> None:
        if hasattr(self, "dashboard_view"):
            self.dashboard_view.hide_draft_banner()
        if hasattr(self, "console_panel") and self.console_panel:
            self.console_panel.start_voice_input()

    def _cancel_voice_from_ui(self) -> None:
        if hasattr(self, "voice_manager") and hasattr(self.voice_manager, "cancel_voice_input"):
            self.voice_manager.cancel_voice_input()
        self.set_state("READY")

    def _open_conversation_in_assistant(self, conv_id: Any, title: str) -> None:
        self.navigate_to("assistant")
        self.chat_view.open_conversation(conv_id, title)

    def _start_new_conversation(self) -> None:
        self.navigate_to("assistant")
        self.chat_view.create_new_conversation()

    def _review_voice_draft_in_assistant(self) -> None:
        if hasattr(self, "dashboard_view"):
            self.dashboard_view.hide_draft_banner()
        self.navigate_to("assistant")
        try:
            self.console_panel.entry.focus_set()
        except Exception:
            pass

    def _trigger_manual_status_probe(self) -> None:
        if not self._telemetry_in_flight:
            self._telemetry_in_flight = True
            threading.Thread(target=self._run_telemetry_probe, daemon=True).start()

    def _on_accent_theme_changed(self, preset_name: str) -> None:
        self.theme_var.set(preset_name)

    def open_account_modal(self) -> None:
        """Open login/logout modal bound to existing OLIVERBackendClient."""
        bc = getattr(self.console_panel, "backend_client", None) if hasattr(self, "console_panel") else None
        LoginModal(
            self,
            backend_client=bc,
            on_success=self._on_auth_changed,
            on_logout=lambda: self._on_auth_changed(""),
        )

    def _on_auth_changed(self, _email: str) -> None:
        self._refresh_user_identity()
        self.chat_view.refresh_auth_banner()
        self.chat_view.refresh_conversations(reset_offset=True)
        self._trigger_manual_status_probe()

    def _refresh_user_identity(self) -> None:
        bc = getattr(self.console_panel, "backend_client", None) if hasattr(self, "console_panel") else None
        is_authed = bool(bc and getattr(bc.auth, "is_authenticated", False))
        email = bc.auth.user_email if is_authed and bc.auth.user_email else None

        if self.config.backend.backend_mode == "backend":
            role_txt = f"Backend: {email}" if email else "Backend (Sign in needed)"
            prof_btn_txt = email if email else "Sign In"
        else:
            role_txt = "Local Offline Mode"
            prof_btn_txt = self.config.user_name

        if hasattr(self, "sidebar"):
            self.sidebar.update_user_info(self.config.user_name, role_txt)
        if hasattr(self, "top_bar"):
            self.top_bar.set_profile_label(prof_btn_txt)

    def _on_console_telemetry(self, data: dict[str, Any]) -> None:
        """Propagate real STT telemetry and auto_send_voice=False draft notices to Dashboard/Analytics."""
        if self.__dict__.get("_is_destroyed", False):
            return
        if hasattr(self, "dashboard_view") and hasattr(self.dashboard_view, "voice_widget"):
            vw = self.dashboard_view.voice_widget
            vw.update_telemetry_display(
                transcript=data.get("transcript"),
                engine=data.get("engine"),
                confidence_text=data.get("confidence"),
                latency_text=data.get("latency"),
            )
            if data.get("draft"):
                self.dashboard_view.show_draft_banner(str(data["draft"]))

        conf = data.get("confidence") or "N/A"
        lat = data.get("latency") or "N/A"
        eng = data.get("engine") or "Vosk"
        self._last_stt_summary = f"{eng} • Conf: {conf} • {lat}"
        if hasattr(self, "analytics_view") and "stt" in self.analytics_view.cards:
            self.analytics_view.cards["stt"].update_data(
                value=lat if lat != "N/A" else "Ready",
                detail=f"{eng} • Confidence: {conf}",
                dot_color=OLIVER_THEME.SUCCESS,
            )

    def _on_ai_turn_completed(self, info: dict[str, Any]) -> None:
        """Record real measured AI latency samples into Dashboard and Analytics insights."""
        self._session_turn_count += 1
        lat_ms = info.get("latency_ms")
        if isinstance(lat_ms, (int, float)):
            self._ai_latency_samples.append(float(lat_ms))
            self._ai_latency_samples = self._ai_latency_samples[-24:]

        val_str = f"{round(lat_ms)} ms" if isinstance(lat_ms, (int, float)) else "Completed"
        detail = f"{self._session_turn_count} turn(s) • Source: {str(info.get('source', 'local')).upper()}"
        col = OLIVER_THEME.SUCCESS if info.get("status") == "VERIFIED" else OLIVER_THEME.WARNING

        if hasattr(self, "dashboard_view") and "activity" in self.dashboard_view.insights_panel.cards:
            self.dashboard_view.insights_panel.cards["activity"].update_data(
                value=val_str,
                detail=detail,
                dot_color=col,
                samples=self._ai_latency_samples,
            )
        if hasattr(self, "analytics_view") and "ai_latency" in self.analytics_view.cards:
            self.analytics_view.cards["ai_latency"].update_data(
                value=val_str,
                detail=detail,
                dot_color=col,
                samples=self._ai_latency_samples,
            )

    def _on_conversations_updated(self, items: list[dict[str, Any]], source: str) -> None:
        """Propagate real conversation list to Dashboard recent panel, Conversations view, and Insights."""
        self._last_conv_total = len(items)
        self._last_conv_source = source
        self._last_conv_has_more = bool(getattr(self.chat_view, "_has_more", False))

        if hasattr(self, "dashboard_view") and hasattr(self.dashboard_view, "recent_panel"):
            src_lbl = "Backend" if source == "backend" else "Local"
            self.dashboard_view.recent_panel.render_conversations(items, source_label=src_lbl)
        if hasattr(self, "conversations_view"):
            self.conversations_view.set_data(items, source=source, has_more=self._last_conv_has_more)

        count_text = f"{len(items)}+" if self._last_conv_has_more else f"{len(items)}"
        sub_text = "PostgreSQL backend" if source == "backend" else "Local SQLite sessions"
        if hasattr(self, "dashboard_view") and "conversations" in self.dashboard_view.insights_panel.cards:
            self.dashboard_view.insights_panel.cards["conversations"].update_data(
                value=count_text,
                detail=sub_text,
                dot_color=OLIVER_THEME.CYAN,
            )
        if hasattr(self, "analytics_view") and "conversations" in self.analytics_view.cards:
            self.analytics_view.cards["conversations"].update_data(
                value=count_text,
                detail=sub_text,
                dot_color=OLIVER_THEME.CYAN,
            )

    def cancel_agent_task(self, task_id: str) -> None:
        """Cancel active agent task and update UI."""
        from agent.executor import get_agent_task_loop
        get_agent_task_loop().cancel(task_id)
        if hasattr(self, "agent_monitor"):
            self.agent_monitor.update_progress(
                task_id=task_id,
                step=0,
                total_steps=0,
                tool_name="system",
                description="Task cancelled by user",
                status="cancelled",
            )
        if hasattr(self, "console_panel") and self.console_panel:
            self.console_panel._log_console_entry(
                f"cancel task {task_id}",
                "AGENT",
                f"Agent task '{task_id}' cancelled by user.",
                "CANCELLED",
                None,
            )

    def set_state(self, state: str) -> None:
        """Update active AI state across central VoiceAssistantWidget, top bar, and sidebar."""
        norm = (state or "READY").upper()
        self.current_state = norm
        ai_var = self.__dict__.get("ai_state_var")
        if ai_var is not None:
            ai_var.set(norm)

        dash = self.__dict__.get("dashboard_view")
        if dash is not None and hasattr(dash, "voice_widget"):
            dash.voice_widget.set_state(norm)

        color_map = {
            "IDLE": OLIVER_THEME.SUCCESS,
            "READY": OLIVER_THEME.CYAN,
            "LISTENING": OLIVER_THEME.CYAN,
            "PROCESSING": OLIVER_THEME.PURPLE,
            "EXECUTING": OLIVER_THEME.VIOLET,
            "SPEAKING": OLIVER_THEME.PINK,
            "CANCELLING": OLIVER_THEME.WARNING,
            "ERROR": OLIVER_THEME.ERROR,
            "KILLED": OLIVER_THEME.ERROR,
            "ENGAGED": OLIVER_THEME.ERROR,
            "SHUTTING_DOWN": OLIVER_THEME.TEXT_MUTED,
        }
        col = color_map.get(norm, OLIVER_THEME.CYAN)

        st_lbl = self.__dict__.get("state_label")
        if st_lbl is not None:
            try:
                st_lbl.configure(text_color=col)
            except Exception:
                pass

        sb = self.__dict__.get("sidebar")
        if sb is not None and hasattr(sb, "voice_indicator"):
            sb.voice_indicator.set_status(norm, col)
        tb = self.__dict__.get("top_bar")
        if tb is not None:
            status_text = "EMERGENCY STOP" if norm in ("KILLED", "ENGAGED") else f"VOICE {norm}"
            tb.set_system_status(status_text, col)

    def show_confirmation_modal(
        self,
        title: str = "OLIVER 3.0 Confirmation",
        message: str = "",
        on_confirm=None,
        on_cancel=None,
        confirm_text: str = "CONFIRM",
        accent_color: str = "#ff3b30",
    ) -> None:
        """Show dynamic command confirmation modal dialog."""
        ConfirmationModal(
            self,
            title=title,
            message=message,
            on_confirm=on_confirm,
            on_cancel=on_cancel,
            confirm_text=confirm_text,
            accent_color=accent_color,
        )

    def _start_system_monitoring(self) -> None:
        """Poll real uptime & psutil CPU/RAM and trigger background service telemetry every 3 seconds."""
        elapsed_s = int(max(0.0, time.monotonic() - self._start_mono))
        hh, rem = divmod(elapsed_s, 3600)
        mm, ss = divmod(rem, 60)
        uptime_str = f"{hh:02d}:{mm:02d}:{ss:02d}"

        if psutil:
            try:
                cpu = float(psutil.cpu_percent(interval=None))
                ram = float(psutil.virtual_memory().percent)
                self._cpu_samples.append(cpu)
                self._cpu_samples = self._cpu_samples[-24:]
                self._ram_samples.append(ram)
                self._ram_samples = self._ram_samples[-24:]

                if hasattr(self, "dashboard_view") and "uptime" in self.dashboard_view.insights_panel.cards:
                    self.dashboard_view.insights_panel.cards["uptime"].update_data(
                        value=uptime_str,
                        detail=f"CPU {cpu:.0f}%  •  RAM {ram:.0f}%",
                        dot_color=OLIVER_THEME.CYAN,
                        samples=self._cpu_samples,
                    )
                if hasattr(self, "analytics_view"):
                    if "cpu" in self.analytics_view.cards:
                        self.analytics_view.cards["cpu"].update_data(
                            value=f"{cpu:.0f}%",
                            detail="Live system CPU usage",
                            dot_color=OLIVER_THEME.CYAN,
                            samples=self._cpu_samples,
                        )
                    if "ram" in self.analytics_view.cards:
                        self.analytics_view.cards["ram"].update_data(
                            value=f"{ram:.0f}%",
                            detail="Live physical memory usage",
                            dot_color=OLIVER_THEME.PURPLE,
                            samples=self._ram_samples,
                        )
                    if "uptime" in self.analytics_view.cards:
                        self.analytics_view.cards["uptime"].update_data(
                            value=uptime_str,
                            detail=datetime.now().strftime("%b %d, %Y  %I:%M %p"),
                            dot_color=OLIVER_THEME.CYAN,
                        )
            except Exception:
                pass
        else:
            if hasattr(self, "dashboard_view") and "uptime" in self.dashboard_view.insights_panel.cards:
                self.dashboard_view.insights_panel.cards["uptime"].update_data(
                    value=uptime_str,
                    detail="psutil unavailable",
                    dot_color=OLIVER_THEME.TEXT_MUTED,
                )

        self._telemetry_counter += 1
        if (self._telemetry_counter == 1 or self._telemetry_counter % 3 == 0) and not self._telemetry_in_flight:
            self._telemetry_in_flight = True
            threading.Thread(target=self._run_telemetry_probe, daemon=True).start()

        if self.__dict__.get("_is_destroyed", False):
            return
        self._monitor_job = self.after(1000, self._start_system_monitoring)

    def _run_telemetry_probe(self) -> None:
        try:
            self._poll_telemetry_background()
        finally:
            self._telemetry_in_flight = False

    def _poll_telemetry_background(self) -> None:
        """Poll truthful status of Backend, Ollama, Voice, Mic, Scheduler, and Kill Switch in worker thread."""
        try:
            # 1. Ollama AI status
            ollama_status = "OFFLINE"
            ollama_detail = "Start Ollama on localhost:11434"
            ollama_color = OLIVER_THEME.ERROR
            if hasattr(self.assistant, "ai_service"):
                is_healthy, _url, model_name, _avail, err = self.assistant.ai_service.check_health()
                if is_healthy:
                    ollama_status = "READY"
                    ollama_detail = f"Model: {model_name or self.config.llm.model}"
                    ollama_color = OLIVER_THEME.SUCCESS
                elif err:
                    ollama_detail = str(err)[:46]

            # 2. Voice state & STT availability
            voice_state = "IDLE"
            voice_color = OLIVER_THEME.CYAN
            if hasattr(self.voice_manager, "current_state"):
                st = getattr(self.voice_manager.current_state, "value", str(self.voice_manager.current_state))
                voice_state = str(st).upper()
                if voice_state in ("LISTENING", "READY", "IDLE"):
                    voice_color = OLIVER_THEME.SUCCESS if voice_state != "LISTENING" else OLIVER_THEME.CYAN
                elif voice_state == "SPEAKING":
                    voice_color = OLIVER_THEME.PINK
                elif voice_state in ("ERROR", "KILLED"):
                    voice_color = OLIVER_THEME.ERROR

            vosk_ok = bool(getattr(self.voice_manager, "is_stt_available", False))
            mic_active = bool(getattr(self.voice_manager, "is_microphone_active", False))
            mic_status = "MIC: ACTIVE" if mic_active else "MIC: CLOSED"
            mic_color = OLIVER_THEME.SUCCESS if mic_active else "#64748B"

            # 3. Scheduler health
            sched_status = "OK"
            sched_color = OLIVER_THEME.SUCCESS
            try:
                from productivity.service import get_productivity_service
                prod_srv = get_productivity_service()
                if hasattr(prod_srv, "scheduler") and not prod_srv.scheduler.is_running():
                    sched_status = "PAUSED"
                    sched_color = OLIVER_THEME.WARNING
            except Exception:
                sched_status = "Unavailable"
                sched_color = "#64748B"

            # 4. Kill switch state
            from security.kill_switch import get_kill_switch
            ks_active = get_kill_switch().is_active
            ks_status = "ENGAGED" if ks_active else "STANDBY"
            ks_color = OLIVER_THEME.ERROR if ks_active else OLIVER_THEME.SUCCESS

            # 5. Central Backend Status
            cfg = self.config
            backend_detail = f"URL: {cfg.backend.backend_url}"
            if cfg.backend.backend_mode == "backend":
                try:
                    from desktop.api_client import OLIVERBackendClient
                    probe_client = OLIVERBackendClient(base_url=cfg.backend.backend_url, connect_timeout=1.5)
                    healthy, payload = probe_client.check_health()
                    probe_client.close()
                    backend_status = "ONLINE" if healthy else "OFFLINE"
                    backend_color = OLIVER_THEME.SUCCESS if healthy else OLIVER_THEME.ERROR
                    if healthy and isinstance(payload, dict):
                        backend_detail = f"DB: {payload.get('database', 'connected')} • v{payload.get('version', '3.0')}"
                except Exception:
                    backend_status = "OFFLINE"
                    backend_color = OLIVER_THEME.ERROR
            else:
                backend_status = "LOCAL"
                backend_detail = "BACKEND_MODE=local (Offline SQLite)"
                backend_color = OLIVER_THEME.TEXT_SECONDARY

            telemetry_data = {
                "BACKEND": (backend_status, backend_color, backend_detail),
                "OLLAMA": (ollama_status, ollama_color, ollama_detail),
                "VOICE": (voice_state, voice_color, f"Vosk Offline: {'Ready' if vosk_ok else 'Unavailable'} • {mic_status}"),
                "MIC PRIVACY": (mic_status, mic_color, ""),
                "SCHEDULER": (sched_status, sched_color, ""),
                "KILL SWITCH": (ks_status, ks_color, ""),
            }
            self.event_bridge.post(self._apply_telemetry_updates, telemetry_data)
        except Exception:
            pass

    def _apply_telemetry_updates(self, telemetry_data: dict[str, tuple[Any, ...]]) -> None:
        if self.__dict__.get("_is_destroyed", False):
            return

        # 1. Compatibility hook for legacy tests inspecting self.metric_labels
        for key, vals in telemetry_data.items():
            text_val, color_val = vals[0], vals[1]
            lbl = self.metric_labels.get(key)
            if lbl:
                try:
                    lbl.configure(text=text_val, text_color=color_val)
                except Exception:
                    pass

        def _unpack(key: str, default_val: str = "Unavailable") -> tuple[str, str, str]:
            entry = telemetry_data.get(key)
            if not entry:
                return (default_val, OLIVER_THEME.TEXT_MUTED, "")
            t = str(entry[0])
            c = str(entry[1])
            d = str(entry[2]) if len(entry) > 2 else ""
            return (t, c, d)

        be_val, be_col, be_det = _unpack("BACKEND")
        ol_val, ol_col, ol_det = _unpack("OLLAMA")
        vo_val, vo_col, vo_det = _unpack("VOICE")
        sc_val, sc_col, _ = _unpack("SCHEDULER")
        ks_val, ks_col, _ = _unpack("KILL SWITCH")

        # 2. Sidebar Indicators
        sb = self.__dict__.get("sidebar")
        if sb is not None:
            sb.backend_indicator.set_status(be_val, be_col)
            sb.ollama_indicator.set_status(ol_val, ol_col)
            sb.voice_indicator.set_status(vo_val, vo_col)

        # 3. Dashboard System Insights Cards
        dash = self.__dict__.get("dashboard_view")
        if dash is not None:
            cards = dash.insights_panel.cards
            if "backend" in cards:
                cards["backend"].update_data(be_val, be_det, be_col)
            if "ollama" in cards:
                cards["ollama"].update_data(ol_val, ol_det, ol_col)
            if "voice" in cards:
                cards["voice"].update_data(vo_val, vo_det, vo_col)

        # 4. Integrations View Cards
        iv = self.__dict__.get("integrations_view")
        if iv is not None:
            icards = iv.cards
            if "backend" in icards:
                icards["backend"].update_data(be_val, be_det, be_col)
            if "ollama" in icards:
                icards["ollama"].update_data(ol_val, ol_det, ol_col)
            if "vosk" in icards:
                vm = self.__dict__.get("voice_manager")
                vosk_ready = bool(getattr(vm, "is_stt_available", False)) if vm is not None else False
                icards["vosk"].update_data(
                    "READY" if vosk_ready else "UNAVAILABLE",
                    "Local offline English model",
                    OLIVER_THEME.SUCCESS if vosk_ready else OLIVER_THEME.ERROR,
                )
            if "scheduler" in icards:
                icards["scheduler"].update_data(sc_val, "Background reminder worker", sc_col)
            if "security" in icards:
                icards["security"].update_data(ks_val, "Emergency Stop & confirmation bridge", ks_col)

    def toggle_kill_switch(self) -> None:
        """Toggle emergency kill switch: immediate activation or modal-confirmed reset."""
        from security.kill_switch import get_kill_switch
        ks = get_kill_switch()
        vm = self.__dict__.get("voice_manager")
        cp = self.__dict__.get("console_panel")
        if not ks.is_active:
            ks.activate(reason="User clicked Emergency Stop in Cockpit UI")
            if vm is not None:
                vm.barge_in()
                if hasattr(vm, "cancel_voice_input"):
                    try:
                        vm.cancel_voice_input()
                    except Exception:
                        pass
            self.set_state("KILLED")
            self._update_kill_switch_ui(True)
            if cp is not None:
                cp.handle_kill_switch_activated()
        else:
            self.show_confirmation_modal(
                title="Safety Reset Confirmation",
                message="Are you sure you want to disengage the emergency kill switch and restore normal operations?",
                on_confirm=self._confirm_kill_switch_reset,
                confirm_text="RESET SWITCH",
                accent_color="#F59E0B",
            )

    def _confirm_kill_switch_reset(self) -> None:
        from security.kill_switch import get_kill_switch
        ks = get_kill_switch()
        ks.deactivate()
        self.set_state("READY")
        self._update_kill_switch_ui(False)
        cp = self.__dict__.get("console_panel")
        if cp is not None:
            cp.handle_kill_switch_deactivated()

    def _update_kill_switch_ui(self, is_active: bool) -> None:
        ks_btn = self.__dict__.get("kill_switch_btn")
        if ks_btn is None:
            return
        try:
            if is_active:
                self.kill_switch_btn.configure(
                    text="⚠️  RESET KILL SWITCH",
                    fg_color="#D97706",
                    hover_color="#B45309",
                    border_color="#F59E0B",
                    text_color="#000000",
                )
            else:
                self.kill_switch_btn.configure(
                    text="🚨  EMERGENCY STOP",
                    fg_color="#7F1D1D",
                    hover_color="#991B1B",
                    border_color="#B91C1C",
                    text_color="#FFFFFF",
                )
        except Exception:
            pass

    def open_voice_settings(self) -> None:
        VoiceSettingsWindow(self.voice_manager, config=self.config)

    def _on_close(self) -> None:
        """Safe window closure: shutdown bridge first, cancel timers, then destroy widgets."""
        self.destroy()

    def destroy(self) -> None:
        """Ensure bounded, orderly shutdown before widget hierarchy is torn down (idempotent)."""
        if self.__dict__.get("_is_destroyed", False):
            return
        self._is_destroyed = True

        shutdown_status = "UI_CLOSED"
        incomplete_reasons: list[str] = []

        # 0. Stop animated voice ring callbacks cleanly before teardown
        dash = self.__dict__.get("dashboard_view")
        if dash is not None and hasattr(dash, "voice_widget"):
            try:
                dash.voice_widget.set_state("SHUTTING_DOWN")
                dash.voice_widget.stop()
            except Exception:
                pass

        # 1. Stop accepting new events and drain pending events
        event_bridge = self.__dict__.get("event_bridge")
        if event_bridge is not None:
            try:
                event_bridge.shutdown()
            except Exception as exc:
                incomplete_reasons.append(f"event_bridge: {exc}")

        # 2. Cancel all recurring Tkinter timers immediately
        orb_job = self.__dict__.get("_orb_job")
        if orb_job is not None:
            try:
                self.after_cancel(orb_job)
            except Exception:
                pass
            self._orb_job = None

        monitor_job = self.__dict__.get("_monitor_job")
        if monitor_job is not None:
            try:
                self.after_cancel(monitor_job)
            except Exception:
                pass
            self._monitor_job = None

        # 3. Halt speech and audio capture cleanly
        voice_manager = self.__dict__.get("voice_manager")
        if voice_manager is not None:
            try:
                voice_manager.barge_in()
                if hasattr(voice_manager, "shutdown"):
                    voice_manager.shutdown()
            except Exception as exc:
                incomplete_reasons.append(f"voice_manager: {exc}")

        # 4. Stop productivity scheduler daemon with bounded timeout
        try:
            from productivity.service import get_productivity_service
            prod_srv = get_productivity_service()
            if prod_srv and hasattr(prod_srv, "shutdown"):
                prod_srv.shutdown()
        except Exception as exc:
            incomplete_reasons.append(f"scheduler: {exc}")

        # 5. Invalidate any pending confirmation tokens
        try:
            from security.confirmation import get_confirmation_manager
            get_confirmation_manager().invalidate_all(reason="Application shutdown")
        except Exception:
            pass

        # 6. Teardown widgets safely
        try:
            super().destroy()
        except Exception:
            pass

        if incomplete_reasons:
            shutdown_status = "SHUTDOWN_INCOMPLETE"
            logging.getLogger("oliver.shutdown").warning(
                "Shutdown completed with incomplete tasks: %s", "; ".join(incomplete_reasons)
            )
        self._shutdown_status = shutdown_status

    def run(self) -> None:
        self.mainloop()


# Backward-compatibility aliases
OliverApp = AshishApp
AyraApp = AshishApp
