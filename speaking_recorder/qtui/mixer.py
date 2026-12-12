"""The mix window: a studio take and the MR recorded with it, each on its own line.

Per track: volume, mute (M), solo (S) and a waveform on the shared timeline (click to
seek). Below: the sync nudge for the voice. Export writes the mix as one WAV.
The voice runs on the green line; the MR came from the browser, so it runs on Chrome's blue.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.mix import MAX_VOLUME, RATE, SYNC_RANGE_MS, Mix, Player
from ..core.takes import backing_track
from ..ui.dialogs import filedialog, messagebox
from . import theme
from .kit import pill, set_on
from .theme import BG, CHROME, FAINT, INK, LINE, PANEL, TEXT, TRACK, VOICE, polish

MR_COLOR = CHROME
TRACKS = (("voice", "목소리", VOICE), ("mr", "MR", MR_COLOR))
ROLES = {"voice": "voice", "mr": "chrome"}
SAVE_DELAY_MS = 600
TICK_MS = 40


class _KeyFocus:
    """Draw the focus ring only when focus came from the keyboard."""

    keyed = False

    def focusInEvent(self, event):
        self.keyed = event.reason() in (Qt.FocusReason.TabFocusReason,
                                        Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.keyed = False
        super().focusOutEvent(event)


class Fader(_KeyFocus, QWidget):
    """A flat line slider: the groove, the part filled from ``origin`` in the line colour,
    a paper knob. Click or drag to set, wheel to step, double-click for ``default``."""

    def __init__(self, low, high, command, color, length, scale, origin=None, default=None,
                 step=1, parent=None):
        super().__init__(parent)
        self.low, self.high, self.command, self.color, self.step = low, high, command, color, step
        self.origin = low if origin is None else origin
        self.default = self.origin if default is None else default
        self.value = self.default
        self.scale = scale
        self.setMinimumWidth(length)
        self.setFixedHeight(round(24 * scale))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self):
        return QSize(self.minimumWidth(), round(24 * self.scale))

    def get(self):
        return self.value

    def set(self, value):
        self.value = round(min(max(value, self.low), self.high))
        self.update()
        self.command(self.value)

    def _span(self):
        pad = round(9 * self.scale)
        return pad, max(pad + 1, self.width() - pad)

    def _x(self, value):
        left, right = self._span()
        return left + (value - self.low) / (self.high - self.low) * (right - left)

    def _pointer(self, x):
        left, right = self._span()
        self.set(self.low + (x - left) / (right - left) * (self.high - self.low))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._pointer(event.position().x())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._pointer(event.position().x())

    def mouseDoubleClickEvent(self, _event):
        self.set(self.default)

    def wheelEvent(self, event):
        self.set(self.value + (self.step if event.angleDelta().y() > 0 else -self.step))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self.set(self.value + self.step)
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self.set(self.value - self.step)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        s = self.scale
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = self.height() / 2
        left, right = self._span()
        width = max(4.0, 5 * s)
        p.setPen(QPen(QColor(TRACK), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(left, middle), QPointF(right, middle))
        x = self._x(self.value)
        p.setPen(QPen(QColor(self.color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(self._x(self.origin), middle), QPointF(x, middle))
        r = 8 * s
        p.setPen(QPen(QColor(VOICE), 2) if self.hasFocus() and self.keyed else Qt.PenStyle.NoPen)
        p.setBrush(QColor(TEXT))
        p.drawEllipse(QPointF(x, middle), r, r)
        p.end()


class Waveform(QWidget):
    """One track's peaks on the shared timeline, with the playhead. Click to seek."""

    def __init__(self, window, key, scale, parent=None):
        super().__init__(parent)
        self.window, self.key, self.scale = window, key, scale
        self._wave = None
        self.setMinimumHeight(round(64 * scale))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window.seek_click(self, event.position().x())

    def paintEvent(self, _event):
        s, w, h = self.scale, self.width(), self.height()
        if w < 4 or h < 4:
            return
        ratio = self.devicePixelRatioF()
        if self._wave is None or self._wave[0] != (w, h, ratio):
            self._wave = (w, h, ratio), self._render_wave(w, h, ratio)
        p = QPainter(self)
        p.drawPixmap(0, 0, self._wave[1])
        inset = round(6 * s)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Playhead: a paper line.
        length = self.window.mix.length() or 1
        x = inset + min(self.window.player.position / length, 1.0) * (w - 2 * inset)
        p.setPen(QPen(QColor(TEXT), max(1.5, 2 * s)))
        p.drawLine(QPointF(x, 4 * s), QPointF(x, h - 4 * s))
        p.end()

    def _render_wave(self, w, h, ratio):
        """Only the playhead changes between ticks. Cache one raster per track."""
        s = self.scale
        pixmap = QPixmap(self.size() * ratio)
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BG))
        p.drawRoundedRect(QRectF(0, 0, w, h), 8 * s, 8 * s)
        gain = self.window.mix.settings.gains()[0 if self.key == "voice" else 1]
        color = dict((k, c) for k, _, c in TRACKS)[self.key] if gain else FAINT
        step = max(2, round(3 * s))
        inset = round(6 * s)
        peaks = self.window.mix.peaks(self.key, max(1, (w - 2 * inset) // step))
        top = max(peaks, default=0.0)
        middle, reach = h / 2, h / 2 - 8 * s
        bars = QPainterPath()
        bar = max(1.0, step - 1.0)
        for column, peak in enumerate(peaks):
            if peak <= 0 or not top:
                continue
            half = max(1.0, peak / top * reach)
            x = inset + column * step
            bars.addRoundedRect(QRectF(x, middle - half, bar, half * 2), bar / 2, bar / 2)
        p.setBrush(QColor(color))
        p.drawPath(bars)
        p.end()
        return pixmap


class PlayButton(_KeyFocus, QAbstractButton):
    """The transport: a paper disc with a drawn play triangle or pause bars."""

    def __init__(self, scale, parent=None):
        super().__init__(parent)
        self.scale = scale
        self.playing = False
        size = round(40 * scale)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("재생")

    def sizeHint(self):
        return QSize(self.width(), self.height())

    def set_playing(self, playing):
        if playing != self.playing:
            self.playing = playing
            self.setAccessibleName("일시정지" if playing else "재생")
            self.update()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        s = self.scale
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(VOICE), 2) if self.hasFocus() and self.keyed else Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff" if self.underMouse() else TEXT))
        p.drawEllipse(rect)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(INK))
        c = rect.center()
        if self.playing:
            bar_w, bar_h, gap = 4 * s, 14 * s, 3 * s
            p.drawRoundedRect(QRectF(c.x() - gap - bar_w, c.y() - bar_h / 2, bar_w, bar_h), 1, 1)
            p.drawRoundedRect(QRectF(c.x() + gap, c.y() - bar_h / 2, bar_w, bar_h), 1, 1)
        else:
            k = 7 * s
            path = QPainterPath(QPointF(c.x() - k * 0.6, c.y() - k))
            path.lineTo(QPointF(c.x() + k, c.y()))
            path.lineTo(QPointF(c.x() - k * 0.6, c.y() + k))
            path.closeSubpath()
            p.drawPath(path)
        p.end()


