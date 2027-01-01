"""Reusable futuristic UI components for OLIVER 3.0 Desktop."""

from __future__ import annotations

from typing import Any, Callable, Optional

import customtkinter as ctk

from ui.theme import OLIVER_THEME, make_neon_icon


NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("dashboard", "Dashboard", "dashboard"),
    ("assistant", "AI Assistant", "assistant"),
    ("conversations", "Conversations", "conversations"),
    ("voice_settings", "Voice Settings", "mic"),
    ("analytics", "Analytics", "analytics"),
    ("integrations", "Integrations", "integrations"),
    ("app_settings", "Application Settings", "settings"),
)


class StatusIndicator(ctk.CTkFrame):
    """Compact neon dot + label indicator for connection and voice telemetry."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        label: str,
        initial_status: str = "CHECKING",
        color: str = OLIVER_THEME.TEXT_SECONDARY,
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(1, weight=1)

        self.dot = ctk.CTkLabel(self, text="●", font=("Segoe UI", 10), text_color=color)
        self.dot.grid(row=0, column=0, padx=(0, 6))

        self.name_lbl = ctk.CTkLabel(
            self,
            text=label,
            font=("Segoe UI", 11),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        )
        self.name_lbl.grid(row=0, column=1, sticky="w")

        self.val_lbl = ctk.CTkLabel(
            self,
            text=initial_status,
            font=("Segoe UI", 10, "bold"),
            text_color=color,
            anchor="e",
        )
        self.val_lbl.grid(row=0, column=2, sticky="e")

    def set_status(self, value_text: str, color: str) -> None:
        """Update status text and indicator color cleanly."""
        try:
            self.dot.configure(text_color=color)
            self.val_lbl.configure(text=value_text, text_color=color)
        except Exception:
            pass


class SidebarNavigation(ctk.CTkFrame):
    """Fixed vertical left navigation sidebar with OLIVER branding, view tabs, and live system pills."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_navigate: Callable[[str], None],
        on_account_click: Optional[Callable[[], None]] = None,
        on_theme_change: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(
            parent,
            width=236,
            fg_color=OLIVER_THEME.SIDEBAR,
            corner_radius=0,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.grid_propagate(False)
        self.on_navigate = on_navigate
        self.on_account_click = on_account_click
        self.on_theme_change = on_theme_change
        self._active_key = "dashboard"
        self._nav_buttons: dict[str, tuple[ctk.CTkFrame, ctk.CTkFrame, ctk.CTkButton]] = {}
        self._accent_primary = OLIVER_THEME.PURPLE
        self._accent_secondary = OLIVER_THEME.CYAN

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Brand Header
        brand = ctk.CTkFrame(self, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=18, pady=(18, 12))
        brand.grid_columnconfigure(1, weight=1)

        logo_icon = make_neon_icon("logo", OLIVER_THEME.CYAN, size=28)
        logo_lbl = ctk.CTkLabel(
            brand,
            text="" if logo_icon else "◎",
            image=logo_icon,
            font=("Segoe UI", 20, "bold"),
            text_color=OLIVER_THEME.CYAN,
        )
        logo_lbl.grid(row=0, column=0, rowspan=2, padx=(0, 10))

        ctk.CTkLabel(
            brand,
            text="OLIVER 3.0",
            font=("Segoe UI", 19, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(
            brand,
            text="Futuristic AI Cockpit",
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.CYAN,
            anchor="w",
        ).grid(row=1, column=1, sticky="w")

        # Subtle Divider
        ctk.CTkFrame(self, height=1, fg_color=OLIVER_THEME.BORDER).grid(
            row=1, column=0, sticky="ew", padx=16, pady=(0, 10)
        )

        # Navigation stack
        nav_stack = ctk.CTkFrame(self, fg_color="transparent")
        nav_stack.grid(row=2, column=0, sticky="nsew", padx=12, pady=4)
        nav_stack.grid_columnconfigure(0, weight=1)

        for row_idx, (key, title, icon_name) in enumerate(NAV_ITEMS):
            wrap = ctk.CTkFrame(nav_stack, fg_color="transparent", corner_radius=12)
            wrap.grid(row=row_idx, column=0, sticky="ew", pady=3)
            wrap.grid_columnconfigure(1, weight=1)

            bar = ctk.CTkFrame(wrap, width=4, height=24, corner_radius=2, fg_color="transparent")
            bar.grid(row=0, column=0, padx=(4, 4), pady=8)

            icon = make_neon_icon(icon_name, OLIVER_THEME.TEXT_SECONDARY, size=17)
            btn = ctk.CTkButton(
                wrap,
                text=f"  {title}",
                image=icon,
                compound="left",
                anchor="w",
                height=38,
                corner_radius=10,
                fg_color="transparent",
                hover_color=OLIVER_THEME.PANEL_HOVER,
                text_color=OLIVER_THEME.TEXT_SECONDARY,
                font=("Segoe UI", 12, "bold"),
                command=lambda k=key: self.on_navigate(k),
            )
            btn.grid(row=0, column=1, sticky="ew", padx=(0, 4), pady=2)
            self._nav_buttons[key] = (wrap, bar, btn)

        # Bottom Live Status & User Block
        bottom = ctk.CTkFrame(
            self,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=14,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        bottom.grid(row=3, column=0, sticky="ew", padx=12, pady=12)
        bottom.grid_columnconfigure(0, weight=1)

        self.backend_indicator = StatusIndicator(bottom, "Backend", "LOCAL", OLIVER_THEME.TEXT_SECONDARY)
        self.backend_indicator.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 3))

        self.ollama_indicator = StatusIndicator(bottom, "Ollama", "CHECKING", OLIVER_THEME.WARNING)
        self.ollama_indicator.grid(row=1, column=0, sticky="ew", padx=12, pady=3)

        self.voice_indicator = StatusIndicator(bottom, "Voice", "READY", OLIVER_THEME.SUCCESS)
        self.voice_indicator.grid(row=2, column=0, sticky="ew", padx=12, pady=(3, 8))

        # Accent Theme Selector
        theme_row = ctk.CTkFrame(bottom, fg_color="transparent")
        theme_row.grid(row=3, column=0, sticky="ew", padx=12, pady=(2, 8))
        theme_row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            theme_row,
            text="Accent",
            font=("Segoe UI", 10, "bold"),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
        ).grid(row=0, column=0, sticky="w", padx=(0, 6))

        self.accent_var = ctk.StringVar(value="Cyber Violet")
        self.accent_menu = ctk.CTkOptionMenu(
            theme_row,
            variable=self.accent_var,
            values=list(OLIVER_THEME.ACCENT_PRESETS.keys()),
            height=26,
            corner_radius=8,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            button_color=OLIVER_THEME.PURPLE,
            button_hover_color=OLIVER_THEME.VIOLET,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            command=self._handle_accent_change,
        )
        self.accent_menu.grid(row=0, column=1, sticky="ew")

        # Divider + User Account Card
        ctk.CTkFrame(bottom, height=1, fg_color=OLIVER_THEME.BORDER).grid(
            row=4, column=0, sticky="ew", padx=10, pady=(2, 8)
        )

        user_row = ctk.CTkFrame(bottom, fg_color="transparent")
        user_row.grid(row=5, column=0, sticky="ew", padx=12, pady=(2, 12))
        user_row.grid_columnconfigure(1, weight=1)

        self.avatar_badge = ctk.CTkLabel(
            user_row,
            text="A",
            width=30,
            height=30,
            corner_radius=15,
            fg_color=OLIVER_THEME.PURPLE,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            font=("Segoe UI", 12, "bold"),
        )
        self.avatar_badge.grid(row=0, column=0, rowspan=2, padx=(0, 8))

        self.user_name_lbl = ctk.CTkLabel(
            user_row,
            text="Ashish",
            font=("Segoe UI", 12, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        )
        self.user_name_lbl.grid(row=0, column=1, sticky="w")

        self.user_role_lbl = ctk.CTkLabel(
            user_row,
            text="Local Mode",
            font=("Segoe UI", 9),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        )
        self.user_role_lbl.grid(row=1, column=1, sticky="w", pady=(0, 2))

        self.account_btn = ctk.CTkButton(
            user_row,
            text="Auth",
            width=46,
            height=24,
            corner_radius=7,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PURPLE,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
            text_color=OLIVER_THEME.CYAN,
            command=self._handle_account_click,
        )
        self.account_btn.grid(row=0, column=2, rowspan=2, sticky="e")

        self.set_active("dashboard")

    def _handle_accent_change(self, choice: str) -> None:
        primary, secondary = OLIVER_THEME.ACCENT_PRESETS.get(
            choice, (OLIVER_THEME.PURPLE, OLIVER_THEME.CYAN)
        )
        self._accent_primary = primary
        self._accent_secondary = secondary
        self.set_active(self._active_key)
        if self.on_theme_change:
            self.on_theme_change(choice)

    def _handle_account_click(self) -> None:
        if self.on_account_click:
            self.on_account_click()

    def set_active(self, key: str) -> None:
        """Highlight the selected navigation tab with purple/cyan accent."""
        self._active_key = key
        for item_key, _title, icon_name in NAV_ITEMS:
            wrap, bar, btn = self._nav_buttons[item_key]
            is_selected = item_key == key
            try:
                if is_selected:
                    wrap.configure(fg_color=OLIVER_THEME.PANEL_SECONDARY)
                    bar.configure(fg_color=self._accent_secondary)
                    icon = make_neon_icon(icon_name, OLIVER_THEME.CYAN, size=17)
                    btn.configure(
                        image=icon,
                        fg_color=OLIVER_THEME.PANEL_SECONDARY,
                        text_color=OLIVER_THEME.TEXT_PRIMARY,
                    )
                else:
                    wrap.configure(fg_color="transparent")
                    bar.configure(fg_color="transparent")
                    icon = make_neon_icon(icon_name, OLIVER_THEME.TEXT_SECONDARY, size=17)
                    btn.configure(
                        image=icon,
                        fg_color="transparent",
                        text_color=OLIVER_THEME.TEXT_SECONDARY,
                    )
            except Exception:
                pass

    def update_user_info(self, display_name: str, subtitle: str) -> None:
        """Update bottom profile summary."""
        try:
            clean = (display_name or "User").strip()
            self.user_name_lbl.configure(text=clean[:20])
            self.user_role_lbl.configure(text=subtitle[:26])
            self.avatar_badge.configure(text=clean[:1].upper() or "U")
        except Exception:
            pass


class TopNavigation(ctk.CTkFrame):
    """Premium top header bar with page title, status pill, reminder notifications, and Emergency Stop."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_notifications_click: Optional[Callable[[], None]] = None,
        on_profile_click: Optional[Callable[[], None]] = None,
        on_kill_switch_click: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(
            parent,
            height=68,
            fg_color=OLIVER_THEME.SIDEBAR,
            corner_radius=0,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.grid_propagate(False)
        self.grid_columnconfigure(1, weight=1)

        # Left: Current Screen Title
        title_box = ctk.CTkFrame(self, fg_color="transparent")
        title_box.grid(row=0, column=0, sticky="w", padx=22, pady=8)

        self.page_title_lbl = ctk.CTkLabel(
            title_box,
            text="Dashboard",
            font=("Segoe UI", 18, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        )
        self.page_title_lbl.pack(anchor="w")

        self.page_sub_lbl = ctk.CTkLabel(
            title_box,
            text="Live Overview • Local & Backend Systems",
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        )
        self.page_sub_lbl.pack(anchor="w")

        # Right: Status pill, Notifications badge, Profile button, Emergency Stop
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=2, sticky="e", padx=20, pady=10)

        self.status_pill = ctk.CTkLabel(
            right,
            text="● SYSTEM ONLINE",
            font=("Segoe UI", 10, "bold"),
            text_color=OLIVER_THEME.SUCCESS,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=12,
            padx=12,
            pady=5,
        )
        self.status_pill.pack(side="left", padx=(0, 10))

        bell_icon = make_neon_icon("bell", OLIVER_THEME.TEXT_PRIMARY, size=15)
        self.notif_btn = ctk.CTkButton(
            right,
            text="0 Reminders",
            image=bell_icon,
            compound="left",
            height=32,
            width=112,
            corner_radius=10,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            command=on_notifications_click,
        )
        self.notif_btn.pack(side="left", padx=(0, 10))

        self.profile_btn = ctk.CTkButton(
            right,
            text="Account",
            height=32,
            width=116,
            corner_radius=10,
            font=("Segoe UI", 10, "bold"),
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
            hover_color=OLIVER_THEME.PANEL_HOVER,
            border_width=1,
            border_color=OLIVER_THEME.BORDER_GLOW_PURPLE,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            command=on_profile_click,
        )
        self.profile_btn.pack(side="left", padx=(0, 10))

        self.kill_switch_btn = ctk.CTkButton(
            right,
            text="🚨  EMERGENCY STOP",
            height=34,
            corner_radius=10,
            fg_color="#7F1D1D",
            hover_color="#991B1B",
            border_width=1,
            border_color="#B91C1C",
            font=("Segoe UI", 11, "bold"),
            text_color="#FFFFFF",
            command=on_kill_switch_click,
        )
        self.kill_switch_btn.pack(side="left")

    def set_page_title(self, title: str, subtitle: str) -> None:
        try:
            self.page_title_lbl.configure(text=title)
            self.page_sub_lbl.configure(text=subtitle)
        except Exception:
            pass

    def set_reminder_count(self, count: int) -> None:
        try:
            suffix = "Reminder" if count == 1 else "Reminders"
            col = OLIVER_THEME.WARNING if count > 0 else OLIVER_THEME.TEXT_SECONDARY
            self.notif_btn.configure(text=f"{count} {suffix}", text_color=col)
        except Exception:
            pass

    def set_profile_label(self, text: str) -> None:
        try:
            self.profile_btn.configure(text=text[:18])
        except Exception:
            pass

    def set_system_status(self, text: str, color: str) -> None:
        try:
            self.status_pill.configure(text=f"● {text}", text_color=color)
        except Exception:
            pass


class SparklineCanvas(ctk.CTkCanvas):
    """Minimal telemetry sparkline plotted strictly from real measured samples."""

    def __init__(self, parent: ctk.CTkBaseClass, line_color: str = OLIVER_THEME.CYAN, height: int = 34) -> None:
        super().__init__(parent, height=height, bg=OLIVER_THEME.PANEL, highlightthickness=0)
        self.line_color = line_color
        self._samples: list[float] = []
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_samples(self, samples: list[float], line_color: Optional[str] = None) -> None:
        """Update real telemetry data points and redraw."""
        if line_color:
            self.line_color = line_color
        self._samples = [float(s) for s in samples[-24:]]
        self.redraw()

    def redraw(self) -> None:
        try:
            self.delete("all")
            w = max(80, self.winfo_width() or 180)
            h = max(24, self.winfo_height() or 34)
        except Exception:
            return

        if len(self._samples) < 2:
            self.create_line(4, h - 6, w - 4, h - 6, fill=OLIVER_THEME.BORDER, width=1, dash=(3, 3))
            return

        lo = min(self._samples)
        hi = max(self._samples)
        span = max(1e-6, hi - lo)
        pts: list[tuple[float, float]] = []
        n = len(self._samples)
        for idx, val in enumerate(self._samples):
            x = 4.0 + (idx / max(1, n - 1)) * (w - 8.0)
            norm = (val - lo) / span if hi > lo else 0.5
            y = (h - 6.0) - norm * (h - 12.0)
            pts.append((x, y))

        flat = [coord for pt in pts for coord in pt]
        self.create_line(*flat, fill=self.line_color, width=2, smooth=True)
        last_x, last_y = pts[-1]
        self.create_oval(last_x - 3, last_y - 3, last_x + 3, last_y + 3, fill=self.line_color, outline="")


class InsightCard(ctk.CTkFrame):
    """Single compact dashboard insight card backed by real status & optional sparkline."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        title: str,
        initial_value: str = "Checking...",
        detail: str = "",
        accent_color: str = OLIVER_THEME.CYAN,
        with_sparkline: bool = False,
    ) -> None:
        super().__init__(
            parent,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=14,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 2))
        head.grid_columnconfigure(1, weight=1)

        self.dot_lbl = ctk.CTkLabel(head, text="●", font=("Segoe UI", 10), text_color=accent_color)
        self.dot_lbl.grid(row=0, column=0, padx=(0, 6))

        ctk.CTkLabel(
            head,
            text=title.upper(),
            font=("Segoe UI", 9, "bold"),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        ).grid(row=0, column=1, sticky="w")

        self.value_lbl = ctk.CTkLabel(
            self,
            text=initial_value,
            font=("Segoe UI", 15, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        )
        self.value_lbl.grid(row=1, column=0, sticky="ew", padx=12, pady=1)

        self.detail_lbl = ctk.CTkLabel(
            self,
            text=detail,
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
            wraplength=260,
            justify="left",
        )
        self.detail_lbl.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 5 if not with_sparkline else 2))

        self.sparkline: Optional[SparklineCanvas] = None
        if with_sparkline:
            self.sparkline = SparklineCanvas(self, line_color=accent_color, height=18)
            self.sparkline.grid(row=3, column=0, sticky="ew", padx=10, pady=(0, 6))

    def update_data(
        self,
        value: str,
        detail: str,
        dot_color: str,
        samples: Optional[list[float]] = None,
    ) -> None:
        """Update insight metrics safely on main thread."""
        try:
            self.value_lbl.configure(text=value)
            self.detail_lbl.configure(text=detail)
            self.dot_lbl.configure(text_color=dot_color)
            if self.sparkline is not None and samples is not None:
                self.sparkline.set_samples(samples, line_color=dot_color)
        except Exception:
            pass


