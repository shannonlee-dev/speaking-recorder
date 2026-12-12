"""녹음실 on the night map: one record station, the voice's tune lines and the pitch tracks.

The controller is shared with the console and predates Qt, so this view keeps the attribute
names and Tk-style calls it always exposed (``view.timer.set``, ``button.cget("state")``,
``box.configure(state=...)``). Controls it leaves out are None.

Layout, left to right: the stage (mic and destinations, the record station on the voice line,
the tune lines), the pitch tracks, the takes timetable.
"""

from __future__ import annotations

import collections
import math
import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QIcon, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..config import APP_NAME, Mode
from ..tune import NOTE_NAMES, SOLFEGE, describe_pitch, note_label, notes_name, scale_notes
from . import theme
from .kit import Action, Combo, Var, pill, set_on
from .song_takes import SongTakes
from .theme import (
    BG,
    FAINT,
    HOVER,
    INK,
    LINE,
    MAX,
    PANEL,
    QUIET,
    RAISED,
    RED,
    TEXT,
    TRACK,
    VOICE,
    polish,
)

FRAME_MS = 30
PITCH_POINTS = 80  # 4 s of history at the controller's 50 ms poll
ROW_MIN = 20       # px per semitone row (before DPI scale); sets how many rows fit
DRAW_IN = 0.2      # s for the voice line to draw in when listening starts
LISTEN_OFF = "출력 꺼짐  ·  VER1~3을 눌러 시작하세요"
# Tune versions (tune.VER1..VER3): the label on each button and the stage title.
# SELF (0): the dry voice through the app (no tune), after the versions.
SELF = 0
VERSION_LABELS = {1: "튠 VER1", 2: "VER2", 3: "VER3", SELF: "SELF"}
VERSION_MARKS = {1: "1", 2: "2", 3: "3", SELF: "S"}  # the letter in each line badge
STAGE_TITLES = {1: "H A R D   T U N E", 2: "V E R 2", 3: "V E R 3"}
PITCH_TARGETS = {1: "하드튠", 2: "VER2", 3: "VER3"}
CLIPPING = "입력이 너무 커요"  # the controller's clipping warning starts with this


def _pen(color: str, width: float, cap=Qt.PenCapStyle.RoundCap, style=Qt.PenStyle.SolidLine) -> QPen:
    pen = QPen(QColor(color), width, style, cap, Qt.PenJoinStyle.RoundJoin)
    return pen


def _text(p: QPainter, x: float, y: float, text: str, align=Qt.AlignmentFlag.AlignLeft,
          width: float = 0.0) -> None:
    """Draw one line of text vertically centred on y; align left at x, or centred on x."""
    metrics = QFontMetricsF(p.font())
    h = metrics.height()
    if align == Qt.AlignmentFlag.AlignHCenter:
        w = width or metrics.horizontalAdvance(text) + 4
        rect = QRectF(x - w / 2, y - h / 2, w, h)
    else:
        rect = QRectF(x, y - h / 2, width or metrics.horizontalAdvance(text) + 4, h)
    p.drawText(rect, int(align | Qt.AlignmentFlag.AlignVCenter), text)


# ---- Tk-vocabulary widgets the controller configures ---------------------------------------
class Button(QPushButton):
    """A pill with Tk's button calls: configure(state=, text=), cget, ["state"], invoke()."""

    def __init__(self, text, command=None, role=None, parent=None, **props):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = "normal"
        if command is not None:
            self.clicked.connect(lambda: command())
        polish(self, on=False, **({"role": role} if role else {}), **props)

    def configure(self, state=None, text=None, **_options):
        if state is not None:
            self._state = state
            self.setEnabled(state != "disabled")
        if text is not None:
            self.setText(text)

    config = configure

    def cget(self, option):
        if option == "state":
            return self._state
        if option == "text":
            return self.text()
        raise KeyError(option)

    __getitem__ = cget

    def invoke(self):
        if self._state != "disabled":
            self.click()


class Label(QLabel):
    """A label the controller sets with configure(text=...); optionally showing a Var."""

    def __init__(self, text="", var=None, parent=None, **props):
        super().__init__(str(var.get()) if var is not None else text, parent)
        if var is not None:
            var.changed.connect(lambda value: self.setText(str(value)))
        if props:
            polish(self, **props)

    def configure(self, text=None, **_options):
        if text is not None:
            self.setText(text)

    config = configure

    def cget(self, option):
        if option == "text":
            return self.text()
        raise KeyError(option)


