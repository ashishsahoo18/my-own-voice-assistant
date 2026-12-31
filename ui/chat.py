"""Futuristic HUD Command Console Panel for OLIVER 2.0."""

from __future__ import annotations

import re
import threading
import time
import tkinter as tk
import uuid
from datetime import datetime
from typing import Callable, Optional, Any

import customtkinter as ctk

from ai.assistant import AshishAssistant
from database.chat_db import ChatStore
from ui.event_bridge import UIEventQueue
from ui.telemetry_utils import (
    format_confidence,
    format_stt_engine,
    format_stt_latency,
    get_confidence_color,
    get_status_color,
)
from voice.stt.base import TranscriptionResult
from voice.voice_manager import VoiceManager


StateCallback = Callable[[str], None]


STATUS_CONFIG = {
    "VERIFIED": {"color": "#10B981", "border": "#065F46", "label": "VERIFIED"},
    "UNVERIFIED": {"color": "#F59E0B", "border": "#78350F", "label": "UNVERIFIED"},
    "FAILED": {"color": "#EF4444", "border": "#7F1D1D", "label": "FAILED"},
    "DENIED": {"color": "#991B1B", "border": "#4C0519", "label": "DENIED"},
    "CANCELLED": {"color": "#64748B", "border": "#334155", "label": "CANCELLED"},
    "TIMEOUT": {"color": "#EA580C", "border": "#7C2D12", "label": "TIMEOUT"},
    "NEED_CONFIRM": {"color": "#D97706", "border": "#78350F", "label": "NEED CONFIRM"},
    "SUCCESS": {"color": "#10B981", "border": "#065F46", "label": "VERIFIED"},
}


class CommandConsoleEntry(ctk.CTkFrame):
    """Futuristic HUD console log entry for executed assistant commands with truthful status badges."""

    def __init__(
        self,
        parent: ctk.CTkFrame,
        timestamp: str,
        command_text: str,
        intent: str,
        action_desc: str,
        status: str = "SUCCESS",
        evidence: Optional[str] = None,
    ) -> None:
        cfg = STATUS_CONFIG.get(status.upper(), {
            "color": "#10B981" if status == "SUCCESS" else "#F59E0B",
            "border": "#065F46" if status == "SUCCESS" else "#78350F",
            "label": status.upper(),
        })

        super().__init__(
            parent,
            fg_color="#101329",
            border_width=1,
            border_color=cfg["border"],
            corner_radius=14,
        )
        self.pack(fill="x", pady=6, padx=8)

        # Header row: Timestamp + Intent Tag + Status Badge
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=12, pady=(10, 4))

        ctk.CTkLabel(
            header,
            text=f"⏱ {timestamp}",
            font=("Segoe UI", 10, "bold"),
            text_color="#5f7da8",
        ).pack(side="left")

        intent_color = "#00d2ff"
        normalized_intent = intent.upper()
        if normalized_intent in ("WINDOWS_APP", "WINDOWS_COMMAND", "WINDOWS"):
            intent_color = "#38f7a6"
        elif normalized_intent in ("YOUTUBE", "MEDIA"):
            intent_color = "#ff3b5c"
        elif normalized_intent in ("PRODUCTIVITY", "FILE_COMMAND", "FILES"):
            intent_color = "#ffb703"
        elif normalized_intent in ("COMMUNICATION", "WHATSAPP", "EMAIL"):
            intent_color = "#34d399"
        elif normalized_intent in ("AI", "LLM"):
            intent_color = "#a78bfa"

        ctk.CTkLabel(
            header,
            text=f"[{intent}]",
            font=("Segoe UI", 10, "bold"),
            text_color=intent_color,
        ).pack(side="left", padx=10)

        self.status_badge = ctk.CTkLabel(
            header,
            text=cfg["label"],
            font=("Segoe UI", 10, "bold"),
            text_color=cfg["color"],
        )
        self.status_badge.pack(side="right")

        # Command Text
        cmd_row = ctk.CTkFrame(self, fg_color="transparent")
        cmd_row.pack(fill="x", padx=12, pady=2)

        ctk.CTkLabel(
            cmd_row,
            text="COMMAND:",
            font=("Segoe UI", 10, "bold"),
            text_color="#8da5cc",
        ).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(
            cmd_row,
            text=command_text,
            font=("Segoe UI", 12, "bold"),
            text_color="#ffffff",
            anchor="w",
            wraplength=380,
            justify="left",
        ).pack(side="left", fill="x", expand=True)

        # Action / Result Text
        act_row = ctk.CTkFrame(self, fg_color="transparent")
        act_row.pack(fill="x", padx=12, pady=(2, 6 if evidence else 10))

        ctk.CTkLabel(
            act_row,
            text="ACTION:",
            font=("Segoe UI", 10, "bold"),
            text_color="#8da5cc",
        ).pack(side="left", padx=(0, 6))

        self.action_label = ctk.CTkLabel(
            act_row,
            text=action_desc,
            font=("Segoe UI", 11),
            text_color="#c8dafd",
            anchor="w",
            wraplength=380,
            justify="left",
        )
        self.action_label.pack(side="left", fill="x", expand=True)

        # Evidence display if present
        if evidence:
            ev_row = ctk.CTkFrame(self, fg_color="transparent")
            ev_row.pack(fill="x", padx=12, pady=(0, 10))

            ctk.CTkLabel(
                ev_row,
                text="EVIDENCE:",
                font=("Segoe UI", 9, "bold"),
                text_color="#64748b",
            ).pack(side="left", padx=(0, 6))

            ctk.CTkLabel(
                ev_row,
                text=str(evidence),
                font=("Segoe UI", 9),
                text_color="#94a3b8",
                anchor="w",
                wraplength=380,
                justify="left",
            ).pack(side="left", fill="x", expand=True)

    def update_action_text(self, new_text: str) -> None:
        """Update live streamed action text."""
        try:
            self.action_label.configure(text=new_text)
        except Exception:
            pass

    def update_status(self, new_status: str) -> None:
        """Update status label and border color."""
        try:
            cfg = STATUS_CONFIG.get(new_status.upper(), {
                "color": "#10B981" if new_status == "SUCCESS" else "#F59E0B",
                "border": "#065F46" if new_status == "SUCCESS" else "#78350F",
                "label": new_status.upper(),
            })
            self.status_badge.configure(text=cfg["label"], text_color=cfg["color"])
            self.configure(border_color=cfg["border"])
        except Exception:
            pass


