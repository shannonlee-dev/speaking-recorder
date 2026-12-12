"""앱별 믹서: every app that played sound runs its own blue line, with Windows volume, mute
and the optional Volume Booster gain. Drawn from booster.AudioHost state on every tick."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .kit import Combo, pill, set_on
from .theme import polish

PAGE_STYLE = f"""
QFrame#Board {{ background: {theme.PANEL}; border: 1px solid {theme.LINE}; border-radius: 14px; }}
QFrame#MixRow {{ background: transparent; border: 0; border-bottom: 1px solid {theme.LINE}; }}
QFrame#ColumnHead {{ background: transparent; border: 0; border-bottom: 1px solid {theme.LINE}; }}
QScrollArea, QScrollArea > QWidget > QWidget#List {{ background: transparent; }}
QSlider {{ border: 0; }}
QSlider::handle:horizontal:focus {{ background: {theme.INK}; border: 2px solid {theme.TEXT}; }}
QSlider::handle:horizontal:disabled {{ background: {theme.FAINT}; }}
QSlider::groove:horizontal:disabled {{ background: {theme.mix(theme.TRACK, theme.PANEL, .45)}; }}
"""

# Column widths: a number is fixed pixels, ("s", n) a stretch share. Header and rows use the
# same spec with size-ignoring cells, so the columns line up whatever the text inside.
COLUMNS = (32, ("s", 30), ("s", 26), 96, ("s", 30), 124)
SPACING = 18


WEIGHTS = {"regular": 400, "medium": 500, "semibold": 600, "bold": 700}


def type_css(size, weight="regular"):
    """The app stylesheet sets every widget's size, so a label's own size goes in CSS too."""
    return f"font-size: {round(size)}px; font-weight: {WEIGHTS[weight]};"


def typeset(widget, size, weight="regular", tabular=False):
    widget.setFont(theme.font(size, weight, tabular=tabular))
    widget.setStyleSheet(type_css(size, weight))


class Text(QLabel):
    """A QLabel that also answers Tk's configure(text=..., fg=...)."""

    def __init__(self, text="", tone=None, kind=None, tabular=False, size=None, weight="regular"):
        super().__init__(text)
        props = {k: v for k, v in (("tone", tone), ("kind", kind)) if v}
        if props:
            polish(self, **props)
        if tabular or size:
            typeset(self, size or 13, weight, tabular)

    def configure(self, text=None, tone=None, **_options):
        if text is not None and text != self.text():
            self.setText(text)
        if tone is not None and tone != self.property("tone"):
            polish(self, tone=tone)

    config = configure


class Elided(QLabel):
    """One line that ends in … when the column is narrow; the full text is the tooltip."""

    def __init__(self, tone=None, size=13, weight="regular"):
        super().__init__()
        self._full = ""
        if tone:
            polish(self, tone=tone)
        typeset(self, size, weight)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def configure(self, text=None, **_options):
        if text is not None and text != self._full:
            self._full = text
            self.setToolTip(text)
            self._elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                                   max(0, self.width())))


