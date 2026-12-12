"""The studio's takes, read as a timetable: newest first, grouped by day, one row per take
(time, length, what was done to it). Tap a row or its pill to play it (or to mix it, when
the MR was recorded with it); the cross sends it to the Recycle Bin."""

from __future__ import annotations

import threading
import wave
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..core.takes import companions, has_backing, scan_recordings, take_processing
from ..ui.dialogs import messagebox
from ..windows import play_file, recycle_file, set_playback_volume, stop_playback
from . import theme
from .kit import pill, set_on
from .mixer import MixerWindow
from .theme import CHROME, FAINT, HOVER, LINE, PANEL, QUIET, RAISED, TEXT, VOICE, polish

BADGES = {"tune": ("튠", VOICE), "mix": ("믹스", QUIET), "gate": ("게이트", QUIET)}


class CrossButton(QAbstractButton):
    """A small round button with a drawn cross: send the take to the Recycle Bin."""

    def __init__(self, scale, parent=None):
        super().__init__(parent)
        self.s = scale
        self.setFixedSize(round(28 * scale), round(28 * scale))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("휴지통으로 보내기")
        self.setAccessibleName("삭제")

    def sizeHint(self):
        return QSize(round(28 * self.s), round(28 * self.s))

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = self.underMouse() and self.isEnabled()
        if hot or self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(HOVER))
            p.drawEllipse(QRectF(self.rect()))
        color = TEXT if hot else (QUIET if self.isEnabled() else FAINT)
        p.setPen(QPen(QColor(color), max(1.4, 1.6 * self.s), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        c, k = self.width() / 2, 4.5 * self.s
        p.drawLine(QPointF(c - k, c - k), QPointF(c + k, c + k))
        p.drawLine(QPointF(c - k, c + k), QPointF(c + k, c - k))
        p.end()


class TakeRow(QFrame):
    """One departure on the timetable. A click anywhere on it plays (or mixes) the take."""

    def __init__(self, takes, record, number, newest, scale):
        super().__init__()
        self.takes, self.record = takes, record
        s = scale
        playing = record.path == takes.playing
        self.newest = newest
        self.setObjectName("TakeRow")
        self.setFixedHeight(round(46 * s))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(round(12 * s), 0, round(6 * s), 0)
        row.setSpacing(round(12 * s))
        when = datetime.fromtimestamp(record.modified)
        seconds = int(record.seconds)
        bright = playing or newest

        def cell(text, width, color, weight="regular", align=Qt.AlignmentFlag.AlignLeft):
            label = QLabel(text)
            label.setFont(theme.font(13 * s, weight, tabular=True))
            label.setStyleSheet(f"color: {color};")
            label.setFixedWidth(round(width * s))
            label.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(label)
            return label

        self.number = cell(f"{number:02d}", 22, TEXT if bright else QUIET, "semibold")
        cell(f"{when:%H:%M}", 44, TEXT, "semibold")
        cell(f"{seconds // 60:02d}:{seconds % 60:02d}", 44, QUIET,
             align=Qt.AlignmentFlag.AlignRight)
        row.addSpacing(round(4 * s))
        # "gate": a take processed by the removed noise gate (its record still says so).
        badges = []
        backing, effect = takes.details[record.path]
        if backing:
            badges.append(("MR", CHROME))
        processing = BADGES.get(effect)
        if processing:
            badges.append(processing)
        for text, color in badges:
            badge = QLabel(text)
            badge.setFont(theme.font(12 * s, "semibold"))
            badge.setStyleSheet(
                f"color: {color}; border: 1px solid {theme.mix(PANEL, color, 0.55)};"
                f" border-radius: {round(9 * s)}px; padding: 0 {round(7 * s)}px;")
            badge.setFixedHeight(round(20 * s))
            row.addWidget(badge)
        row.addStretch(1)
        self.action = "믹스" if takes.audio is not None and backing else "재생"
        self.play = pill("재생 중" if playing else self.action,
                         lambda: takes.toggle(record), role="voice", on=playing)
        self.play.setStyleSheet(
            f"QPushButton {{ min-height: {round(28 * s)}px; max-height: {round(28 * s)}px;"
            f" border-radius: {round(14 * s)}px; padding: 0 {round(12 * s)}px;"
            f" font-size: {round(12 * s)}px; }}")
        row.addWidget(self.play)
        self.delete = CrossButton(s)
        self.delete.clicked.connect(lambda: takes.delete(record.path))
        row.addWidget(self.delete)
        self.set_playing(playing)

    def set_playing(self, playing):
        background = RAISED if playing else "transparent"
        radius = round(10 * self.takes.scale)
        self.setStyleSheet(
            f"QFrame#TakeRow {{ background: {background}; border-radius: {radius}px; }}"
            f"QFrame#TakeRow:enabled:hover {{ background: {RAISED}; }}")
        self.number.setStyleSheet(f"color: {TEXT if playing or self.newest else QUIET};")
        self.play.setText("재생 중" if playing else self.action)
        set_on(self.play, playing)

    def mousePressEvent(self, event):
        event.accept()  # the release comes back here, not to the list behind

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.takes.toggle(self.record)


class SongTakes:
    """Newest-first list of takes: tap to play or mix, the cross to send to the Recycle Bin."""

    def __init__(self, scale=1.0, parent=None):
        s = self.scale = scale
        self.frame = QFrame(parent)
        self.frame.setObjectName("TakesPanel")
        self.frame.setStyleSheet(f"QFrame#TakesPanel {{ background: {PANEL}; border: 1px solid {LINE};"
                                 f" border-radius: {round(14 * s)}px; }}")
        self.records = []
        self.details = {}
        self.row_widgets: list[TakeRow] = []
        self.folder = None
        self._worker = None
        self._cancel = threading.Event()
        self._result = None
        self._closed = False
        self.idle = True
        self.playing = None
        self.play_timer = None
        self.on_deleted = lambda path: None
        self.audio = None  # the sound card for the mixer (set by the app)
        self.mixer = None  # the open MixerWindow
        outer = QVBoxLayout(self.frame)
        outer.setContentsMargins(round(20 * s), round(18 * s), round(14 * s), round(16 * s))
        outer.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, round(6 * s), 0)
        title = QLabel("테이크")
        polish(title, kind="title")
        head.addWidget(title)
        head.addSpacing(round(10 * s))
        self.count = QLabel("")
        polish(self.count, tone="quiet", kind="small")
        head.addWidget(self.count)
        head.addStretch(1)
        self.folder_button = pill("폴더", flat=True)
        head.addWidget(self.folder_button)
        outer.addLayout(head)
        outer.addSpacing(round(12 * s))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows = QWidget()
        self.rows.setObjectName("TakeRows")
        self.rows.setStyleSheet(f"QWidget#TakeRows {{ background: {PANEL}; }}")
        self.rows_layout = QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 0, round(6 * s), 0)
        self.rows_layout.setSpacing(round(2 * s))
        self.scroll.setWidget(self.rows)
        self.scroll.verticalScrollBar().valueChanged.connect(self._scroll)
        self.scroll.viewport().setStyleSheet(f"background: {PANEL};")
        outer.addWidget(self.scroll, 1)
        outer.addSpacing(round(12 * s))
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {LINE}; border: 0;")
        outer.addWidget(rule)
        outer.addSpacing(round(12 * s))
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, round(6 * s), 0)
        foot.setSpacing(round(12 * s))
        label = QLabel("재생 음량")
        polish(label, tone="quiet")
        foot.addWidget(label)
        self.volume_scale = QSlider(Qt.Orientation.Horizontal)
        self.volume_scale.setRange(0, 100)
        self.volume_scale.setValue(100)
        self.volume_scale.setPageStep(10)
        self.volume_scale.setCursor(Qt.CursorShape.PointingHandCursor)
        self.volume_scale.valueChanged.connect(self.volume_changed)
        foot.addWidget(self.volume_scale, 1)
        self.volume_text = QLabel("100%")
        self.volume_text.setFont(theme.font(13 * s, "semibold", tabular=True))
        self.volume_text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.volume_text.setFixedWidth(round(44 * s))
        foot.addWidget(self.volume_text)
        outer.addLayout(foot)
        self.volume_changed(100)
        self.render()

    def volume_changed(self, value):
        percent = int(float(value))
        self.volume_text.setText(f"{percent}%")
        try:
            set_playback_volume(percent / 100)
        except OSError:
            self.volume_text.setText("—")

    def load(self, folder):
        self.folder = folder
        self.refresh()

    def refresh(self):
        if self.folder is None or self._closed:
            return
        if self._worker is not None:
            # Coalesce changes into one fresh scan after the previous reader exits.
            self._cancel.set()
            return
        self._cancel.clear()
        self._worker = threading.Thread(target=self._scan, args=(self.folder,),
                                        name="Take library", daemon=True)
        self._worker.start()

    def _scan(self, folder):
        try:
            records = scan_recordings(folder, cancel=self._cancel)
            details = {}
            for record in records:
                if self._cancel.is_set():
                    return
                path = record.path
                details[path] = has_backing(path), take_processing(path)
            self._result = records, details
        except OSError:
            self._result = [], {}

    def poll(self):
        if self._closed or self._worker is None or self._worker.is_alive():
            return
        self._worker = None
        result, self._result = self._result, None
        if self._cancel.is_set():
            self.refresh()
        elif result is not None:
            self.records, self.details = result
            self.render()

    def close(self):
        self._closed = True
        self._cancel.set()
        self._cancel_timer()
        if self._worker is not None:
            self._worker.join(timeout=.5)  # don't hang the UI on an unavailable drive

    def set_idle(self, idle):
        if idle != self.idle:
            self.idle = idle
            self.rows.setEnabled(idle)

    def _clear(self):
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.row_widgets = []

    def render(self):
        s = self.scale
        self._clear()
        total = len(self.records)
        self.count.setText(f"{total}개의 테이크" if total else "")
        if not total:
            empty = QLabel("아직 테이크가 없어요\n\n가운데 원을 눌러\n첫 곡을 불러 보세요")
            polish(empty, tone="quiet")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, round(60 * s), 0, 0)
            self.rows_layout.addWidget(empty)
            self.rows_layout.addStretch(1)
            return
        self.scroll.verticalScrollBar().setValue(0)
        self._append_rows()

    def _scroll(self, value):
        bar = self.scroll.verticalScrollBar()
        if value > 0 and bar.maximum() - value < round(200 * self.scale):
            self._append_rows()

    def _append_rows(self):
        start, total = len(self.row_widgets), len(self.records)
        if start >= total:
            return
        s = self.scale
        day = None
        if start:
            self.rows_layout.takeAt(self.rows_layout.count() - 1)  # trailing stretch
            day = datetime.fromtimestamp(self.records[start - 1].modified).date()
        batch = max(24, self.scroll.viewport().height() // round(46 * s) + 6)
        for position in range(start, min(total, start + batch)):
            record = self.records[position]
            when = datetime.fromtimestamp(record.modified)
            if when.date() != day:
                day = when.date()
                heading = QLabel(f"{when:%m월 %d일}")
                heading.setFont(theme.font(12 * s, "semibold"))
                heading.setStyleSheet(f"color: {QUIET};")
                heading.setContentsMargins(round(12 * s), round(14 * s) if position else 0, 0,
                                           round(4 * s))
                self.rows_layout.addWidget(heading)
            row = TakeRow(self, record, total - position, position == 0, s)
            self.rows_layout.addWidget(row)
            self.row_widgets.append(row)
        self.rows_layout.addStretch(1)

    def toggle(self, record):
        if not self.idle:
            return
        if self.audio is not None and has_backing(record.path):
            self.open_mixer(record.path)
            return
        if self.playing == record.path:
            self.stop()
            return
        try:
            if not record.path.is_file():
                raise OSError("파일이 이동되었거나 삭제되었습니다.")
            play_file(record.path)
        except (OSError, RuntimeError) as exc:
            messagebox.showerror("재생 실패", str(exc), parent=self.frame)
            return
        self._set_playing(record.path)
        self._cancel_timer()
        # winsound has no end event; clear the highlight when the take should be over.
        self.play_timer = QTimer(self.frame)
        self.play_timer.setSingleShot(True)
        self.play_timer.timeout.connect(self._ended)
        self.play_timer.start(int(record.seconds * 1000) + 300)

    def _set_playing(self, path):
        previous, self.playing = self.playing, path
        for row in self.row_widgets:
            if row.record.path in (previous, path):
                row.set_playing(row.record.path == path)

    def _cancel_timer(self):
        if self.play_timer is not None:
            self.play_timer.stop()
            self.play_timer.deleteLater()
            self.play_timer = None

    def open_mixer(self, path):
        if self.mixer is not None and self.mixer.take == path:
            self.mixer.focus()
            return
        self.close_mixer()
        if self.playing is not None:
            self.stop()
        try:
            mixer = MixerWindow(self.frame.window(), path, self.audio, self.scale)
        except (OSError, ValueError, EOFError, wave.Error) as exc:
            messagebox.showerror("믹스 열기 실패", str(exc), parent=self.frame)
            return
        mixer.on_exported = lambda exported: self.refresh()
        mixer.on_closed = lambda: setattr(self, "mixer", None)
        self.mixer = mixer

    def close_mixer(self):
        if self.mixer is not None:
            self.mixer.close()

    def _ended(self):
        if self.play_timer is not None:
            self.play_timer.deleteLater()
        self.play_timer = None
        self._set_playing(None)

    def stop(self):
        stop_playback()
        self._cancel_timer()
        self._set_playing(None)

    def delete(self, path):
        if not self.idle:
            return
        if not messagebox.askyesno("테이크 삭제", f"이 테이크를 휴지통으로 보낼까요?\n\n{path.name}",
                                   parent=self.frame, icon="warning", default="no"):
            return
        try:
            if self.playing == path:
                self.stop()
            if self.mixer is not None and self.mixer.take == path:
                self.close_mixer()
            extras = companions(path)  # the untuned original, the MR and their records
            recycle_file(path)
            for extra in extras:
                recycle_file(extra)
        except (OSError, RuntimeError) as exc:
            messagebox.showerror("삭제 실패", str(exc), parent=self.frame)
            return
        self.records = [r for r in self.records if r.path != path]
        self.on_deleted(path)
        self.render()
        self.refresh()