class SystemInsightsPanel(ctk.CTkFrame):
    """Grid of 6 Live System Insight cards backed strictly by live telemetry and database state."""

    def __init__(self, parent: ctk.CTkBaseClass) -> None:
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure((0, 1, 2), weight=1, uniform="insight_cols")

        self.cards: dict[str, InsightCard] = {}
        defs = (
            ("backend", "Backend Status", "Checking...", "FastAPI /api/health", OLIVER_THEME.CYAN, False),
            ("ollama", "Ollama AI Status", "Checking...", "Local inference engine", OLIVER_THEME.PURPLE, False),
            ("voice", "Voice Engine Status", "Ready", "Offline Vosk + SAPI5", OLIVER_THEME.SUCCESS, False),
            ("conversations", "Total Conversations", "Unavailable", "Sign in or use local sessions", OLIVER_THEME.PINK, False),
            ("activity", "Recent AI Activity", "Unavailable", "Latency trend from actual turns", OLIVER_THEME.PURPLE, True),
            ("uptime", "App Uptime & Load", "00:00:00", "CPU / RAM live telemetry", OLIVER_THEME.CYAN, True),
        )
        for idx, (key, title, val, detail, col, spark) in enumerate(defs):
            card = InsightCard(self, title=title, initial_value=val, detail=detail, accent_color=col, with_sparkline=spark)
            card.grid(row=idx // 3, column=idx % 3, sticky="nsew", padx=5, pady=5)
            self.cards[key] = card


class RecentConversationsPanel(ctk.CTkFrame):
    """Dashboard panel displaying real recent conversations with direct click-to-open navigation."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_open_conversation: Callable[[Any, str], None],
        on_new_chat: Callable[[], None],
        on_view_all: Callable[[], None],
    ) -> None:
        super().__init__(
            parent,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=16,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.on_open_conversation = on_open_conversation
        self.on_new_chat = on_new_chat
        self.on_view_all = on_view_all

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 6))
        head.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            head,
            text="RECENT CONVERSATIONS",
            font=("Segoe UI", 11, "bold"),
            text_color=OLIVER_THEME.CYAN,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            head,
            text="View All",
            width=64,
            height=24,
            corner_radius=7,
            font=("Segoe UI", 10, "bold"),
            fg_color="transparent",
            hover_color=OLIVER_THEME.PANEL_HOVER,
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            command=on_view_all,
        ).grid(row=0, column=1, sticky="e")

        self.list_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.list_frame.grid(row=1, column=0, sticky="nsew", padx=8, pady=2)
        self.list_frame.grid_columnconfigure(0, weight=1)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=14, pady=(4, 12))
        footer.grid_columnconfigure(0, weight=1)

        plus_icon = make_neon_icon("plus", OLIVER_THEME.TEXT_PRIMARY, size=14)
        ctk.CTkButton(
            footer,
            text=" New Conversation",
            image=plus_icon,
            compound="left",
            height=34,
            corner_radius=10,
            font=("Segoe UI", 11, "bold"),
            fg_color=OLIVER_THEME.PURPLE,
            hover_color=OLIVER_THEME.VIOLET,
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            command=on_new_chat,
        ).grid(row=0, column=0, sticky="ew")

    def render_conversations(self, items: list[dict[str, Any]], source_label: str = "Local") -> None:
        """Populate real conversation rows without inventing mock data."""
        try:
            for child in self.list_frame.winfo_children():
                child.destroy()

            if not items:
                ctk.CTkLabel(
                    self.list_frame,
                    text="No conversations found yet.\nStart a new chat to begin.",
                    font=("Segoe UI", 11),
                    text_color=OLIVER_THEME.TEXT_SECONDARY,
                    justify="center",
                ).pack(pady=18)
                return

            for item in items[:2]:
                conv_id = item.get("id")
                title = str(item.get("title") or "Untitled Conversation").strip()
                updated = str(item.get("updated_at") or item.get("started_at") or "")[:16].replace("T", " ")

                row_card = ctk.CTkFrame(
                    self.list_frame,
                    fg_color=OLIVER_THEME.PANEL_SECONDARY,
                    corner_radius=10,
                    border_width=1,
                    border_color=OLIVER_THEME.BORDER,
                )
                row_card.pack(fill="x", padx=4, pady=3)
                row_card.grid_columnconfigure(0, weight=1)

                btn = ctk.CTkButton(
                    row_card,
                    text=title[:32],
                    anchor="w",
                    height=30,
                    fg_color="transparent",
                    hover_color=OLIVER_THEME.PANEL_HOVER,
                    text_color=OLIVER_THEME.TEXT_PRIMARY,
                    font=("Segoe UI", 11, "bold"),
                    command=lambda cid=conv_id, t=title: self.on_open_conversation(cid, t),
                )
                btn.grid(row=0, column=0, sticky="ew", padx=6, pady=(3, 0))

                ctk.CTkLabel(
                    row_card,
                    text=f"{source_label} • {updated or 'Recent'}",
                    font=("Segoe UI", 9),
                    text_color=OLIVER_THEME.TEXT_SECONDARY,
                    anchor="w",
                ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 4))
        except Exception:
            pass


class QuickActionCard(ctk.CTkFrame):
    """Bottom dashboard quick-action card wired directly to a real application handler."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        title: str,
        subtitle: str,
        icon_name: str,
        accent_color: str,
        command: Callable[[], None],
    ) -> None:
        super().__init__(
            parent,
            fg_color=OLIVER_THEME.PANEL,
            corner_radius=14,
            border_width=1,
            border_color=OLIVER_THEME.BORDER,
        )
        self.grid_columnconfigure(1, weight=1)
        self._accent = accent_color
        self._command = command

        icon = make_neon_icon(icon_name, accent_color, size=20)
        icon_wrap = ctk.CTkLabel(
            self,
            text="" if icon else "•",
            image=icon,
            width=38,
            height=38,
            corner_radius=10,
            fg_color=OLIVER_THEME.PANEL_SECONDARY,
        )
        icon_wrap.grid(row=0, column=0, rowspan=2, padx=(12, 10), pady=12)

        title_lbl = ctk.CTkLabel(
            self,
            text=title,
            font=("Segoe UI", 12, "bold"),
            text_color=OLIVER_THEME.TEXT_PRIMARY,
            anchor="w",
        )
        title_lbl.grid(row=0, column=1, sticky="sw", padx=(0, 12), pady=(12, 0))

        sub_lbl = ctk.CTkLabel(
            self,
            text=subtitle,
            font=("Segoe UI", 10),
            text_color=OLIVER_THEME.TEXT_SECONDARY,
            anchor="w",
        )
        sub_lbl.grid(row=1, column=1, sticky="nw", padx=(0, 12), pady=(0, 12))

        for widget in (self, icon_wrap, title_lbl, sub_lbl):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e: self._command())
            widget.bind("<Enter>", lambda _e: self._on_hover(True))
            widget.bind("<Leave>", lambda _e: self._on_hover(False))

    def _on_hover(self, entering: bool) -> None:
        try:
            self.configure(
                fg_color=OLIVER_THEME.PANEL_SECONDARY if entering else OLIVER_THEME.PANEL,
                border_color=self._accent if entering else OLIVER_THEME.BORDER,
            )
        except Exception:
            pass
