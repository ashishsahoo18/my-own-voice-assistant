"""OLIVER 3.0 Futuristic Desktop Design System, color tokens, and vector icon factory."""

from __future__ import annotations

import math
from typing import Optional

import customtkinter as ctk
from PIL import Image, ImageDraw


class ThemePalette:
    """Reference-inspired deep navy, neon purple, electric violet, and cyan palette."""

    BG = "#070817"
    SIDEBAR = "#080B1C"
    PANEL = "#101329"
    PANEL_SECONDARY = "#151A35"
    PANEL_HOVER = "#1B2145"
    INPUT_BG = "#0B0E22"

    PURPLE = "#8B42F5"
    VIOLET = "#B44BFF"
    CYAN = "#19D8FF"
    PINK = "#EC55D8"

    TEXT_PRIMARY = "#F4F5FF"
    TEXT_SECONDARY = "#9298B8"
    TEXT_MUTED = "#5D6487"

    BORDER = "#1E2448"
    BORDER_HOVER = "#343F7A"
    BORDER_GLOW_PURPLE = "#6A36C9"
    BORDER_GLOW_CYAN = "#1398B8"

    SUCCESS = "#10B981"
    SUCCESS_DARK = "#064E3B"
    WARNING = "#F59E0B"
    WARNING_DARK = "#78350F"
    ERROR = "#EF4444"
    ERROR_DARK = "#7F1D1D"

    ACCENT_PRESETS: dict[str, tuple[str, str]] = {
        "Cyber Violet": ("#8B42F5", "#19D8FF"),
        "Electric Cyan": ("#19D8FF", "#8B42F5"),
        "Nebula Pink": ("#EC55D8", "#8B42F5"),
    }


