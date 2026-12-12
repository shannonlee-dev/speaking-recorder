"""Placement and icon for the controller test window."""

from __future__ import annotations

import sys
from pathlib import Path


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
    icon = base / "assets" / "audio-tower.ico"
    if icon.exists():
        root.iconbitmap(default=str(icon))
