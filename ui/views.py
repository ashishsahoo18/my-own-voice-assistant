"""Screen views and dialogs for OLIVER 3.0 Futuristic Desktop Interface."""

from __future__ import annotations

import threading
import tkinter as tk
from typing import Any, Callable, Optional

import customtkinter as ctk

from ui.components import (
    InsightCard,
    QuickActionCard,
    RecentConversationsPanel,
    SystemInsightsPanel,
)
from ui.theme import OLIVER_THEME, make_neon_icon
from ui.voice_widget import VoiceAssistantWidget
from voice.language import VoiceLanguage


class LoginModal(ctk.CTkToplevel):
    """Modal authentication dialog wired directly to OLIVERBackendClient.login."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        backend_client: Any,
        on_success: Optional[Callable[[str], None]] = None,
        on_logout: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.on_success = on_success
        self.on_logout = on_logout

        self.title("OLIVER 3.0 — Backend Account")
        self.geometry("430x340")
        self.resizable(False, False)
        self.configure(fg_color=OLIVER_THEME.SIDEBAR)
        self.transient(parent)
        self.grab_set()

        self.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER_GLOW_PURPLE,
        )
        card.grid(row=0, column=0, sticky="nsew", padx=20, pady=20)
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="OLIVER Backend Authentication",
            font=("Segoe UI", 16, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(18, 2))

        ctk.CTkLabel(
            card,
            text="Sign in via POST /api/auth/login (JWT + Windows Credential Manager)",
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=18, pady=(0, 12))

        self.email_entry = ctk.CTkEntry(
            card,
            placeholder_text="Email address",
            height=38,
            corner_radius=10,
            fg_color=OLIVER_THEME.INPUT_BG,
            border_color=OLIVER_THEME.BORDER,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
        )
        self.email_entry.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 10))

        self.pw_entry = ctk.CTkEntry(
            card,
            placeholder_text="Password",
            show="*",
            height=38,
            corner_radius=10,
            fg_color=OLIVER_THEME.INPUT_BG,
            border_color=OLIVER_THEME.BORDER,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
        )
        self.pw_entry.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 8))
        self.pw_entry.bind("<Return>", lambda _e: self._submit())

        self.feedback_lbl = ctk.CTkLabel(
            card,
            text="",
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.WARNING,
            anchor="w",
            wraplength=350,
        )
        self.feedback_lbl.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 8))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=5, column=0, sticky="ew", padx=18, pady=(0, 18))
        btn_row.grid_columnconfigure((0, 1), weight=1)

        is_authed = bool(
            self.backend_client and getattr(self.backend_client.auth, "is_authenticated", False)
        )
        if is_authed:
            current_email = self.backend_client.auth.user_email or ""
            self.feedback_lbl.configure(
                text=f"Currently signed in as: {current_email}",
                text_color=OLIVER_THEME.SUCCESS,
            )
            ctk.CTkButton(
                btn_row,
                text="Sign Out",
                height=38,
                corner_radius=10,
                fg_color=OLIVER_THEME.ERROR_DARK,
                hover_color="#991B1B",
                font=("Segoe UI", 11, "bold"),
                command=self._do_logout,
            ).grid(row=0, column=0, sticky="ew", padx=(0, 6))

            ctk.CTkButton(
                btn_row,
                text="Close",
                height=38,
                corner_radius=10,
                fg_color=OLIVER_THEME.PANEL_SECONDARY,
                hover_color=OLIVER_THEME.PANEL_HOVER,
                command=self.destroy,
            ).grid(row=0, column=1, sticky="ew", padx=(6, 0))
        else:
            ctk.CTkButton(
                btn_row,
                text="Cancel",
                height=38,
                corner_radius=10,
                fg_color=OLIVER_THEME.PANEL_SECONDARY,
                hover_color=OLIVER_THEME.PANEL_HOVER,
                command=self.destroy,
            ).grid(row=0, column=0, sticky="ew", padx=(0, 6))

            self.submit_btn = ctk.CTkButton(
                btn_row,
                text="Sign In",
                height=38,
                corner_radius=10,
                fg_color=OLIVER_THEME.PURPLE,
                hover_color=OLIVER_THEME.VIOLET,
                font=("Segoe UI", 11, "bold"),
                command=self._submit,
            )
            self.submit_btn.grid(row=0, column=1, sticky="ew", padx=(6, 0))

    def _submit(self) -> None:
        email = self.email_entry.get().strip()
        pw = self.pw_entry.get()
        if not email or not pw or not self.backend_client:
            self.feedback_lbl.configure(text="Enter both email and password.", text_color=OLIVER_THEME.WARNING)
            return

        if hasattr(self, "submit_btn"):
            self.submit_btn.configure(state="disabled", text="Signing in...")

        def worker() -> None:
            try:
                self.backend_client.login(email, pw)
                self.after(0, lambda: self._finish_login(email))
            except Exception as exc:
                self.after(0, lambda msg=str(exc): self._fail_login(msg))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_login(self, email: str) -> None:
        if self.on_success:
            self.on_success(email)
        self.destroy()

    def _fail_login(self, msg: str) -> None:
        try:
            self.feedback_lbl.configure(text=msg, text_color=OLIVER_THEME.ERROR)
            if hasattr(self, "submit_btn"):
                self.submit_btn.configure(state="normal", text="Sign In")
        except Exception:
            pass

    def _do_logout(self) -> None:
        if self.backend_client:
            try:
                self.backend_client.logout()
            except Exception:
                pass
        if self.on_logout:
            self.on_logout()
        self.destroy()


class DashboardView(ctk.CTkScrollableFrame):
    """Main responsive dashboard combining Voice Centerpiece, Live System Insights, Recent Conversations & Quick Actions."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        user_name: str,
        voice_manager: Any,
        agent_monitor_widget: Any,
        reminder_feed_widget: Any,
        on_activate_voice: Callable[[], None],
        on_cancel_voice: Callable[[], None],
        on_open_conversation: Callable[[Any, str], None],
        on_new_chat: Callable[[], None],
        on_view_conversations: Callable[[], None],
        on_check_status: Callable[[], None],
        on_open_voice_settings: Callable[[], None],
        on_review_draft: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)

        # Greeting row + Auto-Send OFF draft indicator
        greet = ctk.CTkFrame(self, fg_color="transparent")
        greet.grid(row=0, column=0, columnspan=2, sticky="ew", padx=4, pady=(0, 6))
        greet.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            greet,
            text=f"Good day, {user_name}.",
            font=("Segoe UI", 20, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            greet,
            text="Local English Voice Pipeline • FastAPI + PostgreSQL • Local Ollama",
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        self.draft_banner = ctk.CTkButton(
            greet,
            text="Voice draft ready — Review in AI Assistant",
            height=28,
            corner_radius=10,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PURPLE,
            border_width=1,
            border_color=OLIVER_THEME.CYAN,
            text_color=OLIVER_THEME.CYAN,
            command=on_review_draft,
        )

        # Left/Center Hero: Animated Voice Assistant Widget
        self.voice_widget = VoiceAssistantWidget(
            self,
            voice_manager=voice_manager,
            on_activate_voice=on_activate_voice,
            on_cancel_voice=on_cancel_voice,
            ring_width=480,
            ring_height=180,
        )
        self.voice_widget.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))

        # Right Column: Recent Conversations + Agent Task Monitor + Reminder Feed
        right_col = ctk.CTkFrame(self, fg_color="transparent")
        right_col.grid(row=1, column=1, sticky="nsew", padx=(8, 0), pady=(0, 8))
        right_col.grid_columnconfigure(0, weight=1)

        self.recent_panel = RecentConversationsPanel(
            right_col,
            on_open_conversation=on_open_conversation,
            on_new_chat=on_new_chat,
            on_view_all=on_view_conversations,
        )
        self.recent_panel.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.agent_monitor = agent_monitor_widget(right_col)
        self.agent_monitor.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        self.reminder_feed = reminder_feed_widget(right_col)
        self.reminder_feed.grid(row=2, column=0, sticky="ew")

        # Live System Insights Panel (6 real cards)
        ctk.CTkLabel(
            self,
            text="LIVE SYSTEM INSIGHTS",
            font=("Segoe UI", 10, "bold"),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=6, pady=(2, 2))

        self.insights_panel = SystemInsightsPanel(self)
        self.insights_panel.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        # Bottom Quick Actions Row (4 functional cards)
        ctk.CTkLabel(
            self,
            text="QUICK ACTIONS",
            font=("Segoe UI", 10, "bold"),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=6, pady=(2, 2))

        qa_row = ctk.CTkFrame(self, fg_color="transparent")
        qa_row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        qa_row.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="qa_cols")

        QuickActionCard(
            qa_row,
            title="Start New Conversation",
            subtitle="Open a fresh AI chat session",
            icon_name="plus",
            accent_color=OLIVER_THEME.PURPLE,
            command=on_new_chat,
        ).grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        QuickActionCard(
            qa_row,
            title="Talk to OLIVER",
            subtitle="Activate local Vosk voice capture",
            icon_name="mic",
            accent_color=OLIVER_THEME.CYAN,
            command=on_activate_voice,
        ).grid(row=0, column=1, sticky="nsew", padx=6)

        QuickActionCard(
            qa_row,
            title="Check System Status",
            subtitle="Probe Backend, Ollama & Voice",
            icon_name="analytics",
            accent_color=OLIVER_THEME.SUCCESS,
            command=on_check_status,
        ).grid(row=0, column=2, sticky="nsew", padx=6)

        QuickActionCard(
            qa_row,
            title="Open Voice Settings",
            subtitle="Configure STT, TTS & wake word",
            icon_name="settings",
            accent_color=OLIVER_THEME.PINK,
            command=on_open_voice_settings,
        ).grid(row=0, column=3, sticky="nsew", padx=(6, 0))

    def show_draft_banner(self, text: str) -> None:
        """Display non-auto-sent voice draft indicator on Dashboard."""
        try:
            self.draft_banner.configure(text=f"Draft: \"{text[:34]}...\" — Click to Review & Send")
            self.draft_banner.grid(row=0, column=1, rowspan=2, sticky="e")
        except Exception:
            pass

    def hide_draft_banner(self) -> None:
        try:
            self.draft_banner.grid_forget()
        except Exception:
            pass


