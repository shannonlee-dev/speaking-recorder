"""The night metro map look: palette, Pretendard, and one stylesheet for every Qt widget.

Line colours have fixed roles everywhere in the app (map, buttons, meters):
voice = green, Chrome and other apps = blue, virtual mic = orange, final listen = violet.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ground and text
BG = "#16181c"       # night map ground
PANEL = "#1e2126"    # raised panels (side column, dock, dialogs)
RAISED = "#262a30"   # controls at rest
HOVER = "#30353c"
LINE = "#2a2d33"     # hairlines
TRACK = "#3a3f47"    # suspended lines, slider grooves
TEXT = "#f4f4f0"     # paper
QUIET = "#9aa0a8"    # secondary text (7:1 on BG)
FAINT = "#6b7079"    # disabled text (3.6:1, large or decorative only)

# Lines (fixed roles)
VOICE = "#3cb44a"    # Seoul line 2
CHROME = "#2f7de1"   # line 1, brightened for the night ground
VIRTUAL = "#ef7c1c"  # line 3
LISTEN = "#a27bd8"   # final listen
MAX = "#e6186c"      # line 8: tune MAX
RED = "#e5484d"      # recording, clipping, errors
AMBER = "#f2b33d"    # needs attention (not an error)

# Dark ink on every coloured fill: white on these hues falls under 4.5:1.
INK = "#101214"

ROLE_COLORS = {"voice": VOICE, "chrome": CHROME, "virtual": VIRTUAL, "listen": LISTEN,
               "max": MAX, "record": RED}

FAMILY = "Pretendard"
FALLBACK = "Malgun Gothic"


def asset(*parts: str) -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
    return base.joinpath("assets", *parts)


def mix(a: str, b: str, amount: float) -> str:
    """Blend two #rrggbb colours: 0 = a, 1 = b."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(ca, cb, strict=True))


def load_fonts() -> str:
    """Register the bundled Pretendard weights; the family to use (Malgun Gothic if absent)."""
    from PySide6.QtGui import QFontDatabase

    loaded = False
    for weight in ("Regular", "Medium", "SemiBold", "Bold"):
        path = asset("fonts", f"Pretendard-{weight}.otf")
        if path.exists() and QFontDatabase.addApplicationFont(str(path)) >= 0:
            loaded = True
    return FAMILY if loaded else FALLBACK


def font(size: float, weight: str = "regular", tabular: bool = False):
    """A Pretendard QFont in pixels. Tabular figures keep changing numbers in place."""
    from PySide6.QtGui import QFont

    f = QFont(FAMILY)
    f.setFamilies([FAMILY, FALLBACK])
    f.setPixelSize(round(size))
    f.setWeight({"regular": QFont.Weight.Normal, "medium": QFont.Weight.Medium,
                 "semibold": QFont.Weight.DemiBold, "bold": QFont.Weight.Bold}[weight])
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    if tabular:
        try:
            f.setFeature(QFont.Tag("tnum"), 1)
        except (AttributeError, TypeError):
            pass
    return f


# Chevron for combo boxes, drawn once as SVG (one stroke weight with the map's pictograms).
CHEVRON = asset("icons", "chevron.svg")


def apply(app, scale: float = 1.0) -> None:
    """Fonts, the base font (13 px Pretendard) and the stylesheet for the whole app. The base
    font is set here, not in the stylesheet, so a widget's own setFont() still wins."""
    load_fonts()
    app.setFont(font(13 * scale))
    app.setStyleSheet(stylesheet(scale))