class Slider(QSlider):
    """A line-coloured slider in steps (boost moves by 5%). The wheel scrolls the list
    instead of changing a level under the pointer."""

    def __init__(self, low, high, step, role=None):
        super().__init__(Qt.Orientation.Horizontal)
        self.step = step
        self.setRange(low // step, high // step)
        self.setPageStep(max(1, 10 // step))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(22)
        if role:
            polish(self, role=role)

    def amount(self):
        return self.value() * self.step

    def put(self, value):
        self.blockSignals(True)
        self.setValue(round(value / self.step))
        self.blockSignals(False)

    def wheelEvent(self, event):
        event.ignore()


def badge(letter, color, size=32):
    """A round line badge: the line colour filled, its letter in dark ink."""
    label = QLabel(letter)
    label.setFixedSize(size, size)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setFont(theme.font(size * .44, "bold"))
    paint_badge(label, color)
    return label


def paint_badge(label, color, suspended=False):
    radius = label.width() // 2
    letter = type_css(label.width() * .44, "bold")
    if suspended:  # out of service: the ring greyed and broken, no fill
        style = (f"background: transparent; color: {theme.QUIET}; border: 2px dashed {theme.TRACK};"
                 f" border-radius: {radius}px; {letter}")
    else:
        style = (f"background: {color}; color: {theme.INK}; border: 0; border-radius: {radius}px;"
                 f" {letter}")
    if label.styleSheet() != style:
        label.setStyleSheet(style)


def cells(layout, widgets):
    """Lay widgets out on COLUMNS: fixed cells keep their width, the rest share by stretch."""
    for widget, spec in zip(widgets, COLUMNS, strict=True):
        if isinstance(spec, tuple):
            widget.setSizePolicy(QSizePolicy.Policy.Ignored, widget.sizePolicy().verticalPolicy())
            widget.setMinimumWidth(0)
            layout.addWidget(widget, spec[1])
        else:
            widget.setFixedWidth(spec)
            layout.addWidget(widget, 0)


def db_text(percent):
    return "0.0 dB" if percent <= 100 else f"+{20 * math.log10(percent / 100):.1f} dB"


def initial(name):
    name = (name or "").strip()
    return name[:1].upper() if name else "?"


class AppMixer:
    def __init__(self, root, host):
        self.root = root
        self.host = host
        self.controls = host.controls
        self.rows = {}
        self.devices = []
        self.frame = page = QWidget()
        page.setObjectName("Page")
        page.setStyleSheet(PAGE_STYLE)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(32, 26, 32, 24)
        outer.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(Text("앱별 믹서", kind="heading"))
        head.addStretch(1)
        self.reset_button = pill("증폭 모두 해제", self.reset)
        head.addWidget(self.reset_button)
        outer.addLayout(head)
        outer.addSpacing(4)
        outer.addWidget(Text("Windows가 앱별 음량과 음소거를 기억합니다. "
                             "추가 증폭은 Audio Tower를 닫으면 해제됩니다.", tone="quiet"))
        outer.addSpacing(20)

        # Where the boosted sound ends up, and the spare device the booster routes through.
        bar = QFrame()
        bar.setObjectName("Board")
        line = QHBoxLayout(bar)
        line.setContentsMargins(18, 12, 12, 12)
        line.setSpacing(12)
        ring = QLabel()
        ring.setFixedSize(18, 18)
        ring.setStyleSheet(f"border: 3px solid {theme.TEXT}; border-radius: 9px; background: {theme.PANEL};")
        line.addWidget(ring)
        self.route_head = Text("듣는 곳", tone="quiet")
        self.route_head.hide()
        line.addWidget(self.route_head)
        self.route = Text("Volume Booster 연결 중", tone="quiet", size=14, weight="semibold")
        line.addWidget(self.route, 1)
        line.addWidget(Text("쓰지 않는 우회 장치", tone="quiet"))
        self.sink = Combo()
        self.sink.setMinimumWidth(340)
        self.sink.bind("<<ComboboxSelected>>", self.change_sink)
        line.addWidget(self.sink)
        outer.addWidget(bar)
        outer.addSpacing(10)
        self.note = Text("", tone="amber")
        self.note.setWordWrap(True)
        outer.addWidget(self.note)
        outer.addSpacing(18)

        board = QFrame()
        board.setObjectName("Board")
        column = QVBoxLayout(board)
        column.setContentsMargins(1, 1, 1, 1)
        column.setSpacing(0)
        self.head = QFrame()
        self.head.setObjectName("ColumnHead")
        self.head_layout = QHBoxLayout(self.head)
        self.head_layout.setContentsMargins(20, 12, 20, 12)
        self.head_layout.setSpacing(SPACING)
        labels = [QWidget()] + [Text(t, tone="quiet", kind="small")
                                for t in ("앱 · 출력 위치", "Windows 음량", "음소거", "추가 증폭", "상태")]
        cells(self.head_layout, labels)
        column.addWidget(self.head)

        self.scroller = QScrollArea()
        self.scroller.setWidgetResizable(True)
        self.scroller.setFrameShape(QFrame.Shape.NoFrame)
        self.scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroller.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setObjectName("List")
        self.list = QVBoxLayout(content)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(0)
        self.empty = Text("소리를 재생한 앱이 여기에 표시됩니다.", tone="quiet")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(120)
        self.list.addWidget(self.empty)
        self.list.addStretch(1)
        self.scroller.setWidget(content)
        self.scroller.verticalScrollBar().rangeChanged.connect(self._gutter)
        column.addWidget(self.scroller, 1)
        outer.addWidget(board, 1)

    def _gutter(self, _low, high):
        # Keep the column heads over their columns when the scrollbar takes its width.
        bar = self.scroller.verticalScrollBar().sizeHint().width() if high > 0 else 0
        self.head_layout.setContentsMargins(20, 12, 20 + bar, 12)

    def change_sink(self, _):
        idx = self.sink.current()
        if 0 <= idx < len(self.devices):
            self.controls.configure(self.devices[idx][0])

    def reset(self):
        self.controls.configure(self.controls.sink, reset=True)
        for row in self.rows.values():
            row["boost"].put(100)
            self._show(row, "boost", 100)

    @staticmethod
    def _show(row, kind, value):
        row[kind + "_text"].configure(text=f"{value}%")
        if kind == "boost":
            row["db"].configure(text=db_text(value))

    def make_row(self, key):
        frame = QFrame()
        frame.setObjectName("MixRow")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(SPACING)
        row = {"frame": frame, "dragging": False, "pending": 0, "muted_on": False, "letter": ""}

        row["badge"] = badge("", theme.CHROME)
        names = QWidget()
        stack = QVBoxLayout(names)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(2)
        row["name"] = Elided(size=14, weight="semibold")
        row["out"] = Elided(tone="quiet", size=12)
        stack.addWidget(row["name"])
        stack.addWidget(row["out"])

        def slider_cell(kind, low, high, step, role):
            cell = QWidget()
            line = QHBoxLayout(cell)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(10)
            control = Slider(low, high, step, role)
            control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            line.addWidget(control, 1)
            text = Text("", tabular=True, size=13, weight="semibold")
            text.setFixedWidth(42)
            text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(text)
            row[kind], row[kind + "_text"] = control, text
            if kind == "boost":
                row["db"] = Text("", tone="quiet", tabular=True, size=12)
                row["db"].setFixedWidth(56)
                row["db"].setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                line.addWidget(row["db"])

            def apply():
                row["dragging"] = False
                value = control.amount()
                if kind == "boost":
                    self.controls.boost(key, value)
                else:
                    row["pending"] = time.monotonic() + 1.2
                    self.controls.session(key, percent=value)
                self._show(row, kind, value)

            def moved(_value):
                self._show(row, kind, control.amount())
                if not control.isSliderDown():  # keys, clicks on the track
                    apply()

            control.valueChanged.connect(moved)
            control.sliderPressed.connect(lambda: row.update(dragging=True))
            control.sliderReleased.connect(apply)
            return cell

        volume = slider_cell("volume", 0, 100, 1, "chrome")

        def mute():
            row["muted_on"] = not row["muted_on"]
            row["pending"] = time.monotonic() + 1.2
            self.controls.session(key, muted=row["muted_on"])
            self._paint(row)

        row["mute"] = pill("음소거", mute, role="paper")
        boost = slider_cell("boost", 100, 400, 5, None)
        row["status"] = Text("", kind="small")
        row["status"].setWordWrap(True)
        cells(layout, [row["badge"], names, volume, row["mute"], boost, row["status"]])
        self.list.insertWidget(self.list.count() - 1, frame)
        return row

    @staticmethod
    def _paint(row):
        muted = row["muted_on"]
        set_on(row["mute"], muted, role="paper")
        paint_badge(row["badge"], theme.CHROME, suspended=muted)
        want = "quiet" if muted else ""
        if (row["name"].property("tone") or "") != want:
            polish(row["name"], tone=want)

    def update(self):
        state = self.host.state
        sink, output = state.get("Sink"), state.get("Output")
        error = state.get("Error")
        if not output and error:
            self.route.configure(text="증폭 연결 안 됨", tone="red")
        if output:
            self.route.configure(text=output["Name"], tone="")
        if self.route_head.isHidden() == bool(output):
            self.route_head.setVisible(bool(output))
        devices = [(None, "자동  ·  디지털 출력만")] + [
            (d["Id"], d["Name"]) for d in state.get("SinkCandidates") or []]
        if devices != self.devices:
            self.devices = devices
            self.sink.configure(values=[name for _, name in devices])
            self.sink.current(next((i for i, d in enumerate(devices)
                                    if d[0] == self.controls.sink), 0))
        self.note.configure(text=error or (
            f"증폭할 때 {sink['Name']} 장치는 음소거됩니다. 현재 쓰지 않는 장치인지 확인하세요."
            if sink else "증폭에는 여분의 출력 장치가 필요합니다."), tone="red" if error else "amber")
        apps = {a["Key"]: a for a in state.get("Apps") or []}
        sessions = {a["Key"]: a for a in state.get("Sessions") or []}
        for key in self.rows.keys() - sessions.keys() - self.controls.apps.keys():
            frame = self.rows.pop(key)["frame"]
            self.list.removeWidget(frame)
            frame.setParent(None)
            frame.deleteLater()
        self.empty.setVisible(not sessions and not self.rows)
        for key, session in sessions.items():
            if key not in self.rows:
                self.rows[key] = self.make_row(key)
            row = self.rows[key]
            app = apps.get(key, {})
            row["name"].configure(text=session["Name"])
            letter = initial(session["Name"])
            if letter != row["letter"]:
                row["letter"] = letter
                row["badge"].setText(letter)
            boosting = app.get("IsBoosting")
            row["out"].configure(text=output["Name"] if boosting and output else session["Output"])
            if not row["dragging"] and time.monotonic() >= row["pending"]:
                row["muted_on"] = bool(session["Muted"])
                for kind, value in (("volume", session["Percent"]),
                                    ("boost", self.controls.apps.get(key, {}).get("Percent", 100))):
                    row[kind].put(value)
                    self._show(row, kind, value)
            self._paint(row)
            usable = bool(sink and key in apps and not error)
            if row["boost"].isEnabled() != usable:
                row["boost"].setEnabled(usable)
            if app.get("Error"):
                status, tone = app["Error"], "red"
            elif boosting:
                status, tone = "증폭 중", ""
            elif session["Muted"]:
                status, tone = "음소거", "quiet"
            elif session["Playing"]:
                status, tone = "재생 중", "chrome"
            else:
                status, tone = "대기", "quiet"
            row["status"].configure(text=status, tone=tone)
            row["status"].setToolTip(status if len(status) > 12 else "")
        for key in self.rows.keys() - sessions.keys():
            self.rows[key]["status"].configure(text="앱 종료됨", tone="quiet")