class _Window(QDialog):
    def __init__(self, owner, parent):
        super().__init__(parent)
        self.owner = owner
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setModal(False)
        self.setObjectName("MixWindow")
        self.setStyleSheet(f"QDialog#MixWindow {{ background: {PANEL}; }}")

    def title(self):
        return self.windowTitle()

    def closeEvent(self, event):
        event.accept()
        self.owner.close()


def clock(frames: int) -> str:
    seconds = int(frames // RATE)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _small_pill(text, command, s):
    button = pill(text, command)
    size = round(30 * s)
    button.setFixedSize(size, size)
    button.setStyleSheet(f"QPushButton {{ min-height: {size}px; max-height: {size}px;"
                         f" border-radius: {size // 2}px; padding: 0; font-size: {round(12 * s)}px; }}")
    return button


class MixerWindow:
    def __init__(self, parent, take: Path, audio, scale=1.0):
        """Raises OSError/ValueError when the take or its MR cannot be read."""
        self.take = take
        when = datetime.fromtimestamp(take.stat().st_mtime)
        self.mix = Mix(take)
        self.player = Player(audio, self.mix)
        self.scale = s = scale
        self.on_exported = lambda path: None
        self.on_closed = lambda: None
        self.closed = False
        self.ready = False  # no saving while the faders take their first values
        self.audible = {}
        px = lambda n: round(n * s)  # noqa: E731

        self.window = window = _Window(self, parent if isinstance(parent, QWidget) else None)
        window.setWindowTitle(f"믹스 · {when:%m월 %d일 %H:%M}")
        window.resize(px(880), px(440))
        window.setMinimumSize(px(600), px(380))
        self.save_timer = QTimer(window)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.save)
        space = QShortcut(QKeySequence(Qt.Key.Key_Space), window)
        space.activated.connect(self.toggle)

        outer = QVBoxLayout(window)
        outer.setContentsMargins(px(28), px(22), px(28), px(20))
        outer.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(px(12))
        self.play_button = PlayButton(s)
        self.play_button.clicked.connect(self.toggle)
        head.addWidget(self.play_button)
        title = QLabel("믹스")
        polish(title, kind="title")
        head.addWidget(title)
        self.time = QLabel("")
        self.time.setFont(theme.font(15 * s, "semibold", tabular=True))
        polish(self.time, tone="quiet")
        head.addWidget(self.time)
        head.addStretch(1)
        self.status = QLabel("")
        polish(self.status, tone="quiet", kind="small")
        head.addWidget(self.status)
        self.export_button = pill("내보내기", self.export, role="paper", on=True)
        head.addWidget(self.export_button)
        outer.addLayout(head)
        outer.addSpacing(px(18))

        grid = QGridLayout()
        grid.setHorizontalSpacing(px(8))
        grid.setVerticalSpacing(px(10))
        grid.setColumnStretch(3, 1)
        self.canvases, self.mute_buttons, self.solo_buttons = {}, {}, {}
        self.volume_scales, self.volume_texts = {}, {}
        for row, (key, label, color) in enumerate(TRACKS):
            grid.setRowStretch(row, 1)
            name = QLabel(label)
            name.setFont(theme.font(13 * s, "semibold"))
            name.setStyleSheet(f"color: {color};")
            name.setFixedWidth(px(52))
            grid.addWidget(name, row, 0)
            mute = _small_pill("M", lambda k=key: self.toggle_flag(k, "mute"), s)
            mute.setToolTip("음소거")
            grid.addWidget(mute, row, 1)
            solo = _small_pill("S", lambda k=key: self.toggle_flag(k, "solo"), s)
            solo.setToolTip("솔로")
            grid.addWidget(solo, row, 2)
            canvas = Waveform(self, key, s)
            grid.addWidget(canvas, row, 3)
            volume = Fader(0, round(MAX_VOLUME * 100),
                           lambda value, k=key: self.volume_changed(k, value), color,
                           px(150), s, default=100, step=5)
            grid.addWidget(volume, row, 4)
            text = QLabel("")
            text.setFont(theme.font(13 * s, "semibold", tabular=True))
            text.setFixedWidth(px(48))
            text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(text, row, 5)
            self.canvases[key], self.mute_buttons[key], self.solo_buttons[key] = canvas, mute, solo
            self.volume_scales[key], self.volume_texts[key] = volume, text
        grid.setColumnMinimumWidth(2, px(30) + px(10))
        outer.addLayout(grid, 1)
        outer.addSpacing(px(16))
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {LINE}; border: 0;")
        outer.addWidget(rule)
        outer.addSpacing(px(14))

        sync = QHBoxLayout()
        sync.setSpacing(px(10))
        sync_label = QLabel("싱크")
        sync_label.setFont(theme.font(13 * s, "semibold"))
        sync_label.setFixedWidth(px(52))
        sync.addWidget(sync_label)
        before = QLabel("목소리 앞으로")
        polish(before, tone="quiet")
        sync.addWidget(before)
        self.sync_scale = Fader(-SYNC_RANGE_MS, SYNC_RANGE_MS, self.sync_changed, VOICE,
                                px(300), s, origin=0, step=5)
        sync.addWidget(self.sync_scale, 1)
        after = QLabel("뒤로")
        polish(after, tone="quiet")
        sync.addWidget(after)
        self.sync_text = QLabel("")
        self.sync_text.setFont(theme.font(13 * s, "semibold", tabular=True))
        self.sync_text.setFixedWidth(px(64))
        self.sync_text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sync.addWidget(self.sync_text)
        outer.addLayout(sync)
        # Set the faders once every widget their commands touch exists.
        for key, _, _ in TRACKS:
            self.volume_scales[key].set(round(getattr(self.mix.settings, key) * 100))
        self.sync_scale.set(round(self.mix.settings.sync_ms))
        self.ready = True
        outer.addSpacing(px(12))
        hint = QLabel("파형 클릭: 그 위치부터 재생  ·  Space: 재생/일시정지  ·  "
                      "슬라이더 더블클릭: 기본값  ·  목소리가 늦게 들리면 싱크를 앞으로")
        polish(hint, tone="quiet", kind="small")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        self.paint_buttons()
        self.tick_timer = QTimer(window)
        self.tick_timer.setInterval(TICK_MS)
        self.tick_timer.timeout.connect(self.tick)
        self.show_time()
        window.show()
        window.raise_()
        window.activateWindow()

    # ---- settings -----------------------------------------------------------------
    def schedule_save(self):
        if not self.ready:
            return
        self.save_timer.start(SAVE_DELAY_MS)

    def save(self):
        self.save_timer.stop()
        try:
            self.mix.save()
        except OSError:
            self.status.setText("설정을 저장하지 못했어요")

    def volume_changed(self, key, value):
        percent = int(float(value))
        setattr(self.mix.settings, key, percent / 100)
        self.volume_texts[key].setText(f"{percent}%")
        self.refresh_tracks()
        self.schedule_save()

    def toggle_flag(self, key, flag):
        name = f"{key}_{flag}"
        setattr(self.mix.settings, name, not getattr(self.mix.settings, name))
        self.paint_buttons()
        self.refresh_tracks()
        if flag == "mute":
            self.schedule_save()

    def sync_changed(self, value):
        ms = int(float(value))
        self.mix.settings.sync_ms = float(ms)
        self.sync_text.setText(f"{ms:+d} ms")
        for key, _, _ in TRACKS:
            self.draw(key)
        self.schedule_save()

    def paint_buttons(self):
        """Mute lights paper (the line is out of service); solo lights the track's own line."""
        settings = self.mix.settings
        for key, _, _ in TRACKS:
            set_on(self.mute_buttons[key], getattr(settings, f"{key}_mute"), role="paper")
            set_on(self.solo_buttons[key], getattr(settings, f"{key}_solo"), role=ROLES[key])

    def refresh_tracks(self):
        """Redraw a track whose waveform flips between heard and silent."""
        for key, gain in zip(("voice", "mr"), self.mix.settings.gains(), strict=True):
            if self.audible.get(key) != bool(gain):
                self.draw(key)

    # ---- waveforms and playhead -----------------------------------------------------
    def draw(self, key):
        canvas = self.canvases[key]
        canvas._wave = None  # sync, mute or solo changed the displayed waveform
        gain = self.mix.settings.gains()[0 if key == "voice" else 1]
        self.audible[key] = bool(gain)
        canvas.update()

    def move_playhead(self):
        for canvas in self.canvases.values():
            canvas.update()

    def seek_click(self, canvas, x):
        width = canvas.width() or 1
        self.player.seek(min(max(x / width, 0.0), 1.0) * self.mix.length())
        self.move_playhead()
        self.show_time()

    def show_time(self):
        self.time.setText(f"{clock(self.player.position)} / {clock(self.mix.length())}")

    def tick(self):
        if self.player.ended():
            self.tick_timer.stop()
            self.play_button.set_playing(False)
        self.show_time()
        self.move_playhead()

    # ---- transport, export, close ----------------------------------------------------
    def toggle(self):
        if self.player.playing:
            self.player.pause()
            self.tick_timer.stop()
            self.tick()
            self.play_button.set_playing(False)
            return
        try:
            self.player.play()
        except Exception as exc:
            messagebox.showerror("재생 실패", str(exc), parent=self.window)
            return
        self.play_button.set_playing(True)
        self.tick_timer.start()

    def export(self):
        chosen = filedialog.asksaveasfilename(
            parent=self.window, title="믹스 내보내기", initialdir=str(self.take.parent),
            initialfile=f"{self.take.stem}_mix.wav", defaultextension=".wav",
            filetypes=[("WAV 파일", "*.wav")])
        if not chosen:
            return
        destination = Path(chosen)
        if destination.resolve() in (self.take.resolve(), backing_track(self.take).resolve()):
            messagebox.showerror("내보내기", "원본 테이크나 MR 파일에는 덮어쓸 수 없어요.\n"
                                 "다른 이름을 골라 주세요.", parent=self.window)
            return
        try:
            self.save()
            self.mix.export(destination)
        except (OSError, ValueError) as exc:
            messagebox.showerror("내보내기 실패", str(exc), parent=self.window)
            return
        self.status.setText(f"내보냄 · {destination.name}")
        self.on_exported(destination)

    def focus(self):
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.player.pause()
        self.tick_timer.stop()
        self.save()
        self.window.close()
        self.window.deleteLater()
        self.on_closed()



