"""Shared look: the palette, color mixing, window placement and the app icon."""

from __future__ import annotations

import sys
from pathlib import Path

IVORY = "#f3efe6"
INK = "#121214"
RED = "#c4553b"   # English accent; recording
GOLD = "#d6b170"  # Song accent


def hex_mix(a: str, b: str, amount: float) -> str:
    """Blend two #rrggbb colors: 0 = a, 1 = b."""
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(ca, cb, strict=True))


# The Song stage: dark panels around the ink background.
PANEL = "#19191c"
RAISED = "#232327"
MUTED = hex_mix(IVORY, INK, 0.55)
FAINT = hex_mix(IVORY, INK, 0.78)


def flat_button(parent, text, command):
    """The Song stage's small flat button."""
    import tkinter as tk

    return tk.Button(parent, text=text, command=command, bg=RAISED, fg=IVORY,
                     activebackground=GOLD, activeforeground=INK, relief="flat", bd=0,
                     padx=10, pady=3, cursor="hand2", font=("Segoe UI", 10),
                     disabledforeground=FAINT)


def center_window(root, width: int, height: int) -> None:
    """Size the window and place it in the middle of the screen, above the taskbar."""
    taskbar = round(48 * root.winfo_fpixels("1i") / 96)
    # Never larger than the screen (high DPI scaling on a small display).
    width = min(width, root.winfo_screenwidth() - 16)
    height = min(height, root.winfo_screenheight() - taskbar - 16)
    x = max(0, (root.winfo_screenwidth() - width) // 2)
    y = max(0, (root.winfo_screenheight() - taskbar - height) // 2)
    root.geometry(f"{width}x{height}+{x}+{y}")


def set_app_icon(root) -> None:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
    icon = base / "assets" / "speaking-recorder.ico"
    if icon.exists():
        root.iconbitmap(default=str(icon))