def stylesheet(scale: float = 1.0) -> str:
    def px(n):
        return f"{round(n * scale)}px"

    chevron = CHEVRON.as_posix()
    return f"""
* {{ color: {TEXT}; outline: 0; }}
QMainWindow, QWidget#Root, QStackedWidget, QWidget#Page {{ background: {BG}; }}
QWidget#Panel, QFrame#Panel {{ background: {PANEL}; }}
QWidget#Dock {{ background: {PANEL}; border-top: 1px solid {LINE}; }}
QWidget#TopBar {{ background: {BG}; border-bottom: 1px solid {LINE}; }}
QLabel {{ background: transparent; }}
QLabel[tone="quiet"] {{ color: {QUIET}; }}
QLabel[tone="faint"] {{ color: {FAINT}; }}
QLabel[tone="voice"] {{ color: {VOICE}; }}
QLabel[tone="chrome"] {{ color: {CHROME}; }}
QLabel[tone="virtual"] {{ color: {VIRTUAL}; }}
QLabel[tone="listen"] {{ color: {LISTEN}; }}
QLabel[tone="red"] {{ color: {RED}; }}
QLabel[tone="amber"] {{ color: {AMBER}; }}
QLabel[kind="title"] {{ font-size: {px(15)}; font-weight: 600; }}
QLabel[kind="heading"] {{ font-size: {px(20)}; font-weight: 700; }}
QLabel[kind="small"] {{ font-size: {px(12)}; }}
QLabel[kind="number"] {{ font-size: {px(22)}; font-weight: 700; }}

QPushButton {{
  background: {RAISED}; color: {TEXT}; border: 1px solid transparent;
  border-radius: {px(17)}; min-height: {px(34)}; max-height: {px(34)};
  padding: 0 {px(16)}; font-weight: 600;
}}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:pressed {{ background: {mix(HOVER, TEXT, .12)}; }}
QPushButton:focus {{ border: 1px solid {TEXT}; }}
QPushButton:disabled {{ color: {FAINT}; background: transparent; border: 1px solid {LINE}; }}
QPushButton[on="true"][role="voice"] {{ background: {VOICE}; color: {INK}; }}
QPushButton[on="true"][role="chrome"] {{ background: {CHROME}; color: {INK}; }}
QPushButton[on="true"][role="virtual"] {{ background: {VIRTUAL}; color: {INK}; }}
QPushButton[on="true"][role="listen"] {{ background: {LISTEN}; color: {INK}; }}
QPushButton[on="true"][role="max"] {{ background: {MAX}; color: {INK}; }}
QPushButton[on="true"][role="record"] {{ background: {RED}; color: {INK}; }}
QPushButton[on="true"][role="paper"] {{ background: {TEXT}; color: {INK}; }}
QPushButton[on="true"]:disabled {{ color: {mix(INK, TEXT, .25)}; }}
QPushButton[on="true"]:hover {{ border: 1px solid {TEXT}; }}
QPushButton[picked="true"][role="voice"] {{ border: 1px solid {VOICE}; color: {VOICE}; }}
QPushButton[picked="true"][role="virtual"] {{ border: 1px solid {VIRTUAL}; color: {VIRTUAL}; }}
QPushButton[picked="true"][role="chrome"] {{ border: 1px solid {CHROME}; color: {CHROME}; }}
QPushButton[danger="true"] {{ color: {RED}; }}
QPushButton[danger="true"][on="true"] {{ background: {RED}; color: {INK}; }}
QPushButton[flat="true"] {{ background: transparent; color: {QUIET}; padding: 0 {px(10)}; }}
QPushButton[flat="true"]:hover {{ color: {TEXT}; background: {RAISED}; }}

QPushButton#Tab {{
  background: transparent; color: {QUIET}; border-radius: {px(17)}; padding: 0 {px(18)};
  font-weight: 600;
}}
QPushButton#Tab:hover {{ color: {TEXT}; background: {RAISED}; }}
QPushButton#Tab[on="true"] {{ background: {TEXT}; color: {INK}; }}

QComboBox {{
  background: {RAISED}; border: 1px solid transparent; border-radius: {px(17)};
  min-height: {px(34)}; max-height: {px(34)}; padding: 0 {px(36)} 0 {px(16)};
}}
QComboBox:hover {{ background: {HOVER}; }}
QComboBox:focus {{ border: 1px solid {TEXT}; }}
QComboBox:disabled {{ color: {FAINT}; background: {mix(RAISED, BG, .5)}; }}
QComboBox::drop-down {{ border: 0; width: {px(32)}; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: {px(12)}; height: {px(12)}; }}
QComboBox QAbstractItemView {{
  background: {PANEL}; border: 1px solid {LINE}; padding: {px(4)};
  selection-background-color: {HOVER}; selection-color: {TEXT};
}}
QComboBox QAbstractItemView::item {{ min-height: {px(30)}; padding: 0 {px(10)}; border-radius: {px(6)}; }}

QSlider::groove:horizontal {{ height: {px(6)}; background: {TRACK}; border-radius: {px(3)}; }}
QSlider::sub-page:horizontal {{ background: {TEXT}; border-radius: {px(3)}; }}
QSlider[role="voice"]::sub-page:horizontal {{ background: {VOICE}; }}
QSlider[role="chrome"]::sub-page:horizontal {{ background: {CHROME}; }}
QSlider[role="virtual"]::sub-page:horizontal {{ background: {VIRTUAL}; }}
QSlider::sub-page:horizontal:disabled {{ background: {FAINT}; }}
QSlider::handle:horizontal {{
  background: {TEXT}; width: {px(18)}; height: {px(18)}; margin: -{px(6)} 0; border-radius: {px(9)};
}}
QSlider::handle:horizontal:hover {{ background: #ffffff; }}
QSlider {{ border: 0; background: transparent; }}
QSlider::handle:horizontal:focus {{ border: 2px solid {VOICE}; }}

QCheckBox {{ spacing: {px(8)}; color: {TEXT}; }}
QCheckBox:disabled {{ color: {FAINT}; }}
QCheckBox::indicator {{
  width: {px(34)}; height: {px(20)}; border-radius: {px(10)}; background: {TRACK};
  image: url("{asset('icons', 'knob-off.svg').as_posix()}");
}}
QCheckBox::indicator:checked {{ background: {VOICE}; image: url("{asset('icons', 'knob-on.svg').as_posix()}"); }}
QCheckBox::indicator:disabled {{ background: {mix(TRACK, BG, .5)}; }}

QScrollArea {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: {px(10)}; margin: 0; }}
QScrollBar::handle:vertical {{ background: {TRACK}; border-radius: {px(4)}; min-height: {px(28)}; margin: {px(1)}; }}
QScrollBar::handle:vertical:hover {{ background: {FAINT}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ height: 0; }}

QToolTip {{ background: {TEXT}; color: {INK}; border: 0; padding: {px(5)} {px(8)}; border-radius: {px(6)}; }}
QDialog, QMessageBox {{ background: {PANEL}; }}
QMessageBox QLabel {{ min-width: {px(320)}; }}
QMenu {{ background: {PANEL}; border: 1px solid {LINE}; padding: {px(4)}; }}
QMenu::item {{ padding: {px(6)} {px(16)}; border-radius: {px(6)}; }}
QMenu::item:selected {{ background: {HOVER}; }}
QLineEdit {{ background: {RAISED}; border-radius: {px(8)}; padding: {px(6)} {px(10)};
  selection-background-color: {VOICE}; selection-color: {INK}; }}
"""


def polish(widget, **props) -> None:
    """Set dynamic properties (on, role, tone, kind) and re-apply the stylesheet."""
    for key, value in props.items():
        widget.setProperty(key, "true" if value is True else "false" if value is False else value)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