OLIVER_THEME = ThemePalette()


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert `#RRGGBB` string into integer RGB tuple."""
    clean = hex_color.strip().lstrip("#")
    if len(clean) != 6:
        return (139, 66, 245)
    return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))


def lerp_hex(color_a: str, color_b: str, t: float) -> str:
    """Linearly interpolate between two `#RRGGBB` colors for smooth neon gradients."""
    t_clamped = max(0.0, min(1.0, float(t)))
    r1, g1, b1 = hex_to_rgb(color_a)
    r2, g2, b2 = hex_to_rgb(color_b)
    r = round(r1 + (r2 - r1) * t_clamped)
    g = round(g1 + (g2 - g1) * t_clamped)
    b = round(b1 + (b2 - b1) * t_clamped)
    return f"#{r:02x}{g:02x}{b:02x}"


def gradient_color_at(t: float) -> str:
    """Three-stop reference gradient: Purple -> Pink -> Cyan."""
    t_mod = float(t) % 1.0
    if t_mod < 0.35:
        return lerp_hex(OLIVER_THEME.PURPLE, OLIVER_THEME.PINK, t_mod / 0.35)
    if t_mod < 0.70:
        return lerp_hex(OLIVER_THEME.PINK, OLIVER_THEME.CYAN, (t_mod - 0.35) / 0.35)
    return lerp_hex(OLIVER_THEME.CYAN, OLIVER_THEME.PURPLE, (t_mod - 0.70) / 0.30)


_ICON_CACHE: dict[tuple[str, str, int], ctk.CTkImage] = {}


def make_neon_icon(name: str, color: str = OLIVER_THEME.TEXT_PRIMARY, size: int = 18) -> Optional[ctk.CTkImage]:
    """Render an anti-aliased minimal geometric icon using Pillow 4x supersampling."""
    key = (name, color.lower(), int(size))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    try:
        scale = 4
        s = size * scale
        pad = int(s * 0.14)
        stroke = max(4, int(s * 0.085))
        rgb = hex_to_rgb(color) + (255,)

        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        if name == "logo":
            # Ringed planet/orbital orb emblem inspired by reference 1
            d.ellipse([pad + 6, pad + 6, s - pad - 6, s - pad - 6], outline=hex_to_rgb(OLIVER_THEME.CYAN) + (255,), width=stroke)
            d.arc([2, int(s * 0.28), s - 2, int(s * 0.72)], start=160, end=20, fill=hex_to_rgb(OLIVER_THEME.PURPLE) + (255,), width=stroke)
        elif name == "dashboard":
            # 2x2 rounded grid
            mid = s // 2
            gap = int(s * 0.07)
            r = int(s * 0.08)
            for bx, by in ((pad, pad), (mid + gap, pad), (pad, mid + gap), (mid + gap, mid + gap)):
                ex = mid - gap if bx == pad else s - pad
                ey = mid - gap if by == pad else s - pad
                d.rounded_rectangle([bx, by, ex, ey], radius=r, outline=rgb, width=stroke)
        elif name == "assistant":
            # Chat spark / assistant bubble
            d.rounded_rectangle([pad, pad + 4, s - pad, s - pad - 8], radius=int(s * 0.16), outline=rgb, width=stroke)
            d.line([(int(s * 0.32), int(s * 0.44)), (int(s * 0.68), int(s * 0.44))], fill=rgb, width=stroke)
            d.line([(int(s * 0.32), int(s * 0.60)), (int(s * 0.56), int(s * 0.60))], fill=rgb, width=stroke)
        elif name == "conversations":
            # Layered list / chat lines
            for frac in (0.28, 0.50, 0.72):
                y = int(s * frac)
                d.ellipse([pad, y - stroke // 2, pad + stroke + 2, y + stroke // 2 + 2], fill=rgb)
                d.line([(pad + stroke + 10, y), (s - pad, y)], fill=rgb, width=stroke)
        elif name == "mic":
            # Capsule microphone + cradle
            mx1, mx2 = int(s * 0.36), int(s * 0.64)
            d.rounded_rectangle([mx1, pad, mx2, int(s * 0.60)], radius=int(s * 0.14), outline=rgb, width=stroke)
            d.arc([int(s * 0.24), int(s * 0.32), int(s * 0.76), int(s * 0.74)], start=0, end=180, fill=rgb, width=stroke)
            d.line([(s // 2, int(s * 0.74)), (s // 2, s - pad)], fill=rgb, width=stroke)
            d.line([(int(s * 0.34), s - pad), (int(s * 0.66), s - pad)], fill=rgb, width=stroke)
        elif name == "analytics":
            # Ascending neon line / chart
            pts = [
                (pad, int(s * 0.72)),
                (int(s * 0.38), int(s * 0.52)),
                (int(s * 0.58), int(s * 0.62)),
                (s - pad, int(s * 0.28)),
            ]
            d.line(pts, fill=rgb, width=stroke, joint="curve")
            for px, py in pts[1:]:
                r = stroke
                d.ellipse([px - r, py - r, px + r, py + r], fill=rgb)
        elif name == "integrations":
            # Connected nodes
            c1 = (int(s * 0.28), int(s * 0.30))
            c2 = (int(s * 0.74), int(s * 0.28))
            c3 = (int(s * 0.52), int(s * 0.74))
            d.line([c1, c3, c2, c1], fill=rgb, width=max(3, stroke - 2))
            r = int(stroke * 1.1)
            for cx, cy in (c1, c2, c3):
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=rgb)
        elif name == "settings":
            # Gear ring
            cx, cy = s // 2, s // 2
            ro = int(s * 0.31)
            ri = int(s * 0.14)
            d.ellipse([cx - ro, cy - ro, cx + ro, cy + ro], outline=rgb, width=stroke)
            d.ellipse([cx - ri, cy - ri, cx + ri, cy + ri], outline=rgb, width=max(3, stroke - 2))
            for i in range(6):
                ang = i * (math.pi / 3.0)
                x1 = cx + math.cos(ang) * (ro - 2)
                y1 = cy + math.sin(ang) * (ro - 2)
                x2 = cx + math.cos(ang) * (ro + stroke * 1.2)
                y2 = cy + math.sin(ang) * (ro + stroke * 1.2)
                d.line([(x1, y1), (x2, y2)], fill=rgb, width=stroke)
        elif name == "bell":
            d.arc([int(s * 0.24), pad, int(s * 0.76), int(s * 0.68)], start=180, end=0, fill=rgb, width=stroke)
            d.line([(int(s * 0.24), int(s * 0.42)), (int(s * 0.20), int(s * 0.72))], fill=rgb, width=stroke)
            d.line([(int(s * 0.76), int(s * 0.42)), (int(s * 0.80), int(s * 0.72))], fill=rgb, width=stroke)
            d.line([(int(s * 0.18), int(s * 0.72)), (int(s * 0.82), int(s * 0.72))], fill=rgb, width=stroke)
            d.ellipse([s // 2 - stroke // 2, int(s * 0.76), s // 2 + stroke // 2, int(s * 0.86)], fill=rgb)
        elif name == "send":
            pts = [(pad, pad + 4), (s - pad, s // 2), (pad, s - pad - 4), (int(s * 0.36), s // 2)]
            d.polygon(pts, outline=rgb, width=max(3, stroke - 1))
        elif name == "shield":
            pts = [
                (s // 2, pad),
                (s - pad, int(s * 0.28)),
                (s - pad, int(s * 0.56)),
                (s // 2, s - pad),
                (pad, int(s * 0.56)),
                (pad, int(s * 0.28)),
            ]
            d.polygon(pts, outline=rgb, width=stroke)
        elif name == "plus":
            d.line([(s // 2, pad), (s // 2, s - pad)], fill=rgb, width=stroke)
            d.line([(pad, s // 2), (s - pad, s // 2)], fill=rgb, width=stroke)
        elif name == "search":
            r = int(s * 0.24)
            cx, cy = int(s * 0.42), int(s * 0.42)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=rgb, width=stroke)
            d.line([(cx + int(r * 0.72), cy + int(r * 0.72)), (s - pad, s - pad)], fill=rgb, width=stroke)
        else:
            d.ellipse([pad, pad, s - pad, s - pad], outline=rgb, width=stroke)

        downsampled = img.resize((size, size), Image.Resampling.LANCZOS)
        ctk_img = ctk.CTkImage(light_image=downsampled, dark_image=downsampled, size=(size, size))
        _ICON_CACHE[key] = ctk_img
        return ctk_img
    except Exception:
        return None