class ConversationsView(ctk.CTkFrame):
    """Dedicated searchable & paginated Conversation browser connected to PostgreSQL/SQLite."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_open_conversation: Callable[[Any, str], None],
        on_new_chat: Callable[[], None],
        on_refresh: Callable[[], None],
        on_load_more: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.on_open_conversation = on_open_conversation
        self._items: list[dict[str, Any]] = []
        self._source = "local"
        self._query_var = tk.StringVar(value="")

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        toolbar = ctk.CTkFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=14,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        toolbar.grid_columnconfigure(0, weight=1)

        search = ctk.CTkEntry(
            toolbar,
            placeholder_text="Filter conversations by title...",
            height=38,
            corner_radius=10,
            fg_color=OLIVER_THEME.INPUT_BG,
            border_color=OLIVER_THEME.BORDER,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            placeholder_text_color=OLIVER_THEME.TEXT_SECONDARY,
        )
        search.grid(row=0, column=0, sticky="ew", padx=12, pady=12)
        self.search_entry = search
        search.bind("<KeyRelease>", lambda *_a: self._render())

        self.count_lbl = ctk.CTkLabel(
            toolbar,
            text="0 conversations",
            font=("Segoe UI", 11, "bold"),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
        )
        self.count_lbl.grid(row=0, column=1, padx=8)

        ctk.CTkButton(
            toolbar,
            text="Refresh",
            width=84,
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            command=on_refresh,
        ).grid(row=0, column=2, padx=(4, 6))

        ctk.CTkButton(
            toolbar,
            text="+ New Chat",
            width=116,
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PURPLE,
            hover_color=OLIVER_THEME.VIOLET,
            font=("Segoe UI", 11, "bold"),
            command=on_new_chat,
        ).grid(row=0, column=3, padx=(0, 12))

        self.list_scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.list_scroll.grid(row=1, column=0, sticky="nsew")
        self.list_scroll.grid_columnconfigure(0, weight=1)

        self.more_btn = ctk.CTkButton(
            self,
            text="Load More Conversations",
            height=34,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            command=on_load_more,
        )
        self.more_btn.grid(row=2, column=0, sticky="ew", pady=(10, 0))

    def set_data(self, items: list[dict[str, Any]], source: str, has_more: bool = False) -> None:
        self._items = items
        self._source = source
        try:
            self.more_btn.configure(state="normal" if has_more else "disabled")
        except Exception:
            pass
        self._render()

    def _render(self) -> None:
        try:
            for child in self.list_scroll.winfo_children():
                child.destroy()

            q = self.search_entry.get().strip().lower() if hasattr(self, "search_entry") else ""
            filtered = [c for c in self._items if not q or q in str(c.get("title") or "").lower()]
            src_name = "PostgreSQL Backend" if self._source == "backend" else "Local SQLite"
            self.count_lbl.configure(text=f"{len(filtered)} conversations ({src_name})")

            if not filtered:
                ctk.CTkLabel(
                    self.list_scroll,
                    text="No conversations available.",
                    font=("Segoe UI", 12),
                    text_color=OLIVER_THEME.TEXT_SECONDARY,
                ).pack(pady=36)
                return

            for c in filtered:
                cid = c.get("id")
                title = str(c.get("title") or "Untitled Conversation")
                updated = str(c.get("updated_at") or c.get("started_at") or "")[:19].replace("T", " ")

                row = ctk.CTkFrame(
                    self.list_scroll,
                    fg_color=OLIVER_THEME.PANEL_SECONDARY,
                    corner_radius=12,
                    border_width=1,
                    border_color=OLIVER_THEME.BORDER,
                )
                row.pack(fill="x", padx=10, pady=5)
                row.grid_columnconfigure(0, weight=1)

                ctk.CTkLabel(
                    row,
                    text=title,
                    font=("Segoe UI", 13, "bold"),
                    text_color=OLIVER_THEME.TEXT_PRIMARY,
                    anchor="w",
                ).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))

                ctk.CTkLabel(
                    row,
                    text=f"ID: {cid}  •  Updated: {updated or 'Recent'}",
                    font=("Segoe UI", 10),
                    text_color=OLIVER_THEME.TEXT_SECONDARY,
                    anchor="w",
                ).grid(row=1, column=0, sticky="w", padx=14, pady=(2, 10))

                ctk.CTkButton(
                    row,
                    text="Open Chat",
                    width=96,
                    height=32,
                    corner_radius=8,
                    fg_color=OLIVER_THEME.PURPLE,
                    hover_color=OLIVER_THEME.VIOLET,
                    font=("Segoe UI", 11, "bold"),
                    command=lambda conv_id=cid, t=title: self.on_open_conversation(conv_id, t),
                ).grid(row=0, column=1, rowspan=2, padx=14)
        except Exception:
            pass


class VoiceSettingsView(ctk.CTkScrollableFrame):
    """Inline Voice Settings screen preserving VoiceManager persistence without overwriting defaults."""

    def __init__(self, parent: ctk.CTkBaseClass, voice_manager: Any) -> None:
        super().__init__(parent, fg_color="transparent")
        self.voice_manager = voice_manager
        self._voice_name_to_id: dict[str, str] = {}
        self.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="Local English Voice Pipeline Configuration",
            font=("Segoe UI", 16, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=18, pady=(16, 4))

        ctk.CTkLabel(
            card,
            text="Offline Vosk STT + Windows SAPI5 TTS (external speech fallback disabled)",
            font=("Segoe UI", 11),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=18, pady=(0, 12))

        self.voice_enabled = self._add_switch(card, 2, "Enable Voice Pipeline")
        self.auto_speaking = self._add_switch(card, 3, "Auto Speaking Responses")
        self.auto_send_voice = self._add_switch(card, 4, "Auto Send Voice Transcripts")
        self.wake_word_enabled = self._add_switch(card, 5, "Wake Word Detection (Opt-In)")

        self.language_var = ctk.StringVar(value=VoiceLanguage.get_label("en"))
        self._add_label(card, 6, "Language")
        ctk.CTkOptionMenu(
            card,
            variable=self.language_var,
            values=[lbl for _, lbl in VoiceLanguage.choices()],
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            button_color=OLIVER_THEME.PURPLE,
            button_hover_color=OLIVER_THEME.VIOLET,
        ).grid(row=6, column=1, padx=18, pady=8, sticky="ew")

        voices = self.voice_manager.get_available_voices() if hasattr(self.voice_manager, "get_available_voices") else []
        self._voice_name_to_id = {v["name"]: v["id"] for v in voices if v.get("name") and v.get("id")}
        self.voice_var = ctk.StringVar(value="Default")
        self._add_label(card, 7, "Windows SAPI5 Voice")
        ctk.CTkOptionMenu(
            card,
            variable=self.voice_var,
            values=list(self._voice_name_to_id.keys()) or ["Default"],
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            button_color=OLIVER_THEME.PURPLE,
            button_hover_color=OLIVER_THEME.VIOLET,
        ).grid(row=7, column=1, padx=18, pady=8, sticky="ew")

        self._add_label(card, 8, "Wake Word Phrase")
        self.wake_word = ctk.CTkEntry(
            card,
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.INPUT_BG,
            border_color=OLIVER_THEME.BORDER,
        )
        self.wake_word.grid(row=8, column=1, padx=18, pady=8, sticky="ew")

        self.speed_var = ctk.IntVar(value=170)
        self.speed_lbl_var = ctk.StringVar(value="170 WPM")
        self._add_label(card, 9, "Speech Speed")
        speed_box = ctk.CTkFrame(card, fg_color="transparent")
        speed_box.grid(row=9, column=1, padx=18, pady=8, sticky="ew")
        speed_box.grid_columnconfigure(0, weight=1)
        ctk.CTkSlider(
            speed_box,
            from_=80,
            to=300,
            variable=self.speed_var,
            progress_color=OLIVER_THEME.PURPLE,
            button_color=OLIVER_THEME.CYAN,
            command=lambda v: self.speed_lbl_var.set(f"{int(float(v))} WPM"),
        ).grid(row=0, column=0, sticky="ew", padx=(0, 10))
        ctk.CTkLabel(speed_box, textvariable=self.speed_lbl_var, width=64).grid(row=0, column=1)

        self.volume_var = ctk.DoubleVar(value=1.0)
        self.volume_lbl_var = ctk.StringVar(value="100%")
        self._add_label(card, 10, "Playback Volume")
        vol_box = ctk.CTkFrame(card, fg_color="transparent")
        vol_box.grid(row=10, column=1, padx=18, pady=8, sticky="ew")
        vol_box.grid_columnconfigure(0, weight=1)
        ctk.CTkSlider(
            vol_box,
            from_=0.0,
            to=1.0,
            variable=self.volume_var,
            progress_color=OLIVER_THEME.PURPLE,
            button_color=OLIVER_THEME.CYAN,
            command=lambda v: self.volume_lbl_var.set(f"{int(float(v) * 100)}%"),
        ).grid(row=0, column=0, sticky="ew", padx=(0, 10))
        ctk.CTkLabel(vol_box, textvariable=self.volume_lbl_var, width=64).grid(row=0, column=1)

        self.save_status_lbl = ctk.CTkLabel(
            card,
            text="",
            font=("Segoe UI", 11, "bold"),
            text_color=OLIVER_THEME.SUCCESS,
            anchor="w",
        )
        self.save_status_lbl.grid(row=11, column=0, sticky="w", padx=18, pady=(8, 16))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=11, column=1, sticky="e", padx=18, pady=(8, 16))
        ctk.CTkButton(
            btns,
            text="Test Voice",
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            command=lambda: self.voice_manager.speak("Hello, I am OLIVER. Voice settings are ready."),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Reload",
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            command=self.load_from_manager,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Save Voice Settings",
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PURPLE,
            hover_color=OLIVER_THEME.VIOLET,
            font=("Segoe UI", 11, "bold"),
            command=self.save_to_manager,
        ).pack(side="left")

        self.load_from_manager()

    def _add_label(self, parent: ctk.CTkBaseClass, row: int, text: str) -> None:
        ctk.CTkLabel(
            parent,
            text=text,
            font=("Segoe UI", 12, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=row, column=0, padx=18, pady=8, sticky="w")

    def _add_switch(self, parent: ctk.CTkBaseClass, row: int, text: str) -> ctk.CTkSwitch:
        self._add_label(parent, row, text)
        sw = ctk.CTkSwitch(
            parent,
            text="",
            progress_color=OLIVER_THEME.PURPLE,
            button_color=OLIVER_THEME.CYAN,
        )
        sw.grid(row=row, column=1, padx=18, pady=8, sticky="w")
        return sw

    def load_from_manager(self) -> None:
        """Load current VoiceManager persisted settings without altering them."""
        s = getattr(self.voice_manager, "settings", {})
        for sw, val in (
            (self.voice_enabled, bool(s.get("voice_enabled", True))),
            (self.auto_speaking, bool(s.get("auto_speaking", True))),
            (self.auto_send_voice, bool(s.get("auto_send_voice", True))),
            (self.wake_word_enabled, bool(s.get("wake_word_enabled", False))),
        ):
            if val:
                sw.select()
            else:
                sw.deselect()

        self.language_var.set(VoiceLanguage.get_label(str(s.get("language", "en"))))
        saved_id = s.get("voice_id")
        voice_name = next((n for n, vid in self._voice_name_to_id.items() if vid == saved_id), "Default")
        self.voice_var.set(voice_name)
        self.wake_word.delete(0, tk.END)
        self.wake_word.insert(0, str(s.get("wake_word", "hey oliver")))
        rate = int(s.get("speech_rate", 170))
        vol = float(s.get("volume", 1.0))
        self.speed_var.set(rate)
        self.speed_lbl_var.set(f"{rate} WPM")
        self.volume_var.set(vol)
        self.volume_lbl_var.set(f"{int(vol * 100)}%")

    def save_to_manager(self) -> None:
        """Persist changes cleanly through VoiceManager.save_settings."""
        lang_label = self.language_var.get()
        lang_code = next((c for c, l in VoiceLanguage.choices() if l == lang_label), "en")
        selected_voice_id = self._voice_name_to_id.get(self.voice_var.get(), "")
        self.voice_manager.save_settings(
            voice_enabled=bool(self.voice_enabled.get()),
            auto_speaking=bool(self.auto_speaking.get()),
            auto_send_voice=bool(self.auto_send_voice.get()),
            wake_word_enabled=bool(self.wake_word_enabled.get()),
            language=lang_code,
            wake_word=self.wake_word.get().strip() or "hey oliver",
            speech_rate=int(self.speed_var.get()),
            volume=float(self.volume_var.get()),
            voice_id=selected_voice_id,
        )
        self.save_status_lbl.configure(text="Voice settings saved and applied.")


class AnalyticsView(ctk.CTkScrollableFrame):
    """Live telemetry view backed exclusively by measured CPU/RAM, STT, and session turn metrics."""

    def __init__(self, parent: ctk.CTkBaseClass) -> None:
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure((0, 1), weight=1, uniform="analytics_cols")

        self.cards: dict[str, InsightCard] = {}
        defs = (
            ("cpu", "CPU Utilization (Live)", "Unavailable", "Real psutil samples", OLIVER_THEME.CYAN, True),
            ("ram", "Memory Utilization (Live)", "Unavailable", "Real psutil samples", OLIVER_THEME.PURPLE, True),
            ("ai_latency", "AI Response Latency", "No turns yet", "Measured session turns", OLIVER_THEME.PINK, True),
            ("stt", "Voice STT Performance", "N/A", "Vosk offline recognition metrics", OLIVER_THEME.SUCCESS, False),
            ("conversations", "Stored Conversations", "Unavailable", "Backend / Local SQLite total", OLIVER_THEME.CYAN, False),
            ("uptime", "Cockpit Session Uptime", "00:00:00", "Monotonic runtime elapsed", OLIVER_THEME.PURPLE, False),
        )
        for idx, (key, title, val, detail, col, spark) in enumerate(defs):
            c = InsightCard(self, title=title, initial_value=val, detail=detail, accent_color=col, with_sparkline=spark)
            c.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=6)
            self.cards[key] = c


class IntegrationsView(ctk.CTkScrollableFrame):
    """Truthful live view of Backend, Ollama, Vosk, SAPI5, Scheduler, and Security subsystems."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_account_click: Callable[[], None],
        on_refresh_status: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure((0, 1), weight=1, uniform="int_cols")

        self.cards: dict[str, InsightCard] = {}
        defs = (
            ("backend", "FastAPI Central Backend", "Checking...", "PostgreSQL 16.8 + JWT Auth", OLIVER_THEME.CYAN),
            ("ollama", "Local Ollama Inference", "Checking...", "Local HTTP provider", OLIVER_THEME.PURPLE),
            ("vosk", "Vosk Offline STT", "Checking...", "vosk-model-small-en-us-0.15", OLIVER_THEME.SUCCESS),
            ("sapi5", "Windows SAPI5 TTS", "Ready", "Dedicated STA COM synthesis worker", OLIVER_THEME.PINK),
            ("scheduler", "Productivity & SQLite", "Checking...", "Reminder scheduler & ChatStore", OLIVER_THEME.CYAN),
            ("security", "Security & Kill Switch", "STANDBY", "Emergency Stop + Confirmation Token Bridge", OLIVER_THEME.SUCCESS),
        )
        for idx, (key, title, val, detail, col) in enumerate(defs):
            c = InsightCard(self, title=title, initial_value=val, detail=detail, accent_color=col, with_sparkline=False)
            c.grid(row=idx // 2, column=idx % 2, sticky="nsew", padx=6, pady=6)
            self.cards[key] = c

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=3, column=0, columnspan=2, sticky="w", padx=6, pady=12)

        ctk.CTkButton(
            actions,
            text="Manage Backend Account",
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PURPLE,
            hover_color=OLIVER_THEME.VIOLET,
            font=("Segoe UI", 11, "bold"),
            command=on_account_click,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            actions,
            text="Probe All Services Now",
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
            command=on_refresh_status,
        ).pack(side="left")