class CommandConsolePanel(ctk.CTkFrame):
    """Futuristic Command Console Panel for OLIVER 2.0."""

    def __init__(
        self,
        master: tk.Misc,
        assistant: AshishAssistant,
        store: ChatStore,
        voice_manager: Optional[VoiceManager] = None,
        on_state_change: Optional[StateCallback] = None,
        request_confirmation: Optional[Callable] = None,
        event_bridge: Optional[UIEventQueue] = None,
        on_telemetry_update: Optional[Callable[[dict[str, Any]], None]] = None,
        on_turn_complete: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> None:
        super().__init__(
            master,
            fg_color="#080B1C",
            corner_radius=16,
            border_width=1,
            border_color="#1E2448",
        )

        self.assistant = assistant
        self.store = store
        self.voice_manager = voice_manager or VoiceManager()
        self.on_state_change = on_state_change
        self.request_confirmation = request_confirmation
        self.on_telemetry_update = on_telemetry_update
        self.on_turn_complete = on_turn_complete
        self.session_id = self.store.get_or_create_session()
        self._owns_event_bridge = event_bridge is None
        self.event_bridge = event_bridge or UIEventQueue()

        # If bridge is owned by this panel and not yet bound, bind this panel
        if self._owns_event_bridge and self.event_bridge._root is None:
            self.event_bridge.bind_root(self)
            self.event_bridge.start_polling()

        self._request_in_flight = False
        self._confirmation_in_flight = False
        self._voice_listening_in_flight = False
        self._active_stream_cancel_event: Optional[threading.Event] = None
        self.status_var = ctk.StringVar(value="READY")
        self.transcript_var = ctk.StringVar(value="Awaiting command...")

        # Live Voice Telemetry StringVars (Stage 2B)
        initial_engine = getattr(self.voice_manager, "stt_engine_name", "Vosk")
        is_avail = getattr(self.voice_manager, "is_stt_available", True)
        self.telemetry_engine_var = ctk.StringVar(value=f"STT Engine: {format_stt_engine(initial_engine)}")
        self.telemetry_status_var = ctk.StringVar(value="Status: READY" if is_avail else "Status: UNAVAILABLE")
        self.telemetry_conf_var = ctk.StringVar(value="Confidence: N/A")
        self.telemetry_latency_var = ctk.StringVar(value="STT Latency: N/A")

        # Register voice state listener for observable HUD state changes via bridge
        try:
            self.voice_manager.add_state_listener(
                lambda st, detail: self.event_bridge.post(
                    self._on_voice_state_transition, st, detail
                )
            )
        except Exception:
            pass

        # Central Backend Integration (Phase 2A)
        from core.config import get_config
        self.config = get_config()
        self.backend_client = None
        self._active_conversation_id = None
        try:
            from desktop.api_client import OLIVERBackendClient
            self.backend_client = OLIVERBackendClient(
                base_url=self.config.backend.backend_url,
                connect_timeout=self.config.backend.connect_timeout_seconds,
                read_timeout=self.config.backend.read_timeout_seconds,
            )
        except Exception:
            pass

        # Register global browser confirmation callback (Stage 2C)
        try:
            from commands.browser import set_browser_confirmation_callback
            set_browser_confirmation_callback(self._browser_url_confirmation_callback)
        except Exception:
            pass

        self._build_ui()
        self._load_history()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Console Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 10))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="COMMAND CONSOLE",
            font=("Segoe UI", 18, "bold"),
            text_color="#00d2ff",
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            header,
            textvariable=self.status_var,
            font=("Segoe UI", 11, "bold"),
            text_color="#00ff9d",
        ).grid(row=0, column=1, sticky="e")

        # Scrollable console HUD feed
        self.console_feed = ctk.CTkScrollableFrame(
            self,
            fg_color="#070817",
            corner_radius=14,
            border_width=1,
            border_color="#1E2448",
        )
        self.console_feed.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 10))
        self.console_feed.grid_columnconfigure(0, weight=1)

        # Voice Telemetry HUD & Speech Transcript Box (Stage 2B)
        self.telemetry_box = ctk.CTkFrame(
            self,
            fg_color="#101329",
            corner_radius=12,
            border_width=1,
            border_color="#1E2448",
        )
        self.telemetry_box.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 10))
        self.telemetry_box.grid_columnconfigure(0, weight=1)
        self.telemetry_box.grid_columnconfigure(1, weight=1)

        # Header strip: "VOICE TELEMETRY" and "STT Engine: Vosk"
        telemetry_header = ctk.CTkFrame(self.telemetry_box, fg_color="transparent")
        telemetry_header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=12, pady=(6, 2))
        telemetry_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            telemetry_header,
            text="VOICE TELEMETRY",
            font=("Segoe UI", 9, "bold"),
            text_color="#00d2ff",
        ).grid(row=0, column=0, sticky="w")

        self.telemetry_engine_lbl = ctk.CTkLabel(
            telemetry_header,
            textvariable=self.telemetry_engine_var,
            font=("Segoe UI", 9, "bold"),
            text_color="#36b6ff",
        )
        self.telemetry_engine_lbl.grid(row=0, column=1, sticky="e")

        # Telemetry metrics row: Status, Confidence, Latency
        metrics_row = ctk.CTkFrame(self.telemetry_box, fg_color="transparent")
        metrics_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 2))
        metrics_row.grid_columnconfigure(0, weight=1)
        metrics_row.grid_columnconfigure(1, weight=1)
        metrics_row.grid_columnconfigure(2, weight=1)

        self.telemetry_status_lbl = ctk.CTkLabel(
            metrics_row,
            textvariable=self.telemetry_status_var,
            font=("Segoe UI", 10, "bold"),
            text_color=get_status_color(self.telemetry_status_var.get()),
            anchor="w",
        )
        self.telemetry_status_lbl.grid(row=0, column=0, sticky="w")

        self.telemetry_conf_lbl = ctk.CTkLabel(
            metrics_row,
            textvariable=self.telemetry_conf_var,
            font=("Segoe UI", 10),
            text_color="#cbd5e1",
            anchor="center",
        )
        self.telemetry_conf_lbl.grid(row=0, column=1, sticky="ew")

        self.telemetry_latency_lbl = ctk.CTkLabel(
            metrics_row,
            textvariable=self.telemetry_latency_var,
            font=("Segoe UI", 10),
            text_color="#cbd5e1",
            anchor="e",
        )
        self.telemetry_latency_lbl.grid(row=0, column=2, sticky="e")

        # Speech Transcript / Last Recognition display row
        ctk.CTkLabel(
            self.telemetry_box,
            textvariable=self.transcript_var,
            font=("Segoe UI", 11),
            text_color="#ffffff",
            anchor="w",
        ).grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(2, 8))

        # Quick Commands Bar
        self._build_quick_commands_bar()

        # Command Input Bar
        self._build_input_bar()

    def _build_quick_commands_bar(self) -> None:
        """Build the row of five quick-command buttons that appear beneath the transcript box."""
        bar = ctk.CTkFrame(self, fg_color="#0b172a")
        bar.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 8))
        for col in range(5):
            bar.grid_columnconfigure(col, weight=1)

        def _make_btn(label: str, insert_text: str) -> ctk.CTkButton:
            return ctk.CTkButton(
                bar,
                text=label,
                width=0,
                font=("Segoe UI", 10, "bold"),
                fg_color="#101c33",
                hover_color="#1e2b4a",
                command=lambda: (
                    self.entry.delete(0, tk.END),
                    self.entry.insert(0, insert_text),
                    self.entry.focus_set(),
                ),
            )

        _make_btn("Note", "!note ").grid(row=0, column=0, padx=4, pady=4, sticky="ew")
        _make_btn("Remind", "!remind ").grid(row=0, column=1, padx=4, pady=4, sticky="ew")
        _make_btn("Search", "!search ").grid(row=0, column=2, padx=4, pady=4, sticky="ew")
        _make_btn("Image", "!image ").grid(row=0, column=3, padx=4, pady=4, sticky="ew")
        _make_btn("Files", "!files ").grid(row=0, column=4, padx=4, pady=4, sticky="ew")

    def _build_input_bar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 16))
        bar.grid_columnconfigure(0, weight=1)

        self.entry = ctk.CTkEntry(
            bar,
            placeholder_text="Ask OLIVER anything or enter a command...",
            height=46,
            corner_radius=12,
            fg_color="#101329",
            border_color="#2A3264",
            text_color="#F4F5FF",
            placeholder_text_color="#9298B8",
            font=("Segoe UI", 12),
        )
        self.entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.entry.bind("<Return>", self._on_entry_return)
        self._input_entry = self.entry

        self.mic_btn = ctk.CTkButton(
            bar,
            text="🎙️ MIC",
            width=82,
            height=46,
            corner_radius=12,
            fg_color="#19D8FF",
            hover_color="#5CE3FF",
            text_color="#070817",
            font=("Segoe UI", 11, "bold"),
            command=self.start_voice_input,
        )
        self.mic_btn.grid(row=0, column=1, padx=(0, 6))

        self.send_btn = ctk.CTkButton(
            bar,
            text="SEND",
            width=80,
            height=46,
            corner_radius=12,
            fg_color="#8B42F5",
            hover_color="#B44BFF",
            font=("Segoe UI", 11, "bold"),
            command=self.send_message,
        )
        self.send_btn.grid(row=0, column=2, padx=(0, 6))

        self.clear_btn = ctk.CTkButton(
            bar,
            text="CLEAR",
            width=70,
            height=46,
            corner_radius=12,
            fg_color="#151A35",
            hover_color="#1E254B",
            border_width=1,
            border_color="#2A3264",
            font=("Segoe UI", 11, "bold"),
            command=self.clear_console,
        )
        self.clear_btn.grid(row=0, column=3)

    def _on_entry_return(self, event: tk.Event) -> str:
        self.send_message()
        return "break"

    def send_message(self) -> None:
        self.execute_text_command(self.entry.get().strip())

    def execute_text_command(self, command: str) -> None:
        command = command.strip()
        if not command or self._request_in_flight:
            return

        from security.kill_switch import get_kill_switch
        if get_kill_switch().is_active:
            self._log_console_entry(
                command,
                "SECURITY",
                "Command rejected: Emergency Kill Switch is engaged.",
                "DENIED",
                None,
            )
            return

        self.entry.delete(0, tk.END)
        self.transcript_var.set(command)
        self._process_command(command)

    def _process_command(self, command: str) -> None:
        self._request_in_flight = True
        self._set_state("PROCESSING")

        threading.Thread(
            target=self._run_assistant_command,
            args=(command,),
            daemon=True,
            name="OliverAssistantCommandThread",
        ).start()

    def _execute_confirmed(self, payload: str, intent_override: str = "COMMAND") -> None:
        """Backward compatibility shim."""
        self._handle_confirmation_confirm(payload, intent_override, None, payload)

    def _cancel_confirmed(self, command: str, intent_override: str = "COMMAND", cancel_msg: str = "Command cancelled by user.") -> None:
        """Backward compatibility shim."""
        self._handle_confirmation_cancel(command, intent_override, None)

    def _run_assistant_command(self, command: str) -> None:
        try:
            self.event_bridge.post(self._set_state, "EXECUTING")

            from security.kill_switch import get_kill_switch
            if get_kill_switch().is_active:
                self.event_bridge.post(
                    self._log_console_entry,
                    command,
                    "SECURITY",
                    "Execution halted: Emergency Kill Switch is engaged.",
                    "DENIED",
                    None,
                )
                self.event_bridge.post(self._set_state, "KILLED")
                return

            # Backend Console Command Interception (Phase 2A)
            clean_cmd = command.strip()
            if self.backend_client and (clean_cmd.lower().startswith("/backend") or clean_cmd.lower().startswith("backend ")):
                parts = clean_cmd.split(maxsplit=3)
                subcmd = parts[1].lower() if len(parts) > 1 else "status"

                if subcmd == "login" and len(parts) >= 4:
                    email_arg = parts[2]
                    pwd_arg = parts[3]
                    try:
                        self.backend_client.login(email_arg, pwd_arg)
                        msg = f"Logged in successfully to OLIVER backend as {email_arg}."
                        st = "VERIFIED"
                    except Exception as exc:
                        msg = f"Backend login failed: {exc}"
                        st = "FAILED"
                    self.event_bridge.post(self._log_console_entry, command, "AUTH", msg, st, None)
                    self._speak_confirmation(msg)
                    self.event_bridge.post(self._set_state, "READY")
                    return
                elif subcmd == "logout":
                    try:
                        self.backend_client.logout()
                        msg = "Logged out from OLIVER backend. Credentials cleared."
                        st = "VERIFIED"
                    except Exception as exc:
                        msg = f"Backend logout error: {exc}"
                        st = "FAILED"
                    self.event_bridge.post(self._log_console_entry, command, "AUTH", msg, st, None)
                    self._speak_confirmation(msg)
                    self.event_bridge.post(self._set_state, "READY")
                    return
                elif subcmd == "status":
                    try:
                        healthy, data = self.backend_client.check_health()
                        user = self.backend_client.auth.user_email or "Not logged in"
                        msg = f"Backend Health: {'ONLINE' if healthy else 'OFFLINE'} | Auth User: {user} | Mode: {self.config.backend.backend_mode.upper()}"
                        st = "VERIFIED" if healthy else "FAILED"
                    except Exception as exc:
                        msg = f"Backend status check error: {exc}"
                        st = "FAILED"
                    self.event_bridge.post(self._log_console_entry, command, "SYSTEM", msg, st, None)
                    self.event_bridge.post(self._set_state, "READY")
                    return

            # Check if this command is an AI Q&A question that can stream directly
            is_ai_streamable = False
            if hasattr(self.assistant, "oliver_router") and self.assistant.oliver_router is not None:
                route_peek = self.assistant.oliver_router.route(command)
                if route_peek.matched and route_peek.tool_name == "ai.ask":
                    is_ai_streamable = True
            elif hasattr(self.assistant, "router") and hasattr(self.assistant.router, "_is_ai_question"):
                if self.assistant.router._is_ai_question(command.lower()):
                    is_ai_streamable = True

            if is_ai_streamable:
                # Check if backend mode is active and authenticated
                use_backend = (
                    self.config.backend.backend_mode == "backend"
                    and self.backend_client is not None
                    and self.backend_client.auth.is_authenticated
                )

                if use_backend:
                    from desktop.api_client.exceptions import (
                        AmbiguousTimeoutError,
                        AuthenticationError,
                        BackendConnectionError,
                    )

                    entry_ref: list[Optional[CommandConsoleEntry]] = [None]
                    def _init_backend_entry():
                        entry_ref[0] = self._log_console_entry(
                            command,
                            "AI",
                            "Connecting to OLIVER Backend...",
                            "UNVERIFIED",
                            None,
                        )
                    self.event_bridge.post(_init_backend_entry)

                    request_id = str(uuid.uuid4())
                    t0 = time.perf_counter()
                    latency_ms_val: Optional[float] = None
                    model_name = ""
                    accumulated: list[str] = []
                    spoken_idx = [0]
                    last_ui_post = [0.0]
                    stream_cancel = threading.Event()
                    self._active_stream_cancel_event = stream_cancel

                    def _flush_streaming_speech(full_text: str, final: bool = False) -> None:
                        if get_kill_switch().is_active:
                            return
                        unspoken = full_text[spoken_idx[0]:]
                        if final:
                            tail = unspoken.strip()
                            if tail:
                                self.voice_manager.speak(tail, wait=False)
                                spoken_idx[0] = len(full_text)
                            return
                        match = re.search(r"^(.*?[.!?])(?:\s+|$)", unspoken, flags=re.DOTALL)
                        if match and len(match.group(1).strip()) >= 12:
                            self.voice_manager.speak(match.group(1).strip(), wait=False)
                            spoken_idx[0] += match.end()

                    def _on_backend_token(delta: str) -> None:
                        if get_kill_switch().is_active or stream_cancel.is_set():
                            return
                        accumulated.append(delta)
                        full_text = "".join(accumulated)
                        now_m = time.perf_counter()
                        if entry_ref[0] is not None and (now_m - last_ui_post[0]) >= 0.045:
                            last_ui_post[0] = now_m
                            self.event_bridge.post(entry_ref[0].update_action_text, full_text)
                            self.event_bridge.post(self._scroll_to_bottom)
                        _flush_streaming_speech(full_text, final=False)

                    try:
                        if hasattr(self.backend_client, "chat_stream"):
                            resp = self.backend_client.chat_stream(
                                command,
                                conversation_id=self._active_conversation_id,
                                request_id=request_id,
                                on_token=_on_backend_token,
                                cancel_event=stream_cancel,
                            )
                        else:
                            resp = self.backend_client.chat(
                                command,
                                conversation_id=self._active_conversation_id,
                                request_id=request_id,
                            )
                        reply_text = resp.get("reply", "") or "".join(accumulated)
                        latency_ms_val = resp.get("latency_ms")
                        model_name = str(resp.get("model") or "")
                        returned_conv_id = resp.get("conversation_id")
                        if returned_conv_id:
                            self._active_conversation_id = returned_conv_id
                        status = "CANCELLED" if resp.get("cancelled") else "VERIFIED"
                    except BackendConnectionError:
                        if self.config.backend.auto_fallback_local:
                            reply_text = self.assistant.ai_service.ask_stream(command, on_token=_on_backend_token, cancel_event=stream_cancel)
                            latency_ms_val = round((time.perf_counter() - t0) * 1000.0, 2)
                            status = "FALLBACK_LOCAL"
                        else:
                            reply_text = "Backend server unreachable and local fallback disabled."
                            status = "FAILED"
                    except AmbiguousTimeoutError:
                        reconciled = self.backend_client.reconcile_conversation(
                            self._active_conversation_id, request_id
                        )
                        if reconciled:
                            reply_text = reconciled.get("content", "")
                            status = "VERIFIED"
                        else:
                            reply_text = "Backend processing timed out on client. Please wait or retry to reconcile."
                            status = "PENDING"
                    except AuthenticationError as auth_err:
                        reply_text = f"Authentication error: {auth_err}. Please log in via Account or `/backend login`."
                        status = "AUTH_REQUIRED"
                    except Exception as exc:
                        reply_text = f"Backend error: {exc}"
                        status = "FAILED"
                    finally:
                        if self._active_stream_cancel_event is stream_cancel:
                            self._active_stream_cancel_event = None

                    if not get_kill_switch().is_active and reply_text:
                        unspoken_tail = reply_text[spoken_idx[0]:].strip() if len(reply_text) >= spoken_idx[0] else reply_text
                        if unspoken_tail:
                            self.voice_manager.speak(unspoken_tail, wait=False)

                    if entry_ref[0] is not None:
                        self.event_bridge.post(entry_ref[0].update_action_text, reply_text)
                        self.event_bridge.post(entry_ref[0].update_status, status)
                        self.event_bridge.post(self._scroll_to_bottom)

                    if self.on_turn_complete is not None:
                        self.event_bridge.post(
                            self.on_turn_complete,
                            {
                                "source": "backend" if status == "VERIFIED" else "local",
                                "status": status,
                                "latency_ms": latency_ms_val,
                                "model": model_name,
                                "conversation_id": self._active_conversation_id,
                            },
                        )

                    self.event_bridge.post(self._set_state, "READY")
                    return

            if is_ai_streamable and hasattr(self.assistant, "ai_service") and hasattr(self.assistant.ai_service, "ask_stream"):
                t0 = time.perf_counter()
                entry_ref: list[Optional[CommandConsoleEntry]] = [None]
                def _init_ai_entry():
                    entry_ref[0] = self._log_console_entry(
                        command,
                        "AI",
                        "Thinking...",
                        "UNVERIFIED",
                        None,
                    )
                self.event_bridge.post(_init_ai_entry)

                accumulated: list[str] = []
                spoken_idx = [0]
                last_ui_post = [0.0]
                stream_cancel = threading.Event()
                self._active_stream_cancel_event = stream_cancel

                def on_token(token: str) -> None:
                    if get_kill_switch().is_active or stream_cancel.is_set():
                        return
                    accumulated.append(token)
                    full_text = "".join(accumulated)
                    now_m = time.perf_counter()
                    if entry_ref[0] is not None and (now_m - last_ui_post[0]) >= 0.045:
                        last_ui_post[0] = now_m
                        self.event_bridge.post(entry_ref[0].update_action_text, full_text)
                        self.event_bridge.post(self._scroll_to_bottom)

                    # Sentence-level streaming speech on first complete sentence boundary
                    unspoken = full_text[spoken_idx[0]:]
                    match = re.search(r"^(.*?[.!?])(?:\s+|$)", unspoken, flags=re.DOTALL)
                    if match and len(match.group(1).strip()) >= 12:
                        self.voice_manager.speak(match.group(1).strip(), wait=False)
                        spoken_idx[0] += match.end()

                try:
                    reply_text = self.assistant.ai_service.ask_stream(
                        command,
                        on_token=on_token,
                        cancel_event=stream_cancel,
                    )
                finally:
                    if self._active_stream_cancel_event is stream_cancel:
                        self._active_stream_cancel_event = None
                final_text = "".join(accumulated) or reply_text
                status = "FAILED" if ("offline" in final_text.lower() or "failed" in final_text.lower()) else "VERIFIED"
                latency_ms_val = round((time.perf_counter() - t0) * 1000.0, 2)

                try:
                    if isinstance(getattr(self, "session_id", None), int) and final_text:
                        self.store.save_message(self.session_id, "user", command)
                        self.store.save_message(self.session_id, "assistant", final_text)
                except Exception:
                    pass

                tail = final_text[spoken_idx[0]:].strip()
                if tail and not get_kill_switch().is_active:
                    self.voice_manager.speak(tail, wait=False)

                if entry_ref[0] is not None:
                    self.event_bridge.post(entry_ref[0].update_action_text, final_text)
                    self.event_bridge.post(entry_ref[0].update_status, status)
                    self.event_bridge.post(self._scroll_to_bottom)

                if self.on_turn_complete is not None:
                    self.event_bridge.post(
                        self.on_turn_complete,
                        {
                            "source": "local",
                            "status": status,
                            "latency_ms": latency_ms_val,
                            "model": getattr(self.assistant.ai_service, "configured_model", ""),
                            "session_id": getattr(self, "session_id", None),
                        },
                    )

                self.event_bridge.post(self._set_state, "READY")
                return

            if hasattr(self.assistant, "handle_result"):
                res = self.assistant.handle_result(command)
            else:
                reply = self.assistant.handle(command)
                from skills.base import ToolResult
                res = ToolResult(status="UNVERIFIED", message=reply)

            intent = getattr(self.assistant, "intent_type", "COMMAND")

            # Check if action requires explicit confirmation
            if getattr(res, "status", "") == "NEED_CONFIRM":
                token = res.data.get("token") if res.data else None
                preview = res.message
                payload = {
                    "token": token,
                    "tool_name": res.data.get("tool_name", "") if res.data else "",
                    "arguments": res.data.get("arguments", {}) if res.data else {},
                    "command": command,
                    "summary": preview,
                }
                if res.data and "payload" in res.data:
                    payload["payload"] = res.data["payload"]

                self.event_bridge.post(
                    self._log_console_entry,
                    command,
                    intent,
                    f"Awaiting confirmation: {preview}",
                    "NEED_CONFIRM",
                    None,
                )
                self.event_bridge.post(self._set_state, "SPEAKING")
                self.voice_manager.speak(f"Confirmation required. {preview}")

                self.event_bridge.post(
                    self._show_confirmation_dialog,
                    command,
                    intent,
                    preview,
                    token,
                    payload,
                )
                return

            status = getattr(res, "status", "UNVERIFIED")
            msg = getattr(res, "message", str(res))
            evidence_val = getattr(res, "evidence", None)
            if not evidence_val and getattr(res, "data", None):
                evidence_val = res.data.get("evidence")
            evidence_str = str(evidence_val) if evidence_val else None

            self.event_bridge.post(
                self._log_console_entry,
                command,
                intent,
                msg,
                status,
                evidence_str,
            )
            self._speak_confirmation(msg)
            self.event_bridge.post(self._set_state, "READY")
        except Exception as exc:
            print("OLIVER 2.0 EXECUTION ERROR:", repr(exc))
            self.event_bridge.post(
                self._log_console_entry,
                command,
                "ERROR",
                f"Execution error: {exc}",
                "FAILED",
                None,
            )
            self.event_bridge.post(self._set_state, "ERROR")
        finally:
            self._request_in_flight = False

    def _show_confirmation_dialog(
        self,
        command: str,
        intent: str,
        preview: str,
        token: Optional[str],
        payload: Any,
    ) -> None:
        """Present confirmation modal dialog on Tkinter main thread."""
        if not self.request_confirmation:
            self._log_console_entry(
                command,
                intent,
                "No confirmation modal handler available. Action cancelled.",
                "CANCELLED",
                None,
            )
            self._set_state("READY")
            self._request_in_flight = False
            return

        self._confirmation_in_flight = False

        def on_confirm():
            if self._confirmation_in_flight:
                return
            self._confirmation_in_flight = True
            threading.Thread(
                target=self._handle_confirmation_confirm,
                args=(command, intent, token, payload),
                daemon=True,
            ).start()

        def on_cancel():
            if self._confirmation_in_flight:
                return
            self._confirmation_in_flight = True
            threading.Thread(
                target=self._handle_confirmation_cancel,
                args=(command, intent, token),
                daemon=True,
            ).start()

        self.request_confirmation(
            title="System Security Confirmation",
            message=preview,
            on_confirm=on_confirm,
            on_cancel=on_cancel,
            confirm_text="CONFIRM",
            accent_color="#ff3b30",
        )

    def _handle_confirmation_confirm(
        self,
        command: str,
        intent: str,
        token: Optional[str],
        payload: Any,
    ) -> None:
        try:
            self.event_bridge.post(self._set_state, "EXECUTING")
            if hasattr(self.assistant, "execute_confirmed_command_result"):
                res = self.assistant.execute_confirmed_command_result(payload, confirmation_token=token)
            else:
                raw_res = self.assistant.execute_confirmed_command(str(payload))
                from skills.base import ToolResult
                res = ToolResult(status="UNVERIFIED", message=raw_res)

            status = getattr(res, "status", "UNVERIFIED")
            msg = getattr(res, "message", str(res))
            evidence_val = getattr(res, "evidence", None)
            if not evidence_val and getattr(res, "data", None):
                evidence_val = res.data.get("evidence")
            evidence_str = str(evidence_val) if evidence_val else None

            self.event_bridge.post(
                self._log_console_entry,
                command,
                intent,
                msg,
                status,
                evidence_str,
            )
            self._speak_confirmation(msg)
            self.event_bridge.post(self._set_state, "READY")
        except Exception as exc:
            self.event_bridge.post(
                self._log_console_entry,
                command,
                intent,
                f"Confirmation execution failed: {exc}",
                "FAILED",
                None,
            )
            self.event_bridge.post(self._set_state, "ERROR")
        finally:
            self._confirmation_in_flight = False
            self._request_in_flight = False

    def _handle_confirmation_cancel(
        self,
        command: str,
        intent: str,
        token: Optional[str],
    ) -> None:
        try:
            if token:
                from security.confirmation import get_confirmation_manager
                get_confirmation_manager().invalidate_token(token, reason="User cancelled in UI")

            cancel_msg = "Action cancelled by user."
            self.event_bridge.post(
                self._log_console_entry,
                command,
                intent,
                cancel_msg,
                "CANCELLED",
                None,
            )
            self._speak_confirmation(cancel_msg)
            self.event_bridge.post(self._set_state, "READY")
        finally:
            self._confirmation_in_flight = False
            self._request_in_flight = False

    def _browser_url_confirmation_callback(self, url: str, display_host: str) -> bool:
        """Thread-safe URL confirmation handler called from background assistant thread (Stage 2C)."""
        result_event = threading.Event()
        user_confirmed = [False]

        def on_confirm():
            user_confirmed[0] = True
            result_event.set()

        def on_cancel():
            user_confirmed[0] = False
            result_event.set()

        self.event_bridge.post(
            self._show_browser_url_confirmation_dialog,
            url,
            display_host,
            on_confirm,
            on_cancel,
        )

        # Wait with 60s timeout; defaults to False (fail safe) on timeout
        result_event.wait(timeout=60.0)
        return user_confirmed[0]

    def _show_browser_url_confirmation_dialog(
        self,
        url: str,
        display_host: str,
        on_confirm,
        on_cancel,
    ) -> None:
        """Display website open confirmation dialog strictly on Tkinter main thread (Stage 2C)."""
        if not self.request_confirmation:
            on_cancel()
            return

        if hasattr(self, "voice_manager") and self.voice_manager:
            try:
                self.voice_manager.speak(f"Confirmation required to open {display_host}.")
            except Exception:
                pass

        self.request_confirmation(
            title="Website Navigation Confirmation",
            message=(
                f"OLIVER received a request to navigate to an external website:\n\n"
                f"Host: {display_host}\n"
                f"URL: {url}\n\n"
                f"Do you want to open this website in Mozilla Firefox?"
            ),
            on_confirm=on_confirm,
            on_cancel=on_cancel,
            confirm_text="OPEN IN FIREFOX",
            accent_color="#ff9500",
        )

    def _speak_confirmation(self, reply: str) -> None:
        self.voice_manager.speak(reply)

    def _log_console_entry(
        self,
        command: str,
        intent: str,
        action_desc: str,
        status: str = "SUCCESS",
        evidence: Optional[str] = None,
    ) -> CommandConsoleEntry:
        now_str = datetime.now().strftime("%I:%M:%S %p")
        entry = CommandConsoleEntry(
            self.console_feed,
            now_str,
            command,
            intent,
            action_desc,
            status,
            evidence=evidence,
        )
        self._scroll_to_bottom()
        return entry

    def start_voice_input(self) -> None:
        from security.kill_switch import get_kill_switch
        if get_kill_switch().is_active:
            return

        # Safe barge-in: stop any active speech immediately
        self.voice_manager.barge_in()

        if self._request_in_flight or getattr(self, "_voice_listening_in_flight", False):
            return

        self._voice_listening_in_flight = True
        self._set_state("LISTENING")
        threading.Thread(target=self._handle_voice_input, daemon=True, name="OliverVoiceInputThread").start()

    def handle_kill_switch_activated(self) -> None:
        """Disable inputs and log emergency stop activation."""
        try:
            self.entry.configure(state="disabled")
        except Exception:
            pass
        if hasattr(self, "mic_btn"):
            try:
                self.mic_btn.configure(state="disabled")
            except Exception:
                pass
        if hasattr(self, "send_btn"):
            try:
                self.send_btn.configure(state="disabled")
            except Exception:
                pass
        if hasattr(self, "voice_manager") and hasattr(self.voice_manager, "cancel_voice_input"):
            try:
                self.voice_manager.cancel_voice_input()
            except Exception:
                pass
        cancel_ev = getattr(self, "_active_stream_cancel_event", None)
        if cancel_ev is not None:
            cancel_ev.set()
        self._voice_listening_in_flight = False
        self._request_in_flight = False
        self._set_state("KILLED")
        self._log_console_entry(
            "EMERGENCY STOP",
            "SECURITY",
            "Emergency Kill Switch engaged. All executions and speech halted.",
            "CANCELLED",
            None,
        )

    def handle_kill_switch_deactivated(self) -> None:
        """Re-enable inputs and log emergency stop reset."""
        try:
            self.entry.configure(state="normal")
        except Exception:
            pass
        if hasattr(self, "mic_btn"):
            try:
                self.mic_btn.configure(state="normal")
            except Exception:
                pass
        if hasattr(self, "send_btn"):
            try:
                self.send_btn.configure(state="normal")
            except Exception:
                pass
        self._set_state("READY")
        self._log_console_entry(
            "RESET KILL SWITCH",
            "SECURITY",
            "Emergency Kill Switch disengaged. Normal operations restored.",
            "VERIFIED",
            None,
        )

    def _on_voice_state_transition(self, st: Any, detail: Optional[str] = None) -> None:
        """Handle voice state machine updates and update live HUD telemetry."""
        state_str = st.value if hasattr(st, "value") else str(st)
        self._set_state(state_str)
        self.update_voice_telemetry(status=state_str)

    def update_voice_telemetry(
        self,
        result: Optional[TranscriptionResult] = None,
        status: Optional[str] = None,
        transcript: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Thread-safe voice telemetry update gateway; dispatches safely to main thread."""
        main_thread_id = getattr(self.event_bridge, "_main_thread_id", None)
        if main_thread_id is not None and threading.get_ident() != main_thread_id:
            self.event_bridge.post(self.update_voice_telemetry, result, status, transcript, error)
            return

        self._apply_voice_telemetry(result=result, status=status, transcript=transcript, error=error)

    def _apply_voice_telemetry(
        self,
        result: Optional[TranscriptionResult] = None,
        status: Optional[str] = None,
        transcript: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Apply voice telemetry updates directly to UI widgets on the main GUI thread."""
        if transcript is not None:
            self.transcript_var.set(transcript)

        if status is not None:
            clean_st = status.replace("Status:", "").strip().upper()
            self.telemetry_status_var.set(f"Status: {clean_st}")
            if hasattr(self, "telemetry_status_lbl"):
                try:
                    self.telemetry_status_lbl.configure(text_color=get_status_color(clean_st))
                except Exception:
                    pass

        if error:
            self.telemetry_status_var.set("Status: ERROR")
            self.telemetry_conf_var.set("Confidence: N/A")
            self.telemetry_latency_var.set("STT Latency: N/A")
            if hasattr(self, "telemetry_status_lbl"):
                try:
                    self.telemetry_status_lbl.configure(text_color=get_status_color("ERROR"))
                except Exception:
                    pass
            cb = getattr(self, "on_telemetry_update", None)
            if cb:
                try:
                    cb({
                        "status": "ERROR",
                        "transcript": transcript,
                        "confidence": "N/A",
                        "latency": "N/A",
                        "engine": "Vosk",
                    })
                except Exception:
                    pass
            return

        if result is not None:
            # 1. STT Engine
            engine_str = format_stt_engine(getattr(result, "engine", "vosk"))
            self.telemetry_engine_var.set(f"STT Engine: {engine_str}")

            # 2. Confidence
            conf_val = getattr(result, "confidence", None)
            conf_avail = getattr(result, "confidence_available", True)
            text_val = getattr(result, "text", "")
            conf_display = format_confidence(conf_val, conf_avail, text=text_val)
            self.telemetry_conf_var.set(f"Confidence: {conf_display}")
            if hasattr(self, "telemetry_conf_lbl"):
                try:
                    self.telemetry_conf_lbl.configure(text_color=get_confidence_color(conf_val, conf_avail, text=text_val))
                except Exception:
                    pass

            # 3. Latency
            lat_val = getattr(result, "latency_s", None)
            lat_display = format_stt_latency(lat_val)
            self.telemetry_latency_var.set(f"STT Latency: {lat_display}")

        cb = getattr(self, "on_telemetry_update", None)
        if cb:
            try:
                cb({
                    "status": self.telemetry_status_var.get().replace("Status:", "").strip(),
                    "transcript": transcript,
                    "engine": self.telemetry_engine_var.get().replace("STT Engine:", "").strip(),
                    "confidence": self.telemetry_conf_var.get().replace("Confidence:", "").strip(),
                    "latency": self.telemetry_latency_var.get().replace("STT Latency:", "").strip(),
                })
            except Exception:
                pass

    def _populate_voice_draft(self, text: str) -> None:
        """Place recognized transcript into input entry without auto-submitting (auto_send_voice=False)."""
        self.transcript_var.set(text)
        try:
            self.entry.delete(0, tk.END)
            self.entry.insert(0, text)
            self.entry.focus_set()
        except Exception:
            pass
        cb = getattr(self, "on_telemetry_update", None)
        if cb:
            try:
                cb({"draft": text, "transcript": text, "status": "READY"})
            except Exception:
                pass
        self._set_state("READY")

    def render_history_messages(
        self,
        messages: list[dict[str, Any]],
        conversation_id: Optional[str] = None,
        session_id: Optional[int] = None,
    ) -> None:
        """Render loaded conversation history bubbles in the feed and bind active target ID."""
        if conversation_id is not None or session_id is not None:
            self._active_conversation_id = conversation_id
            if session_id is not None:
                self.session_id = session_id
        for child in self.console_feed.winfo_children():
            child.destroy()

        from ui.smart_chat import MessageBubble

        if not messages:
            ctk.CTkLabel(
                self.console_feed,
                text="Start a conversation with OLIVER — type below or click MIC.",
                font=("Segoe UI", 12),
                text_color="#9298B8",
            ).pack(pady=36)
            return

        for msg in messages:
            role = str(msg.get("role") or "assistant").lower()
            content = str(msg.get("content") or "")
            created = str(msg.get("created_at") or "")
            ts = created[:16].replace("T", " ") if created else ""
            MessageBubble(self.console_feed, role=role, content=content, timestamp=ts)
        self._scroll_to_bottom()

    def _handle_voice_input(self) -> None:
        import inspect
        from security.kill_switch import get_kill_switch

        try:
            self.update_voice_telemetry(
                status="LISTENING",
                transcript="Listening through microphone...",
            )

            def on_status(st: str) -> None:
                if st.lower() == "listening":
                    self.update_voice_telemetry(
                        status="LISTENING",
                        transcript="Listening through microphone...",
                    )
                    self.event_bridge.post(self._set_state, "LISTENING")
                elif st.lower() == "processing":
                    self.update_voice_telemetry(
                        status="PROCESSING",
                        transcript="Processing recognized speech...",
                    )
                    self.event_bridge.post(self._set_state, "PROCESSING")

            def on_partial(partial_text: str) -> None:
                clean_p = (partial_text or "").strip()
                if clean_p:
                    self.update_voice_telemetry(
                        status="LISTENING",
                        transcript=f"... {clean_p}",
                    )

            listen_fn = self.voice_manager.listen_once
            supports_partial = False
            try:
                sig = inspect.signature(listen_fn)
                supports_partial = "on_partial" in sig.parameters
            except Exception:
                supports_partial = False

            if supports_partial:
                text = listen_fn(status_callback=on_status, on_partial=on_partial)
            else:
                text = listen_fn(status_callback=on_status)

            last_res = getattr(self.voice_manager, "last_transcription_result", None)
            self.update_voice_telemetry(result=last_res, status="READY")
        except Exception as exc:
            self.update_voice_telemetry(
                error=type(exc).__name__,
                transcript="Microphone access error. Please check permissions.",
            )
            self.event_bridge.post(self._set_state, "READY")
            return
        finally:
            self._voice_listening_in_flight = False

        clean_text = (text or "").strip()
        last_res = getattr(self.voice_manager, "last_transcription_result", None)
        res_details = getattr(last_res, "details", None)
        was_cancelled = isinstance(res_details, dict) and bool(res_details.get("cancelled"))
        res_engine = getattr(last_res, "engine", "")
        is_failed = isinstance(res_engine, str) and res_engine in ("error", "mic_busy", "busy", "disabled")

        if not clean_text or was_cancelled or is_failed:
            if was_cancelled:
                self.update_voice_telemetry(
                    result=last_res,
                    status="READY",
                    transcript="Voice input cancelled.",
                )
            elif not clean_text:
                self.update_voice_telemetry(
                    result=last_res,
                    status="READY",
                    transcript="Speech not understood. Please speak clearly.",
                )
                if not is_failed and not get_kill_switch().is_active:
                    self.voice_manager.speak("I couldn't quite hear or understand that. Could you please repeat?")
            self.event_bridge.post(self._set_state, "READY")
            return

        if get_kill_switch().is_active:
            self.event_bridge.post(self._set_state, "KILLED")
            return

        vm_settings = getattr(self.voice_manager, "settings", None)
        auto_send = bool(vm_settings.get("auto_send_voice", True)) if isinstance(vm_settings, dict) else True

        if auto_send:
            self.event_bridge.post(self.transcript_var.set, clean_text)
            if not self._request_in_flight:
                self.event_bridge.post(self._process_command, clean_text)
        else:
            self.event_bridge.post(self._populate_voice_draft, clean_text)

    def clear_console(self) -> None:
        for child in self.console_feed.winfo_children():
            child.destroy()
        self._set_state("READY")

    def _set_state(self, state: str) -> None:
        self.status_var.set(state)
        if self.on_state_change:
            try:
                self.on_state_change(state)
            except Exception:
                pass

    def _scroll_to_bottom(self) -> None:
        try:
            canvas = getattr(self.console_feed, "_parent_canvas", None)
            if canvas is not None:
                canvas.yview_moveto(1.0)
            elif hasattr(self.console_feed, "_canvas"):
                self.console_feed._canvas.yview_moveto(1.0)
        except Exception:
            pass

    def _load_history(self) -> None:
        pass

    def destroy(self) -> None:
        """Destroy panel, shutting down event bridge only if this panel owns it."""
        if self.__dict__.get("_owns_event_bridge", False) and hasattr(self, "event_bridge"):
            try:
                self.event_bridge.shutdown()
            except Exception:
                pass
        super().destroy()


# Backward-compatibility aliases
OliverConsolePanel = CommandConsolePanel
ChatPanel = CommandConsolePanel
