"""Smart split-pane ChatView and rounded MessageBubble widgets for OLIVER 3.0 Desktop."""

from __future__ import annotations

import threading
import tkinter as tk
from typing import Any, Callable, Optional

import customtkinter as ctk

from ui.chat import CommandConsolePanel
from ui.theme import OLIVER_THEME, make_neon_icon


class MessageBubble(ctk.CTkFrame):
    """Rounded dark navy message card with distinct user (cyan) and assistant (purple) styling."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        role: str,
        content: str,
        timestamp: str = "",
        meta: str = "",
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.pack(fill="x", padx=8, pady=5)

        is_user = role.lower().strip() == "user"
        card_bg = OLIVER_THEME.PANEL_SECONDARY if is_user else OLIVER_THEME.PANEL
        border_col = OLIVER_THEME.BORDER_GLOW_CYAN if is_user else OLIVER_THEME.BORDER_GLOW_PURPLE
        anchor_side = "e" if is_user else "w"

        card = ctk.CTkFrame(
            self,
            fg_color=card_bg,
            corner_radius=14,
            border_width=1,
            border_color=border_col,
        )
        card.pack(anchor=anchor_side, padx=(48 if is_user else 4, 4 if is_user else 48), fill="x")

        header = ctk.CTkFrame(card, fg_color="transparent")
        header.pack(fill="x", padx=12, pady=(8, 2))

        badge_bg = OLIVER_THEME.CYAN if is_user else OLIVER_THEME.PURPLE
        badge_fg = OLIVER_THEME.BG if is_user else OLIVER_THEME.TEXT_PRIMARY
        badge_txt = "YOU" if is_user else "OLIVER AI"

        ctk.CTkLabel(
            header,
            text=badge_txt,
            font=("Segoe UI", 9, "bold"),
            text_color=badge_fg,
            fg_color=badge_bg,
            corner_radius=6,
            padx=7,
            pady=1,
        ).pack(side="left")

        if meta:
            ctk.CTkLabel(
                header,
                text=meta,
                font=("Segoe UI", 9),
                text_color=OLIVER_THEME.TEXT_SECONDARY,
            ).pack(side="left", padx=8)

        if timestamp:
            ctk.CTkLabel(
                header,
                text=timestamp,
                font=("Segoe UI", 9),
                text_color=OLIVER_THEME.TEXT_MUTED,
            ).pack(side="right")

        ctk.CTkLabel(
            card,
            text=content,
            font=("Segoe UI", 12),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
            justify="left",
            wraplength=560,
        ).pack(fill="x", padx=14, pady=(2, 10))


class ChatView(ctk.CTkFrame):
    """Split-pane futuristic Chat screen combining real conversation CRUD with CommandConsolePanel."""

    PAGE_LIMIT = 50

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        assistant: Any,
        store: Any,
        voice_manager: Any,
        event_bridge: Any,
        on_state_change: Optional[Callable[[str], None]] = None,
        request_confirmation: Optional[Callable[..., None]] = None,
        on_kill_switch_click: Optional[Callable[[], None]] = None,
        on_account_click: Optional[Callable[[], None]] = None,
        on_telemetry_update: Optional[Callable[[dict[str, Any]], None]] = None,
        on_turn_complete: Optional[Callable[[dict[str, Any]], None]] = None,
        on_conversations_changed: Optional[Callable[[list[dict[str, Any]], str], None]] = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.store = store
        self.event_bridge = event_bridge
        self.on_kill_switch_click = on_kill_switch_click
        self.on_account_click = on_account_click
        self.on_conversations_changed = on_conversations_changed

        self._conversations: list[dict[str, Any]] = []
        self._selected_id: Any = None
        self._selected_source: str = "local"
        self._offset: int = 0
        self._has_more: bool = False
        self._search_query = tk.StringVar(value="")

        self.grid_columnconfigure(0, minsize=268, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left Conversation History Panel
        self.conv_sidebar = ctk.CTkFrame(
            self,
            width=268,
            fg_color=OLIVER_THEME.SIDEBAR,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.conv_sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.conv_sidebar.grid_propagate(False)
        self.conv_sidebar.grid_columnconfigure(0, weight=1)
        self.conv_sidebar.grid_rowconfigure(3, weight=1)

        # "+ New Chat" button
        plus_icon = make_neon_icon("plus", OLIVER_THEME.TEXT_PRIMARY, size=15)
        self.new_chat_btn = ctk.CTkButton(
            self.conv_sidebar,
            text="  New Chat",
            image=plus_icon,
            compound="left",
            height=40,
            corner_radius=12,
            font=("Segoe UI", 12, "bold"),
            fg_color=OLIVER_THEME.PURPLE,
            hover_color=OLIVER_THEME.VIOLET,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            command=self.create_new_conversation,
        )
        self.new_chat_btn.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))

        # Search bar (no textvariable so CustomTkinter shows placeholder_text cleanly)
        self.search_entry = ctk.CTkEntry(
            self.conv_sidebar,
            placeholder_text="Search conversations...",
            height=34,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL,
            border_color=OLIVER_THEME.BORDER,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            placeholder_text_color=OLIVER_THEME.TEXT_SECONDARY,
            font=("Segoe UI", 11),
        )
        self.search_entry.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        self.search_entry.bind("<KeyRelease>", lambda *_a: self._render_conversation_list())

        # Header + refresh
        list_head = ctk.CTkFrame(self.conv_sidebar, fg_color="transparent")
        list_head.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 4))
        list_head.grid_columnconfigure(0, weight=1)

        self.list_source_lbl = ctk.CTkLabel(
            list_head,
            text="RECENT CONVERSATIONS",
            font=("Segoe UI", 9, "bold"),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        )
        self.list_source_lbl.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            list_head,
            text="Refresh",
            width=54,
            height=22,
            corner_radius=6,
            font=("Segoe UI", 9, "bold"),
            fg_color=OLIVER_THEME.PANEL,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            text_color=OLIVER_THEME.CYAN,
            command=lambda: self.refresh_conversations(reset_offset=True),
        ).grid(row=0, column=1, sticky="e")

        # Scrollable list
        self.conv_list = ctk.CTkScrollableFrame(self.conv_sidebar, fg_color="transparent")
        self.conv_list.grid(row=3, column=0, sticky="nsew", padx=6, pady=2)
        self.conv_list.grid_columnconfigure(0, weight=1)

        # Pagination + CRUD Footer
        foot = ctk.CTkFrame(self.conv_sidebar, fg_color="transparent")
        foot.grid(row=4, column=0, sticky="ew", padx=12, pady=(4, 12))
        foot.grid_columnconfigure((0, 1), weight=1)

        self.load_more_btn = ctk.CTkButton(
            foot,
            text="Load More",
            height=28,
            corner_radius=8,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            command=self.load_more_conversations,
        )
        self.load_more_btn.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        self.rename_btn = ctk.CTkButton(
            foot,
            text="Rename",
            height=28,
            corner_radius=8,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            command=self.rename_selected_conversation,
        )
        self.rename_btn.grid(row=1, column=0, sticky="ew", padx=(0, 4))

        self.delete_btn = ctk.CTkButton(
            foot,
            text="Delete",
            height=28,
            corner_radius=8,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.ERROR_DARK,
            hover_color="#991B1B",
            text_color="#FFFFFF",
            command=self.delete_selected_conversation,
        )
        self.delete_btn.grid(row=1, column=1, sticky="ew", padx=(4, 0))

        # Main Chat Column
        main_col = ctk.CTkFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        main_col.grid(row=0, column=1, sticky="nsew")
        main_col.grid_columnconfigure(0, weight=1)
        main_col.grid_rowconfigure(1, weight=1)

        # Assistant Identity Header
        chat_head = ctk.CTkFrame(main_col, fg_color="transparent")
        chat_head.grid(row=0, column=0, sticky="ew", padx=18, pady=(12, 6))
        chat_head.grid_columnconfigure(1, weight=1)

        bot_icon = make_neon_icon("assistant", OLIVER_THEME.CYAN, size=20)
        ctk.CTkLabel(
            chat_head,
            text="" if bot_icon else "◎",
            image=bot_icon,
            width=36,
            height=36,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
        ).grid(row=0, column=0, rowspan=2, padx=(0, 10))

        self.active_title_lbl = ctk.CTkLabel(
            chat_head,
            text="OLIVER AI Assistant",
            font=("Segoe UI", 15, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        )
        self.active_title_lbl.grid(row=0, column=1, sticky="w")

        self.active_meta_lbl = ctk.CTkLabel(
            chat_head,
            text="Multi-turn conversation & local command execution",
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        )
        self.active_meta_lbl.grid(row=1, column=1, sticky="w")

        self.auth_hint_btn = ctk.CTkButton(
            chat_head,
            text="Backend Sign In",
            height=30,
            corner_radius=8,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PURPLE,
            border_width=1,
            border_color=OLIVER_THEME.BORDER_GLOW_PURPLE,
            text_color=OLIVER_THEME.CYAN,
            command=self._handle_account_btn,
        )
        self.auth_hint_btn.grid(row=0, column=2, rowspan=2, padx=(0, 8))

        # Embedded canonical CommandConsolePanel (single source of truth for voice/chat/kill-switch)
        self.console_panel = CommandConsolePanel(
            main_col,
            assistant=assistant,
            store=store,
            voice_manager=voice_manager,
            on_state_change=on_state_change,
            request_confirmation=request_confirmation,
            event_bridge=event_bridge,
            on_telemetry_update=on_telemetry_update,
            on_turn_complete=self._handle_turn_complete,
        )
        self.console_panel.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))

        self.refresh_auth_banner()

    def _handle_account_btn(self) -> None:
        if self.on_account_click:
            self.on_account_click()

    def _handle_turn_complete(self, info: dict[str, Any]) -> None:
        """Keep conversation list fresh after each real turn and notify parent insights."""
        conv_id = info.get("conversation_id")
        if conv_id:
            self._selected_id = conv_id
        self.refresh_conversations(reset_offset=True)

    def _is_backend_authed(self) -> bool:
        bc = getattr(self.console_panel, "backend_client", None)
        cfg = getattr(self.console_panel, "config", None)
        return bool(
            cfg
            and getattr(cfg.backend, "backend_mode", "local") == "backend"
            and bc is not None
            and bc.auth.is_authenticated
        )

    def refresh_auth_banner(self) -> None:
        """Update backend session badge in header."""
        try:
            cfg = getattr(self.console_panel, "config", None)
            bc = getattr(self.console_panel, "backend_client", None)
            if cfg and cfg.backend.backend_mode == "backend":
                if bc and bc.auth.is_authenticated:
                    email = bc.auth.user_email or "Signed In"
                    self.auth_hint_btn.configure(text=email[:20], fg_color=OLIVER_THEME.SUCCESS_DARK)
                else:
                    self.auth_hint_btn.configure(text="Sign In Required", fg_color=OLIVER_THEME.WARNING_DARK)
            else:
                self.auth_hint_btn.configure(text="Local Mode", fg_color=OLIVER_THEME.PANEL_SECONDARY)
        except Exception:
            pass

    def refresh_conversations(self, reset_offset: bool = True) -> None:
        """Fetch real conversations from authenticated backend or local SQLite store off the UI thread."""
        if reset_offset:
            self._offset = 0

        def worker() -> None:
            source = "local"
            items: list[dict[str, Any]] = []
            has_more = False
            if self._is_backend_authed():
                source = "backend"
                try:
                    batch = self.console_panel.backend_client.get_conversations(
                        limit=self.PAGE_LIMIT,
                        offset=self._offset,
                    )
                    if isinstance(batch, list):
                        if reset_offset:
                            items = batch
                        else:
                            items = list(self._conversations) + batch
                        has_more = len(batch) >= self.PAGE_LIMIT
                except Exception:
                    source = "local"
            if source == "local":
                try:
                    sessions = self.store.load_all_sessions()
                    items = list(reversed(sessions))
                except Exception:
                    items = []
                has_more = False

            self.event_bridge.post(self._apply_conversations, items, source, has_more)

        threading.Thread(target=worker, daemon=True, name="OliverConvFetch").start()

    def load_more_conversations(self) -> None:
        """Load next page of backend conversations using pagination offset."""
        if not self._is_backend_authed():
            return
        self._offset += self.PAGE_LIMIT
        self.refresh_conversations(reset_offset=False)

    def _apply_conversations(self, items: list[dict[str, Any]], source: str, has_more: bool) -> None:
        self._conversations = items
        self._selected_source = source
        self._has_more = has_more
        try:
            self.list_source_lbl.configure(
                text=f"CONVERSATIONS ({'POSTGRES' if source == 'backend' else 'SQLITE'})"
            )
            self.load_more_btn.configure(state="normal" if has_more else "disabled")
        except Exception:
            pass
        self._render_conversation_list()
        if self.on_conversations_changed:
            self.on_conversations_changed(items, source)

    def _render_conversation_list(self) -> None:
        try:
            for child in self.conv_list.winfo_children():
                child.destroy()

            query = self.search_entry.get().strip().lower() if hasattr(self, "search_entry") else ""
            filtered = [
                c for c in self._conversations
                if not query or query in str(c.get("title") or "").lower()
            ]

            if not filtered:
                ctk.CTkLabel(
                    self.conv_list,
                    text="No conversations match." if query else "No conversations yet.",
                    font=("Segoe UI", 11),
                    text_color=OLIVER_THEME.TEXT_MUTED,
                ).pack(pady=24)
                return

            for conv in filtered:
                cid = conv.get("id")
                title = str(conv.get("title") or "New Conversation").strip()
                updated = str(conv.get("updated_at") or conv.get("started_at") or "")[:16].replace("T", " ")
                selected = str(cid) == str(self._selected_id) and self._selected_id is not None

                card = ctk.CTkFrame(
                    self.conv_list,
                    fg_color=OLIVER_THEME.PANEL_SECONDARY if selected else OLIVER_THEME.PANEL,
                    corner_radius=10,
                    border_width=1,
                    border_color=OLIVER_THEME.CYAN if selected else OLIVER_THEME.BORDER,
                )
                card.pack(fill="x", padx=2, pady=3)
                card.grid_columnconfigure(0, weight=1)

                ctk.CTkButton(
                    card,
                    text=title[:28],
                    anchor="w",
                    height=28,
                    fg_color="transparent",
                    hover_color=OLIVER_THEME.PANEL_HOVER,
                    text_color=OLIVER_THEME.TEXT_PRIMARY,
                    font=("Segoe UI", 11, "bold"),
                    command=lambda item=conv: self.open_conversation(item.get("id"), str(item.get("title") or "Conversation")),
                ).grid(row=0, column=0, sticky="ew", padx=4, pady=(2, 0))

                ctk.CTkLabel(
                    card,
                    text=updated or "Recent",
                    font=("Segoe UI", 9),
                    text_color=OLIVER_THEME.TEXT_SECONDARY,
                    anchor="w",
                ).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 4))
        except Exception:
            pass

    def open_conversation(self, conv_id: Any, title: str = "Conversation") -> None:
        """Select conversation and load real message history from backend or SQLite."""
        self._selected_id = conv_id
        try:
            self.active_title_lbl.configure(text=title[:48])
        except Exception:
            pass
        self._render_conversation_list()

        def worker() -> None:
            messages: list[dict[str, Any]] = []
            if isinstance(conv_id, str) and self._is_backend_authed():
                try:
                    data = self.console_panel.backend_client.get_conversation_messages(conv_id)
                    messages = list(data.get("messages", []))
                except Exception:
                    messages = []
                self.event_bridge.post(
                    self.console_panel.render_history_messages,
                    messages,
                    conv_id,
                    None,
                )
            elif isinstance(conv_id, int):
                try:
                    messages = self.store.load_messages(conv_id)
                except Exception:
                    messages = []
                self.event_bridge.post(
                    self.console_panel.render_history_messages,
                    messages,
                    None,
                    conv_id,
                )

        threading.Thread(target=worker, daemon=True, name="OliverConvMsgs").start()

    def create_new_conversation(self) -> None:
        """Create a real new conversation via backend API or local SQLite."""
        def worker() -> None:
            if self._is_backend_authed():
                try:
                    created = self.console_panel.backend_client.create_conversation(title="New Conversation")
                    cid = created.get("id")
                    title = str(created.get("title") or "New Conversation")
                    self.event_bridge.post(self.open_conversation, cid, title)
                    self.refresh_conversations(reset_offset=True)
                    return
                except Exception:
                    pass
            try:
                sid = self.store.create_session("New Chat")
                self.event_bridge.post(self.open_conversation, sid, "New Chat")
                self.refresh_conversations(reset_offset=True)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True, name="OliverConvCreate").start()

    def rename_selected_conversation(self) -> None:
        """Prompt user for a new title and update conversation via PATCH or SQLite."""
        if self._selected_id is None:
            return
        dialog = ctk.CTkInputDialog(
            text="Enter a new title for this conversation:",
            title="Rename Conversation",
        )
        new_title = (dialog.get_input() or "").strip()
        if not new_title:
            return

        cid = self._selected_id
        if isinstance(cid, str) and self._is_backend_authed():
            def worker() -> None:
                try:
                    updated = self.console_panel.backend_client.update_conversation(cid, new_title)
                    self.event_bridge.post(self.active_title_lbl.configure, text=updated.get("title", new_title))
                    self.refresh_conversations(reset_offset=True)
                except Exception:
                    pass

            threading.Thread(target=worker, daemon=True).start()

    def delete_selected_conversation(self) -> None:
        """Delete selected conversation cleanly with confirmation."""
        if self._selected_id is None:
            return
        cid = self._selected_id
        req_conf = getattr(self.console_panel, "request_confirmation", None)

        def _do_delete() -> None:
            def worker() -> None:
                if isinstance(cid, str) and self._is_backend_authed():
                    try:
                        self.console_panel.backend_client.delete_conversation(cid)
                    except Exception:
                        pass
                elif isinstance(cid, int):
                    try:
                        self.store.clear_session(cid)
                        self.store.delete_session(cid)
                    except Exception:
                        pass
                self._selected_id = None
                self.event_bridge.post(self.console_panel.clear_console)
                self.refresh_conversations(reset_offset=True)

            threading.Thread(target=worker, daemon=True).start()

        if req_conf:
            req_conf(
                title="Delete Conversation",
                message="Are you sure you want to permanently delete this conversation and its messages?",
                on_confirm=_do_delete,
                confirm_text="DELETE",
                accent_color=OLIVER_THEME.ERROR,
            )
        else:
            _do_delete()