class AppSettingsView(ctk.CTkScrollableFrame):
    """Application settings & runtime diagnostics view (read-only over .env & DB schemas)."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        config: Any,
        on_account_click: Callable[[], None],
        on_open_voice_modal: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="Application & Connection Configuration",
            font=("Segoe UI", 16, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=18, pady=(16, 10))

        rows = (
            ("Application", f"{config.app_name} (v{config.version})"),
            ("Backend Mode", str(config.backend.backend_mode).upper()),
            ("Backend URL", str(config.backend.backend_url)),
            ("Auto Local Fallback", "Enabled" if config.backend.auto_fallback_local else "Disabled"),
            ("Ollama Model", str(config.llm.model)),
            ("Offline External STT", "Disabled (Local Vosk Only)"),
            ("Desktop SQLite Path", str(config.storage.database_path)),
        )
        for idx, (label, val) in enumerate(rows, start=1):
            ctk.CTkLabel(
                card,
                text=label,
                font=("Segoe UI", 12, "bold"),
                text_color=OLIVER_THEME.TEXT_SECONDARY,
                anchor="w",
            ).grid(row=idx, column=0, sticky="w", padx=18, pady=6)
            ctk.CTkLabel(
                card,
                text=val,
                font=("Segoe UI", 12),
                text_color=OLIVER_THEME.TEXT_PRIMARY,
                anchor="w",
            ).grid(row=idx, column=1, sticky="w", padx=18, pady=6)

        bar = ctk.CTkFrame(card, fg_color="transparent")
        bar.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", padx=18, pady=(12, 18))

        ctk.CTkButton(
            bar,
            text="Backend Account Login / Logout",
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PURPLE,
            hover_color=OLIVER_THEME.VIOLET,
            font=("Segoe UI", 11, "bold"),
            command=on_account_click,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            bar,
            text="Popout Voice Settings Dialog",
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
            command=on_open_voice_modal,
        ).pack(side="left")