class Check(QCheckBox):
    """Tk's Checkbutton over a Var: the box follows the Var; a click sets it and runs command."""

    def __init__(self, text, var: Var, command, parent=None):
        super().__init__(text, parent)
        self.var, self.command = var, command
        self._state = "normal"
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setChecked(bool(var.get()))
        var.changed.connect(self._follow)
        self.clicked.connect(self._clicked)

    def _follow(self, value):
        self.blockSignals(True)
        self.setChecked(bool(value))
        self.blockSignals(False)

    def _clicked(self, checked):
        self.var.set(bool(checked))
        self.command()

    def configure(self, state=None, **_options):
        if state is not None:
            self._state = state
            self.setEnabled(state != "disabled")

    config = configure

    def cget(self, option):
        if option == "state":
            return self._state
        if option == "text":
            return self.text()
        raise KeyError(option)

    def invoke(self):
        if self._state != "disabled":
            self.click()


class Scale(QSlider):
    """Tk's Scale: get/set, cget("to"), and command(value as text) on every change."""

    def __init__(self, low, high, value, command, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(low, high)
        self.setValue(value)  # before the command is connected: no call during construction
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setPageStep(10)
        self.valueChanged.connect(lambda v: command(str(v)))

    def get(self):
        return self.value()

    def set(self, value):
        self.setValue(round(float(value)))

    def cget(self, option):
        return {"to": self.maximum(), "from": self.minimum()}[option]

    def configure(self, state=None, **_options):
        if state is not None:
            self.setEnabled(state != "disabled")


class TuneButton(QAbstractButton):
    """One tune line: a round badge with its mark, the version's name and its state
    (OFF / ON / MAX). Tune is a station on the voice line: ON and plain listening fill
    voice green, MAX its own tune-MAX magenta; ink on fills. Violet stays final listen's."""

    FILLS = {None: RAISED, "listen": VOICE, "max": MAX, "voice": VOICE}

    def __init__(self, version, label, command, scale, parent=None):
        super().__init__(parent)
        self.version, self.label, self.mark = version, label, VERSION_MARKS[version]
        self.state_text, self.tone, self._state = "OFF", None, "normal"
        self.s = scale
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(round(46 * scale))
        self.setMinimumWidth(round(150 * scale))
        self.setAccessibleName(label)
        self.setText(label)
        self.clicked.connect(lambda: command(version))

    def sizeHint(self):
        return QSize(round(176 * self.s), round(46 * self.s))

    def show_state(self, text, tone, enabled):
        if (text, tone, enabled) != (self.state_text, self.tone, self._state != "disabled"):
            self.state_text, self.tone = text, tone
            self._state = "normal" if enabled else "disabled"
            self.setEnabled(enabled)
            self.setAccessibleDescription(text)
            self.update()

    def configure(self, state=None, text=None, **_options):
        if state is not None:
            self._state = state
            self.setEnabled(state != "disabled")
        if text is not None:
            self.state_text = text
        self.update()

    def cget(self, option):
        if option == "state":
            return self._state
        if option == "text":
            return self.state_text
        raise KeyError(option)

    __getitem__ = cget

    def invoke(self):
        if self._state != "disabled":
            self.click()

    keyed = False  # focus came from the keyboard: only then draw the focus ring

    def focusInEvent(self, event):
        self.keyed = event.reason() in (Qt.FocusReason.TabFocusReason,
                                        Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.keyed = False
        super().focusOutEvent(event)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        s = self.s
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        enabled = self.isEnabled()
        hot = self.underMouse() and enabled
        filled = self.tone is not None
        fill = self.FILLS[self.tone]
        if not enabled:
            fill = theme.mix(fill, BG, 0.5)
        elif hot and not filled:
            fill = HOVER
        p.setPen(_pen(TEXT, 1) if ((self.hasFocus() and self.keyed) or (hot and filled))
                 else Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(rect, radius, radius)
        ink = INK if filled else (TEXT if enabled else FAINT)
        quiet = INK if filled else (QUIET if enabled else FAINT)
        # The line badge: a paper ring on the ground at rest, an ink ring on a lit line.
        d = rect.height() - round(14 * s)
        badge = QRectF(rect.left() + round(7 * s), rect.top() + round(7 * s), d, d)
        p.setPen(_pen(ink, max(1.5, 2 * s)))
        p.setBrush(Qt.BrushStyle.NoBrush if filled else QColor(BG))
        p.drawEllipse(badge)
        p.setFont(theme.font(13 * s, "bold", tabular=True))
        p.setPen(QColor(ink))
        p.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), self.mark)
        p.setFont(theme.font(13 * s, "semibold"))
        right = rect.right() - round(16 * s)
        state_w = QFontMetricsF(p.font()).horizontalAdvance("MAX") + 2
        label_rect = QRectF(badge.right() + round(10 * s), rect.top(),
                            right - state_w - round(8 * s) - badge.right() - round(10 * s),
                            rect.height())
        p.drawText(label_rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                   QFontMetricsF(p.font()).elidedText(self.label, Qt.TextElideMode.ElideRight,
                                                      label_rect.width()))
        p.setFont(theme.font(13 * s, "bold", tabular=True))
        p.setPen(QColor(quiet))
        p.drawText(QRectF(right - state_w - 20 * s, rect.top(), state_w + 20 * s, rect.height()),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                   self.state_text)
        p.end()


class _Canvas(QWidget):
    """A painted area of the view; labels() reports the text it draws at its current size."""

    def __init__(self, paint, parent=None):
        super().__init__(parent)
        self._paint = paint
        self.texts: list[str] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.texts = []
        self._paint(p, self)
        p.end()

    def text(self, p, x, y, text, align=Qt.AlignmentFlag.AlignLeft, width=0.0):
        self.texts.append(text)
        _text(p, x, y, text, align, width)

    def labels(self) -> list[str]:
        """The text drawn now (renders offscreen, so it works while hidden too)."""
        if self.width() < 2 or self.height() < 2:
            return []
        image = QImage(self.width(), self.height(), QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(image)
        self.texts = []
        self._paint(p, self)
        p.end()
        return list(self.texts)


class _Station(_Canvas):
    def __init__(self, view, parent=None):
        super().__init__(view._draw, parent)
        self.view = view
        self.setMouseTracking(True)
        self.setMinimumHeight(round(220 * view.scale))

    def mouseMoveEvent(self, event):
        self.view._hover(event.position().x(), event.position().y())

    def leaveEvent(self, event):
        self.view._set_hover(False)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.view._click(event.position().x(), event.position().y())


class _Visibility(QObject):
    """Runs the frame timer only while the studio page is on screen."""

    def __init__(self, view):
        super().__init__(view.body)
        self.view = view

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show:
            self.view._resume()
        elif event.type() == QEvent.Type.Hide:
            self.view._pause()
        return False


def _panel(scale) -> QFrame:
    frame = QFrame()
    frame.setObjectName("StudioPanel")
    frame.setStyleSheet(f"QFrame#StudioPanel {{ background: {PANEL}; border: 1px solid {LINE};"
                        f" border-radius: {round(14 * scale)}px; }}")
    return frame


class SongView:
    def __init__(self, root, folder, mode: Mode, actions):
        if QApplication.instance() is None:
            raise RuntimeError("SongView needs a running QApplication")
        self.root = root
        root.title(f"{APP_NAME} · {mode.label}")
        icon = theme.asset("audio-tower.ico")
        if icon.exists():
            root.setWindowIcon(QIcon(str(icon)))
        screen = QApplication.primaryScreen()
        self.scale = s = max(1.0, screen.logicalDotsPerInch() / 96) if screen else 1.0
        px = lambda n: round(n * s)  # noqa: E731

        # State the shared controller writes; the station and the panels show it.
        self.timer = Var("00:00")
        self.status = Var("대기")
        self.rec_text = Var("")
        self.format_text = Var("")
        self.file_text = Var("")
        self.path_text = Var(str(folder))
        self.route_status = Var("")
        self.route_hint = Var("")
        self.key_hint = Var("")
        self.monitor_status = Var(LISTEN_OFF)
        self.mix = Var(True)  # 믹스: VER3's mixing and reverb on VER1, VER2 and SELF too
        self.out_of_key = Var(False)  # with a key: a held note outside it stays
        self.play_button = None
        self.folder_button = None
        self.local_index = self.cable_index = None
        self.autotune_version = 1
        self.autotune_level = 0
        self.manual_key = None

        self.body = body = QWidget()
        body.setObjectName("Page")
        columns = QHBoxLayout(body)
        columns.setContentsMargins(px(24), px(24), px(24), px(24))
        columns.setSpacing(px(16))

        # ---- stage: route, the record station, the tune lines --------------------------
        stage = QWidget()
        stage.setMinimumWidth(px(476))
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(0, 0, 0, 0)
        stage_layout.setSpacing(px(16))

        route = _panel(s)
        grid = QGridLayout(route)
        grid.setContentsMargins(px(20), px(18), px(20), px(16))
        grid.setHorizontalSpacing(px(10))
        grid.setVerticalSpacing(px(10))
        grid.setColumnMinimumWidth(0, px(40))
        grid.setColumnStretch(1, 1)
        grid.addWidget(Label("마이크", tone="quiet"), 0, 0)
        self.mic = Combo()
        grid.addWidget(self.mic, 0, 1)
        refresh = pill("새로고침", flat=True)
        self.refresh_button = Action(actions["refresh_devices"], "새로고침")
        self.refresh_button.attach(refresh)
        grid.addWidget(refresh, 0, 2)
        grid.addWidget(Label("출력", tone="quiet"), 1, 0)
        self.monitor_output = Combo()
        self.monitor_output.bind("<<ComboboxSelected>>",
                                 lambda event: actions["monitor_output_changed"]())
        grid.addWidget(self.monitor_output, 1, 1, 1, 2)
        routes = QHBoxLayout()
        routes.setSpacing(px(6))
        self.local_button = Button("내 이어폰", lambda: self._switch_output(False), role="voice")
        self.cable_button = Button("가상 마이크", lambda: self._switch_output(True), role="virtual")
        self.both_button = Button("동시", actions["both_outputs"], role="paper")
        for button in (self.local_button, self.cable_button, self.both_button):
            routes.addWidget(button)
        routes.addStretch(1)
        self.route_label = Label(var=self.route_status, kind="title")
        routes.addWidget(self.route_label)
        grid.addLayout(routes, 2, 0, 1, 3)
        hint = Label(var=self.route_hint, tone="quiet", kind="small")
        hint.setWordWrap(True)
        grid.addWidget(hint, 3, 0, 1, 3)
        stage_layout.addWidget(route)

        # Centre: the record station on the voice line; the station is the record button.
        self.canvas = _Station(self)
        self.start_button = Action(actions["start"])
        self.stop_button = Action(actions["stop"])
        self.stop_button.state = "disabled"
        for action in (self.start_button, self.stop_button):
            action.listeners.append(lambda _action: self.canvas.update())
        for var in (self.timer, self.status):
            var.changed.connect(lambda _value: self.canvas.update())
        self.hovered = False
        self.level = 0.0
        self.t = 0.0
        self.spin = 0.0
        self.line_since = None  # monotonic time the voice line started drawing in
        stage_layout.addWidget(self.canvas, 1)

        # Bottom: hear yourself, auto-tuned. The dry voice comes from the interface's Direct
        # Monitor, so each version's button both picks the tune level and turns listening on.
        tune = _panel(s)
        bar = QVBoxLayout(tune)
        bar.setContentsMargins(px(20), px(18), px(20), px(18))
        bar.setSpacing(0)
        self.listen_row = QWidget()
        line = QHBoxLayout(self.listen_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(px(8))
        self.listen_buttons = {}
        for version, label in VERSION_LABELS.items():
            button = TuneButton(version, label, actions["toggle_listen"], s)
            line.addWidget(button)
            self.listen_buttons[version] = button
        bar.addWidget(self.listen_row)
        bar.addSpacing(px(16))
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {LINE}; border: 0;")
        bar.addWidget(rule)
        bar.addSpacing(px(14))
        self.mix_box = Check("믹스  ·  VER1 · VER2 · SELF에 컴프 · EQ · 리버브 적용", self.mix,
                             lambda: actions["mix_changed"](self.mix.get()))
        bar.addWidget(self.mix_box)
        bar.addSpacing(px(12))
        # Beat key for the tuner: automatic, or the key/scale of the beat.
        keys = QHBoxLayout()
        keys.setSpacing(px(8))
        keys.addWidget(Label("비트 키", tone="quiet"))
        keys.addSpacing(px(4))
        self.key_box = Combo()
        self.key_box.setMinimumContentsLength(4)
        self.key_box.set_values(["자동", *NOTE_NAMES])
        self.key_box.current(0)
        keys.addWidget(self.key_box)
        self.scale_box = Combo()
        self.scale_box.setMinimumContentsLength(5)
        self.scale_box.set_values(["Minor", "Major"])
        self.scale_box.current(0)
        keys.addWidget(self.scale_box)
        keys.addSpacing(px(10))
        self.out_of_key_box = Check("키 밖 음 허용", self.out_of_key,
                                    lambda: actions["out_of_key_changed"](self.out_of_key.get()))
        keys.addWidget(self.out_of_key_box)
        keys.addStretch(1)
        bar.addLayout(keys)
        bar.addSpacing(px(6))
        keys_hint = Label(var=self.key_hint, tone="voice", kind="small")  # own line: the row is full
        bar.addWidget(keys_hint)
        self._key_action = actions["key_changed"]
        for box in (self.key_box, self.scale_box):
            box.bind("<<ComboboxSelected>>", lambda event: self._key_action(self.selected_key()))
        bar.addSpacing(px(14))
        # A shared gain follows the active output.
        volume = QHBoxLayout()
        volume.setSpacing(px(12))
        self.volume_label = Label("출력 음량", tone="quiet")
        self.volume_label.setMinimumWidth(px(64))
        volume.addWidget(self.volume_label)
        self.monitor_volume = Scale(0, 200, 100, actions["monitor_volume"])
        polish(self.monitor_volume, role="voice")
        volume.addWidget(self.monitor_volume, 1)
        self.monitor_volume_text = Label("100%")
        self.monitor_volume_text.setFont(theme.font(13 * s, "semibold", tabular=True))
        self.monitor_volume_text.setAlignment(Qt.AlignmentFlag.AlignRight
                                              | Qt.AlignmentFlag.AlignVCenter)
        self.monitor_volume_text.setFixedWidth(px(48))
        volume.addWidget(self.monitor_volume_text)
        bar.addLayout(volume)
        bar.addSpacing(px(10))
        status = Label(var=self.monitor_status, tone="quiet", kind="small")
        status.setWordWrap(True)
        bar.addWidget(status)
        stage_layout.addWidget(tune)
        self.set_listen(1, 0, False, False)
        columns.addWidget(stage, 5)

        # ---- pitch: the note being sung, and where the tuner puts it --------------------
        # Its own column between the stage and the takes, full height: more notes fit.
        pitch = _panel(s)
        pitch.setMinimumWidth(px(340))
        pitch_layout = QVBoxLayout(pitch)
        pitch_layout.setContentsMargins(px(20), px(18), px(8), px(10))
        pitch_layout.setSpacing(px(6))
        pitch_layout.addWidget(Label("음정", kind="title"))
        self.pitch_canvas = _Canvas(self._draw_pitch)
        pitch_layout.addWidget(self.pitch_canvas, 1)
        self.pitch_history = collections.deque(maxlen=PITCH_POINTS)  # (sung midi, target midi)
        self.pitch_now = None      # describe_pitch() of the last voiced moment
        self.pitch_target = None
        self.pitch_quiet = 0       # polls since the voice was last pitched
        self.pitch_live = False
        self.pitch_center = 57.0   # graph centre (midi), follows the singer smoothly
        columns.addWidget(pitch, 3)

        # ---- takes ----------------------------------------------------------------------
        self.library = SongTakes(s)
        self.library.frame.setMinimumWidth(px(320))
        self.open_folder_button = Action(actions["open_folder"], "폴더")
        self.open_folder_button.attach(self.library.folder_button)
        columns.addWidget(self.library.frame, 3)

        root.setCentralWidget(body)
        self._size_window(root)
        self.frame_timer = QTimer(body)
        self.frame_timer.setInterval(FRAME_MS)
        self.frame_timer.timeout.connect(self._tick)
        self._visibility = _Visibility(self)
        body.installEventFilter(self._visibility)
        if body.isVisible():
            self.frame_timer.start()
        if hasattr(root, "on_destroy"):
            root.on_destroy(self._cancel_tick)

    def _size_window(self, root):
        """Wide enough that the stage leads; clamped to the screen like the Tk window."""
        s = self.scale
        screen = root.screen() or QApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        width, height = round(1840 * s), round(940 * s)
        if area is not None and area.width() > 0:
            width, height = min(width, area.width() - 16), min(height, area.height() - 40)
            root.setMinimumSize(min(area.width() - 16, round(1180 * s)),
                                min(area.height() - 80, round(620 * s)))
            root.resize(width, height)
            root.move(area.left() + (area.width() - width) // 2,
                      area.top() + (area.height() - height) // 2)
        else:
            root.resize(width, height)

    # ---- frames ---------------------------------------------------------------------------
    def _resume(self):
        if not self.frame_timer.isActive():
            self.frame_timer.start()

    def _pause(self):
        self.frame_timer.stop()

    def _cancel_tick(self):
        try:
            self.frame_timer.stop()
        except RuntimeError:
            pass  # already deleted with the window

    def _tick(self):
        try:
            self.t += FRAME_MS / 1000
            recording = self.stop_button.state != "disabled"
            self.spin += (FRAME_MS / 1000) * (1.6 if recording else 0.25)
            if self.body.isVisible():
                self.canvas.update()
                self.pitch_canvas.update()
        except RuntimeError:
            pass  # The window is closing.

    # ---- route ----------------------------------------------------------------------------
    def _switch_output(self, cable):
        index = self.cable_index if cable else self.local_index
        if index is not None:
            self.monitor_output.current(index)
            self.monitor_output.event_generate("<<ComboboxSelected>>")

    def set_route(self, local, cable, idle, live, virtual, dual):
        self.local_index, self.cable_index = local, cable
        current = self.monitor_output.current()
        for button, index in ((self.local_button, local), (self.cable_button, cable)):
            selected = index is not None and (dual or index == current)
            button.configure(state="normal" if idle and index is not None else "disabled")
            set_on(button, selected, button.isEnabled())
        self.both_button.configure(
            state="normal" if idle and local is not None and cable is not None else "disabled")
        set_on(self.both_button, dual, self.both_button.isEnabled())
        if dual:
            status = "동시 출력 중" if live else "동시 대기"
            hint = "내 출력과 가상 마이크에 같은 목소리를 보냅니다."
        elif current < 0:
            status, hint = "출력 없음", "장치를 연결한 뒤 새로고침하세요."
        elif virtual:
            status = "송출 중" if live else "송출 대기"
            hint = ("음성 채팅 입력  ·  CABLE Output 또는 기본 통신 장치"
                    if current == cable else "가상 마이크에는 일반 CABLE Input을 선택하세요.")
        else:
            status = "듣는 중" if live else "듣기 대기"
            hint = ("가상 마이크를 쓰려면 VB-CABLE을 연결하고 새로고침하세요."
                    if cable is None else "출력에서 이어폰을 고르면 이 창을 닫을 때까지 기억합니다.")
        self.route_status.set(status)
        tone = ("virtual" if virtual and not dual else "voice") if live else "paper"
        if self.route_label.property("tone") != tone:
            polish(self.route_label, tone=tone)
        self.route_hint.set(hint)
        self.volume_label.configure(text="공통 음량" if dual else "송출 음량" if virtual else "듣기 음량")

    # ---- the listen buttons the controller drives -------------------------------------------
    def set_listen(self, version: int, level: int, listening: bool, enabled: bool) -> None:
        """Version ``version`` at OFF / ON / MAX; the other versions show OFF. Level 0 while
        listening = plain listening (only when the tuner DLL is missing)."""
        self.autotune_version, self.autotune_level = version, level
        for number, button in self.listen_buttons.items():
            mine = number == version
            plain = mine and listening and not level
            shown = level if mine else 0
            text = "ON" if plain else {0: "OFF", 1: "ON", 2: "MAX"}[shown]
            tone = "voice" if plain else {0: None, 1: "listen", 2: "max"}[shown]
            button.show_state(text, tone, enabled)
        self.canvas.update()

    def selected_key(self):
        index = self.key_box.current()
        if index <= 0:
            return None
        return (index - 1, self.scale_box.current() == 0)

    def set_key(self, key, enabled: bool) -> None:
        self.key_box.current(0 if key is None else key[0] + 1)
        if key is not None:
            self.scale_box.current(0 if key[1] else 1)
        self.key_box.configure(state="readonly" if enabled else "disabled")
        # Scale only matters once a key is chosen.
        self.scale_box.configure(state="readonly" if enabled and key is not None else "disabled")
        self.out_of_key_box.configure(state="normal" if enabled and key is not None else "disabled")
        self.manual_key = key

    def show_notes_in_use(self, major_tonic) -> None:
        """Auto mode: show the key the tuner detected so it can be matched to the beat."""
        manual = self.manual_key
        if manual is not None:
            self.key_hint.set(scale_notes(manual))  # what the tuner will actually use
        elif not self.autotune_level:
            self.key_hint.set("")
        elif major_tonic is None:
            self.key_hint.set("")
        elif major_tonic < 0:
            # VER2/VER3 never detect a key: automatic is always chromatic for them.
            chromatic = self.autotune_level == 1 or self.autotune_version != 1
            self.key_hint.set("반음 단위" if chromatic else "키 듣는 중…")
        else:
            self.key_hint.set("감지: " + notes_name(major_tonic))

    def show_pitch(self, sample) -> None:
        """~20x/s from the controller: (detected Hz, target Hz, confidence), or None when the
        microphone is not being analysed (monitoring off)."""
        live = sample is not None
        if live and not self.pitch_live:
            self.line_since = time.monotonic()  # the voice line draws in
        self.pitch_live = live
        if sample is None:
            self.pitch_history.clear()
            self.pitch_now = self.pitch_target = None
            return
        detected, target, _ = sample
        info = describe_pitch(detected)
        if info is None:
            self.pitch_quiet += 1
            self.pitch_history.append((None, None))
            return
        self.pitch_now = info
        self.pitch_target = describe_pitch(target)
        self.pitch_quiet = 0
        self.pitch_history.append((info["exact"],
                                   self.pitch_target["midi"] if self.pitch_target else None))

    def show_level(self, peak: float) -> None:
        self.level = max(peak, self.level * 0.85)

    # ---- the record station ---------------------------------------------------------------
    def _geometry(self):
        w, h = self.canvas.width(), self.canvas.height()
        s = self.scale
        r = max(36 * s, min(w * 0.30, (h - 76 * s) / 2))
        return w / 2, h / 2 - 6 * s, r

    def _inside(self, x, y):
        cx, cy, r = self._geometry()
        return math.hypot(x - cx, y - cy) <= r

    def _ready(self):
        return self.start_button.state != "disabled" or self.stop_button.state != "disabled"

    def _set_hover(self, value):
        value = bool(value) and self._ready()
        if value != self.hovered:
            self.hovered = value
            self.canvas.setCursor(Qt.CursorShape.PointingHandCursor if value
                                  else Qt.CursorShape.ArrowCursor)
            self.canvas.update()

    def _hover(self, x, y):
        self._set_hover(self._inside(x, y))

    def _click(self, x, y):
        if not self._inside(x, y):
            return
        if self.stop_button.state != "disabled":
            self.stop_button.invoke()
        else:
            self.start_button.invoke()

    def stage_title(self) -> str:
        if not self.autotune_level:
            return ""
        return STAGE_TITLES[self.autotune_version] + ("   M A X" if self.autotune_level == 2 else "")

    def _draw(self, p: QPainter, c: _Canvas):
        w, h = c.width(), c.height()
        if w < 2 or h < 2:
            return
        s = self.scale
        p.fillRect(QRectF(0, 0, w, h), QColor(BG))
        cx, cy, r = self._geometry()
        recording = self.stop_button.state != "disabled"
        ready = self._ready()

        # The voice line runs through the station: drawn in when listening starts, greyed
        # with a dashed centre while it is out of service.
        width = max(4.0, 6 * s)
        if self.pitch_live:
            grow = 1.0
            if self.line_since is not None:
                k = min(1.0, (time.monotonic() - self.line_since) / DRAW_IN)
                grow = 1 - (1 - k) ** 3
            p.setPen(_pen(TRACK, width, Qt.PenCapStyle.FlatCap))
            p.drawLine(QPointF(0, cy), QPointF(w, cy))
            p.setPen(_pen(VOICE, width, Qt.PenCapStyle.FlatCap))
            p.drawLine(QPointF(0, cy), QPointF(w * grow, cy))
        else:
            p.setPen(_pen(TRACK, width, Qt.PenCapStyle.FlatCap))
            p.drawLine(QPointF(0, cy), QPointF(w, cy))
            dash = QPen(QColor(BG), max(1.5, 2 * s), Qt.PenStyle.CustomDashLine,
                        Qt.PenCapStyle.FlatCap)
            dash.setDashPattern([3, 3])
            p.setPen(dash)
            p.drawLine(QPointF(0, cy), QPointF(w, cy))

        # The station: a transfer station's double ring, red while recording.
        if recording:
            ring = RED
        elif ready:
            ring = "#ffffff" if self.hovered else TEXT
        else:
            ring = TRACK
        stroke = max(4.0, r * 0.05)
        p.setPen(_pen(ring, stroke))
        p.setBrush(QColor(BG))
        p.drawEllipse(QPointF(cx, cy), r, r)
        live = min(1.0, self.level ** 0.5) if self.pitch_live else 0.0
        inner = r - stroke * 2.4
        p.setPen(_pen(ring, stroke * (1 + 0.6 * live)))
        p.setBrush(QColor(theme.mix(BG, HOVER, 0.6)) if self.hovered and not recording
                   else QColor(BG))
        p.drawEllipse(QPointF(cx, cy), inner, inner)

        # Inside: the clock in tabular figures and what a tap does.
        big = max(28.0, min(64.0 * s, r * 0.34))
        p.setFont(theme.font(big, "semibold", tabular=True))
        p.setPen(QColor(TEXT if ready else QUIET))
        c.text(p, cx, cy - big * 0.18, self.timer.get(), Qt.AlignmentFlag.AlignHCenter, inner * 2)
        small = theme.font(13 * s, "semibold")
        p.setFont(small)
        label = "탭해서 멈추기" if recording else ("탭해서 녹음" if ready else self.status.get())
        ly = cy + big * 0.55 + 12 * s
        lw = QFontMetricsF(small).horizontalAdvance(label)
        dot = 4 * s
        show_dot = ready and (not recording or (self.t % 1.0) < 0.6)
        if show_dot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(RED))
            p.drawEllipse(QPointF(cx - lw / 2 - dot - 4 * s, ly), dot, dot)
        p.setPen(QColor(RED if recording else QUIET))
        c.text(p, cx + (dot + 4 * s) / 2 if ready else cx, ly, label,
               Qt.AlignmentFlag.AlignHCenter, inner * 1.8)

        # The tune that feeds the station rides on the voice line as its badge, where the
        # line enters the ring. Below the ring: the controller's status.
        if self.autotune_level and self.autotune_version in VERSION_MARKS:
            fill = QColor(MAX if self.autotune_level == 2 else VOICE)
            br = 13 * s
            bx = cx - r - 34 * s
            p.setPen(QPen(QColor(BG), 3 * s))
            p.setBrush(fill)
            p.drawEllipse(QPointF(bx, cy), br, br)
            p.setFont(theme.font(13 * s, "bold"))
            p.setPen(QColor(INK))
            c.text(p, bx, cy, VERSION_MARKS[self.autotune_version],
                   Qt.AlignmentFlag.AlignHCenter, 2 * br)
        status = self.status.get()
        if ready and status:
            p.setFont(theme.font(13 * s, "regular"))
            p.setPen(QColor(RED if status.startswith(CLIPPING) else QUIET))
            c.text(p, cx, cy + r + 22 * s, status, Qt.AlignmentFlag.AlignHCenter, w)

    # ---- the pitch tracks -----------------------------------------------------------------
    def _draw_pitch(self, p: QPainter, c: _Canvas):
        w, h = c.width(), c.height()
        if w < 2 or h < 2:
            return
        s = self.scale
        p.fillRect(QRectF(0, 0, w, h), QColor(PANEL))
        small = theme.font(12 * s, "regular")
        if not self.pitch_live:
            p.setFont(theme.font(13 * s, "regular"))
            p.setPen(QColor(QUIET))
            message = "튠을 켜면\n지금 부르는 음이 여기 보여요"
            c.texts.append(message)
            p.drawText(QRectF(0, 0, w - 12 * s, h), int(Qt.AlignmentFlag.AlignCenter), message)
            return
        tuned = self.autotune_level != 0
        accent = MAX if self.autotune_level == 2 else VOICE
        x = 0.0
        # Top: the note in words.
        now, fresh = self.pitch_now, self.pitch_quiet < 6  # hold ~0.3 s through breaths
        if now is not None:
            p.setFont(theme.font(24 * s, "bold"))
            p.setPen(QColor(TEXT if fresh else FAINT))
            c.text(p, x, 20 * s, now["label"])
            p.setFont(small)
            p.setPen(QColor(QUIET))
            c.text(p, x, 50 * s, f"{now['letter']}  ·  {now['hz']:.0f} Hz")
            off = abs(now["cents"])
            tone = VOICE if off <= 10 else (theme.AMBER if off > 25 else TEXT)
            p.setPen(QColor(tone if fresh else FAINT))
            c.text(p, x, 70 * s, f"{now['cents']:+d}센트  ·  {now['advice']}")
            if tuned and self.pitch_target is not None:
                target = PITCH_TARGETS[self.autotune_version]
                p.setFont(theme.font(12 * s, "semibold"))
                p.setPen(QColor(accent if fresh else FAINT))
                c.text(p, x, 92 * s, f"→ {target}: {self.pitch_target['label']}")
        else:
            p.setFont(theme.font(13 * s, "regular"))
            p.setPen(QColor(QUIET))
            c.text(p, x, 44 * s, "소리를 내 보세요")
        # Below: scrolling tracks, one labelled row per semitone.
        x0, x1 = 0.0, w - 12 * s
        top, bottom = 118 * s, h - 10 * s
        if bottom - top < 80 * s or x1 - x0 < 120 * s:
            return
        span = max(5, min(12, int((bottom - top) / (ROW_MIN * s) / 2)))
        sung = [m for m, _ in list(self.pitch_history)[-30:] if m is not None]
        if sung:
            middle = sorted(sung)[len(sung) // 2]
            self.pitch_center += (middle - self.pitch_center) * 0.12
        lo, hi = round(self.pitch_center) - span, round(self.pitch_center) + span
        row = (bottom - top) / (hi - lo)

        def y(m):
            return top + (hi - min(max(m, lo - 0.5), hi + 0.5)) * row

        label_w = 84 * s
        target_now = self.pitch_target["midi"] if (self.pitch_target and fresh) else None
        if target_now is not None and lo <= target_now <= hi:
            band = theme.mix(PANEL, accent if tuned else TEXT, 0.16 if tuned else 0.07)
            p.fillRect(QRectF(x0 + label_w - 6 * s, y(target_now) - row / 2,
                              x1 - x0 - label_w + 6 * s, row), QColor(band))
        p.setFont(small)
        for m in range(lo, hi + 1):
            natural = "#" not in SOLFEGE[m % 12]
            p.setPen(_pen(theme.mix(PANEL, TEXT, 0.13 if natural else 0.06), 1,
                          Qt.PenCapStyle.FlatCap))
            p.drawLine(QPointF(x0 + label_w, y(m)), QPointF(x1, y(m)))
            # Every semitone is named; the black-key ones a little dimmer.
            p.setPen(QColor(QUIET if natural else theme.mix(PANEL, QUIET, 0.62)))
            c.text(p, x0, y(m), note_label(m))
        points = list(self.pitch_history)
        step = (x1 - (x0 + label_w)) / PITCH_POINTS

        def px(i):
            return x1 - (len(points) - 1 - i) * step

        def runs(index, joined):
            """Polylines through consecutive points that belong together."""
            path, started = QPainterPath(), False
            for i in range(len(points)):
                value = points[i][index]
                if value is None:
                    started = False
                    continue
                if started and joined(points[i - 1][index], value):
                    path.lineTo(px(i), y(value))
                else:
                    path.moveTo(px(i), y(value))
                    started = True
            return path

        # Target: where the tuner puts the voice, a paper line (a faint guide when it is off).
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(TEXT if tuned else theme.mix(PANEL, TEXT, 0.28), max(3.0, 4 * s)))
        p.drawPath(runs(1, lambda a, b: a is not None and a == b))
        # The voice itself, on the green line.
        p.setPen(_pen(VOICE, max(2.0, 2.5 * s)))
        p.drawPath(runs(0, lambda a, b: a is not None and abs(a - b) < 3))
        if points and points[-1][0] is not None:
            p.setPen(_pen(TEXT, max(1.5, 2 * s)))
            p.setBrush(QColor(VOICE))
            p.drawEllipse(QPointF(x1, y(points[-1][0])), 5 * s, 5 * s)
