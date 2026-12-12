"""The app shell: top bar, the 소리 지도 page (metro map, stations, dock) and the other pages."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QIcon, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import tune
from ..booster import AudioHost, db_label
from ..chrome import ChromeCapture
from ..config import APP_NAME
from ..core.routes import companion, device_title, is_cable, map_output, routes
from ..core.routes import outputs as output_devices
from ..core.stereo import CablePreview, StereoSend, cable_output
from ..endpoints import Endpoints, set_default
from ..ui.dialogs import messagebox
from . import theme
from .kit import Combo, pill, set_on
from .metro import Metro, meter
from .song import SELF
from .theme import (
    AMBER,
    CHROME,
    INK,
    LINE,
    LISTEN,
    PANEL,
    QUIET,
    RED,
    TEXT,
    VIRTUAL,
    VOICE,
    polish,
)

LINES = (("V", "목소리", VOICE), ("C", "Chrome · 앱", CHROME), ("M", "가상 마이크", VIRTUAL),
         ("L", "최종 입력 듣기", LISTEN))


def label(text="", kind=None, tone=None, parent=None) -> QLabel:
    widget = QLabel(text, parent)
    polish(widget, **{k: v for k, v in (("kind", kind), ("tone", tone)) if v})
    return widget


def badge(letter, color, size=22) -> QLabel:
    """A round line badge: the line's letter on its colour."""
    widget = QLabel(letter)
    widget.setFixedSize(size, size)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.setStyleSheet(f"background: {color}; color: {INK}; border-radius: {size // 2}px;"
                         f" font-weight: 700; font-size: {round(size * .55)}px;")
    return widget


class Readout(QLabel):
    """A level reading that keeps its width: tabular figures."""

    def __init__(self, text="꺼짐", width=96):
        super().__init__(text)
        self.setFont(theme.font(13, "semibold", tabular=True))
        self.setFixedWidth(width)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


class Stations(QWidget):
    """Every Windows input and output as a station row: name, role, volume and level."""

    ROW = 46

    def __init__(self, on_click):
        super().__init__()
        self.rows = []
        self.hits = []
        self.on_click = on_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.hover = None

    def set_rows(self, rows):
        self.rows = list(rows)
        groups = sum(1 for capture in (True, False) if any(r.capture == capture for r in rows))
        self.setMinimumHeight(max(80, len(self.rows) * self.ROW + groups * 40 + 8))
        self.update()

    def mousePressEvent(self, event):
        y = event.position().y()
        row = next((r for low, high, r in self.hits if low <= y < high), None)
        if row is not None:
            self.on_click(row)

    def mouseMoveEvent(self, event):
        y = event.position().y()
        hover = next((i for i, (low, high, _) in enumerate(self.hits) if low <= y < high), None)
        if hover != self.hover:
            self.hover = hover
            self.update()

    def leaveEvent(self, _event):
        self.hover = None
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        name_font, small = theme.font(13, "medium"), theme.font(12)
        number = theme.font(12, tabular=True)
        head = theme.font(12, "semibold")
        nf, sf = QFontMetricsF(name_font), QFontMetricsF(small)
        self.hits = []
        y = 4.0
        if not self.rows:
            p.setFont(small)
            p.setPen(QColor(QUIET))
            p.drawText(QRectF(0, y, w, 24), Qt.AlignmentFlag.AlignLeft, "장치 정보를 읽을 수 없습니다.")
            return
        for capture, title, color in ((True, "입력", VOICE), (False, "출력", CHROME)):
            group = sorted((d for d in self.rows if d.capture == capture),
                           key=lambda d: (not d.default, not d.comms, d.name))
            if not group:
                continue
            y += 10
            p.setFont(head)
            p.setPen(QColor(color))
            p.drawText(QRectF(0, y, w, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       f"{title}  {len(group)}")
            y += 26
            for row in group:
                top = y
                if self.hover == len(self.hits):
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(theme.RAISED))
                    p.drawRoundedRect(QRectF(-6, top - 4, w + 12, self.ROW - 2), 8, 8)
                role = " · ".join(r for r, on in (("기본", row.default), ("통신", row.comms)) if on)
                value = "음소거" if row.muted else ("—" if row.percent is None else f"{row.percent}%")
                p.setFont(number)
                vw = QFontMetricsF(number).horizontalAdvance(value)
                p.setPen(QColor(RED if row.muted else QUIET))
                p.drawText(QRectF(w - vw, y, vw, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, value)
                rw = sf.horizontalAdvance(role) + (10 if role else 0)
                p.setFont(small)
                p.setPen(QColor(color))
                p.drawText(QRectF(w - vw - 12 - rw, y, rw, 20),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, role)
                p.setFont(name_font)
                p.setPen(QColor(TEXT))
                room = w - vw - rw - 22
                p.drawText(QRectF(0, y, room, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           nf.elidedText(device_title(row) if hasattr(row, "hardware") else row.name,
                                         Qt.TextElideMode.ElideRight, room))
                meter(p, 0, y + 26, w, row.level, color, 1.0)
                y += self.ROW
                self.hits.append((top - 4, y - 4, row))
        p.end()


class Sheet(QDialog):
    """A small modal panel for one setting (device volume, Chrome share level)."""

    def __init__(self, parent, title, heading, note, color=TEXT):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setObjectName("Sheet")
        self.setStyleSheet(f"QDialog#Sheet {{ background: {PANEL}; }}")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(28, 24, 28, 22)
        self.box.setSpacing(0)
        rule = QFrame()
        rule.setFixedSize(36, 4)
        rule.setStyleSheet(f"background: {color}; border-radius: 2px;")
        self.box.addWidget(rule)
        self.box.addSpacing(14)
        title_label = label(heading, kind="title")
        title_label.setWordWrap(True)
        title_label.setMinimumWidth(380)
        self.box.addWidget(title_label)
        self.box.addSpacing(6)
        note_label = label(note, tone="quiet")
        note_label.setWordWrap(True)
        self.box.addWidget(note_label)
        self.box.addSpacing(18)

    def slider(self, value, role, on_change):
        row = QHBoxLayout()
        control = QSlider(Qt.Orientation.Horizontal)
        control.setRange(0, 100)
        control.setValue(int(value))
        polish(control, role=role)
        readout = Readout(f"{int(value)}%", 56)
        control.valueChanged.connect(lambda v: (readout.setText(f"{v}%"), on_change(v)))
        row.addWidget(control, 1)
        row.addSpacing(12)
        row.addWidget(readout)
        self.box.addLayout(row)
        return control

    def buttons(self, *items):
        self.box.addSpacing(20)
        row = QHBoxLayout()
        row.addStretch(1)
        for text, action, primary in items:
            button = pill(text, action, role="paper", on=primary)
            row.addWidget(button)
            if primary:
                button.setDefault(True)
        self.box.addLayout(row)


class Console:
    def __init__(self, app):
        self.app = app
        self.root, self.view = app.root, app.view
        root = self.root
        self.stereo = StereoSend(app.audio, ChromeCapture() if app.native_audio else None)
        self.preview = CablePreview(app.audio)
        self.restore_dual = False
        self.endpoints = None
        self.host = AudioHost() if app.native_audio else None
        self.node_devices = {}
        self.tune_back = None
        self.app_mixer = None
        self.video = None
        self.refresh_at = 0
        self.cable = None
        self.closed = False
        self.paths = routes({}, "")
        root.title(APP_NAME)
        icon = theme.asset("audio-tower.ico")
        if icon.exists():
            root.setWindowIcon(QIcon(str(icon)))

        studio = root.takeCentralWidget() or self.view.body
        shell = QWidget()
        shell.setObjectName("Root")
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._top_bar())
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.home = self._map_page()
        self.stack.addWidget(self.home)
        self.stack.addWidget(studio)
        root.setCentralWidget(shell)
        self.show_map()
        self.render()
        self._place(1840, 940)
        root.bind("<Control-Shift-X>", lambda _: self.stop_all())
        root.on_destroy(self.close)
        self.tick_id = root.after(80, self.tick)

    # --- building ------------------------------------------------------------------------
    def _top_bar(self):
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(60)
        row = QHBoxLayout(bar)
        row.setContentsMargins(24, 0, 20, 0)
        row.setSpacing(6)
        mark = label(APP_NAME, kind="title")
        row.addWidget(mark)
        row.addSpacing(28)
        self.tabs = {}
        for key, text, action in (("map", "소리 지도", self.show_map),
                                  ("mixer", "앱별 믹서", self.show_mixer),
                                  ("video", "녹화 소리", self.show_video),
                                  ("studio", "녹음실", self.show_studio)):
            tab = pill(text, action)
            tab.setObjectName("Tab")
            polish(tab, on=False)
            row.addWidget(tab)
            self.tabs[key] = tab
        self.map_button, self.mixer_button = self.tabs["map"], self.tabs["mixer"]
        self.video_button, self.studio_button = self.tabs["video"], self.tabs["studio"]
        row.addStretch(1)
        self.summary = label("", tone="quiet")
        self.summary.setFont(theme.font(13, "medium", tabular=True))
        row.addWidget(self.summary)
        row.addSpacing(16)
        self.preview_button = pill("최종 입력 듣기", self.toggle_preview, role="listen")
        row.addWidget(self.preview_button)
        self.stop_button = pill("송출·듣기 중지", self.stop_all, danger=False)
        self.stop_button.setToolTip("마이크 송출, Chrome 공유, 최종 입력 듣기를 모두 끕니다 (Ctrl+Shift+X)")
        row.addWidget(self.stop_button)
        return bar

    def _map_page(self):
        page = QWidget()
        page.setObjectName("Page")
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        grid.setColumnStretch(0, 1)

        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(28, 18, 20, 0)
        column.setSpacing(0)
        head = QHBoxLayout()
        self.explain = label("", tone="quiet")
        self.explain.setWordWrap(False)
        self.explain.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.explain, 1)
        hint = label("선을 누르면 그 구간이 운행하거나 멈춥니다", tone="quiet", kind="small")
        head.addWidget(hint)
        column.addLayout(head)
        self.diagram = Metro()
        self.diagram.pressed.connect(self.click_node)
        column.addWidget(self.diagram, 1)
        grid.addWidget(left, 0, 0)

        side = QWidget()
        side.setObjectName("Panel")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        side.setFixedWidth(340)
        panel = QVBoxLayout(side)
        panel.setContentsMargins(22, 20, 18, 18)
        panel.setSpacing(0)
        panel.addWidget(label("노선", kind="title"))
        panel.addSpacing(10)
        self.legend = {}
        for letter, name, color in LINES:
            line = QHBoxLayout()
            line.setSpacing(10)
            line.addWidget(badge(letter, color))
            line.addWidget(label(name))
            line.addStretch(1)
            state = label("운행 중지", tone="quiet", kind="small")
            line.addWidget(state)
            self.legend[letter] = state
            panel.addLayout(line)
            panel.addSpacing(8)
        panel.addSpacing(14)
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {LINE};")
        panel.addWidget(rule)
        panel.addSpacing(16)
        heading = QHBoxLayout()
        heading.addWidget(label("Windows 장치", kind="title"))
        heading.addStretch(1)
        self.refresh = pill("새로고침", self.rescan, flat=True)
        heading.addWidget(self.refresh)
        panel.addLayout(heading)
        panel.addSpacing(10)
        pick = QHBoxLayout()
        pick.addWidget(label("기본 출력", tone="quiet"))
        pick.addSpacing(8)
        self.default_output = Combo()
        self.default_output.setToolTip("게임, 브라우저, 알림 등 다른 앱의 소리가 나가는 곳 (내 목소리는 아님)")
        self.default_output.bind("<<ComboboxSelected>>", lambda _: self.make_default())
        pick.addWidget(self.default_output, 1)
        panel.addLayout(pick)
        panel.addSpacing(8)
        self.stations = Stations(self.device_dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.stations)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        self.stations.setAutoFillBackground(False)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        panel.addWidget(scroll, 1)
        edge = QFrame()
        edge.setFixedHeight(1)
        edge.setStyleSheet(f"background: {LINE};")
        panel.addWidget(edge)
        panel.addSpacing(10)
        panel.addWidget(label("장치를 누르면 Windows 음량과 음소거를 바꿉니다.", tone="quiet", kind="small"))
        panel.addSpacing(10)
        panel.addWidget(pill("Windows 소리 설정 열기", self.settings))
        grid.addWidget(side, 0, 1, 2, 1)

        grid.addWidget(self._dock(), 1, 0)
        return page

    def _dock(self):
        dock = QWidget()
        dock.setObjectName("Dock")
        dock.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        rows = QGridLayout(dock)
        rows.setContentsMargins(28, 14, 20, 14)
        rows.setHorizontalSpacing(10)
        rows.setVerticalSpacing(8)
        # Device names are long ("Mic/Line/Inst 1-2(2- MiniFuse 1 Start)"): the pickers take the room.
        rows.setColumnStretch(2, 3)
        rows.setColumnStretch(3, 2)
        rows.setColumnStretch(5, 3)

        rows.addWidget(badge("V", VOICE), 0, 0)
        rows.addWidget(label("마이크", kind="title"), 0, 1)
        self.mic = Combo()
        self.mic.setMinimumWidth(220)
        self.mic.bind("<<ComboboxSelected>>", lambda _: self.select(self.mic, self.view.mic))
        rows.addWidget(self.mic, 0, 2)
        self.mic_gain = self._slider(rows, 0, "voice", 100, 200, self.voice_gain)
        self.output = Combo()
        self.output.setMinimumWidth(200)
        self.output.setToolTip("내 목소리를 들을 장치 (가상 마이크는 옆 버튼)")
        self.output.bind("<<ComboboxSelected>>", lambda _: self.app.choose_local(self.output.get()))
        rows.addWidget(self.output, 0, 5)
        self.local = pill("내 출력 장치", lambda: self.app.toggle_destination(False), role="voice")
        self.virtual = pill("가상 마이크", lambda: self.app.toggle_destination(True), role="virtual")
        rows.addWidget(self.local, 0, 6)
        rows.addWidget(self.virtual, 0, 7)
        self.voice = pill("마이크 켜기", self.toggle_voice, role="voice")
        self.voice.setMinimumWidth(120)
        rows.addWidget(self.voice, 0, 8)

        rows.addWidget(badge("C", CHROME), 1, 0)
        rows.addWidget(label("Chrome", kind="title"), 1, 1)
        rows.addWidget(label("→ 가상 마이크", tone="chrome"), 1, 2)
        self.chrome_gain = self._slider(rows, 1, "chrome", 35, 100, self.share_gain)
        self.notice = label("", tone="amber", kind="small")
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rows.addWidget(self.notice, 1, 5, 1, 3)
        self.share = pill("공유 켜기", self.toggle_share, role="chrome")
        self.share.setMinimumWidth(120)
        rows.addWidget(self.share, 1, 8)

        self.voice_info = label("", tone="quiet", kind="small")
        self.voice_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rows.addWidget(self.voice_info, 2, 1, 1, 8)
        return dock

    def _slider(self, grid, row, role, value, maximum, command):
        control = QSlider(Qt.Orientation.Horizontal)
        control.setRange(0, maximum)
        control.setValue(value)
        control.setMinimumWidth(140)
        control.setMaximumWidth(320)
        polish(control, role=role)
        percent = Readout(f"{value}%", 48)
        percent.setFont(theme.font(13, tabular=True))
        control.readout = Readout("꺼짐", 92)
        polish(control.readout, tone=role if role in ("voice", "chrome") else None)

        def change(v):
            percent.setText(f"{v}%")
            command(int(v))

        control.valueChanged.connect(change)
        box = QHBoxLayout()
        box.setSpacing(10)
        box.addWidget(control, 1)
        box.addWidget(percent)
        box.addWidget(control.readout)
        box.addSpacing(28)  # the reading belongs to the slider, not to the picker after it
        grid.addLayout(box, row, 3, 1, 2)
        control.get = control.value
        control.set = control.setValue
        return control

    def _place(self, width, height):
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        if area is not None:
            width, height = min(width, area.width() - 16), min(height, area.height() - 16)
        self.root.resize(width, height)
        self.root.setMinimumSize(min(width, 1280), min(height, 760))
        if area is not None:
            self.root.move(area.x() + (area.width() - width) // 2,
                           area.y() + (area.height() - height) // 2)

    # --- pages ---------------------------------------------------------------------------
    def _tab(self, key):
        for name, tab in self.tabs.items():
            set_on(tab, name == key)

    def on_page(self, widget):
        return widget is not None and self.stack.currentWidget() is widget

    def show_video(self):
        self.hide_mixer()
        if not self.video:
            from .gamebar import GameBar
            self.video = GameBar(self)
            self.stack.addWidget(self.video.frame)
        self.stack.setCurrentWidget(self.video.frame)
        self._tab("video")
        self.video.update()
        self.refresh_at = 0

    def hide_video(self):
        pass

    def show_mixer(self):
        if not self.host:
            self.app.show_warning("앱별 믹서", "Windows 오디오 엔진이 필요합니다.")
            return
        if not self.app_mixer:
            from .app_mixer import AppMixer
            self.app_mixer = AppMixer(self.root, self.host)
            self.stack.addWidget(self.app_mixer.frame)
        self.host.mixer = True
        self.host.controls.configure(self.host.controls.sink)
        self.stack.setCurrentWidget(self.app_mixer.frame)
        self.app_mixer.update()
        self._tab("mixer")

    def hide_mixer(self):
        if self.app_mixer and self.host:
            self.host.mixer = False

    def show_map(self):
        self.hide_mixer()
        self.stack.setCurrentWidget(self.home)
        self._tab("map")

    def show_studio(self):
        self.stop_preview()
        self.hide_mixer()
        self.stack.setCurrentWidget(self.view.body)
        self._tab("studio")

    @staticmethod
    def select(src, target):
        if src.current() >= 0 and str(target["state"]) == "readonly":
            target.current(src.current())
            target.event_generate("<<ComboboxSelected>>")

    def rescan(self):
        self.refresh_at = 0
        self.app.refresh_devices()

    # --- the map's clicks ------------------------------------------------------------------
    def click_node(self, x, y):
        kind = self.diagram.node_at(x, y)
        if kind is not None:
            if kind == "boost":
                self.show_mixer()
            elif kind == "receivers":
                names = self.paths.receivers
                text = "조회할 수 없습니다." if names is None else (
                    "\n".join(names) or "감지된 앱이 없습니다.")
                messagebox.showinfo("CABLE Output 입력을 연 앱",
                                    text + "\n\n입력을 열어 둔 상태입니다. 실제 녹화나 상대방 수신 여부는 해당 앱에서 확인하세요.",
                                    parent=self.root)
            elif kind == "browser":
                self.chrome_dialog()
            elif kind in ("input", "earphones"):
                device = self.node_devices.get("mic" if kind == "input" else "local")
                if device:
                    self.device_dialog(device)
            elif kind == "second":
                name = self.diagram.lanes[-1]
                rows = self.endpoints.items.values() if self.endpoints else ()
                device = next((d for d in rows if not d.capture and d.name == name), None)
                if device:
                    self.device_dialog(device)
            elif kind in self.node_devices:
                self.device_dialog(self.node_devices[kind])
            elif kind in ("mic", "tune"):
                self.toggle_edge("mic" if kind == "mic" else "tune")
            else:
                self.app.show_warning("장치 확인", "연결된 장치를 찾을 수 없습니다.")
            return
        # Off the stations: a segment switches its connection.
        edge = self.diagram.edge_at(x, y)
        if edge:
            self.toggle_edge(edge)

    def toggle_edge(self, key):
        """A click on a segment switches that connection, as its button does: a suspended
        segment resumes, a running one stops."""
        app = self.app
        if key.startswith("win"):
            self.route_windows(int(key[3:]))
        if key == "mic":
            self.toggle_voice()
        elif key == "tune":
            if app.monitor_on:  # the mic stays on either way
                if app.autotune_level:
                    self.tune_back = app.autotune_version  # back to it on the next click
                    app.toggle_listen(SELF)
                else:
                    app.toggle_listen(app.autotune_version or self.tune_back or tune.VER1)
        elif key in ("local", "virtual"):
            cable = key == "virtual"
            index = self.view.cable_index if cable else self.view.local_index
            if app.monitor_on:
                app.toggle_destination(cable)
            elif app.state == "idle" and index is not None:
                # Mic off: start it towards this side only.
                self.view.monitor_output.current(index)
                app.dual = False
                self.toggle_voice()
        elif key == "share":
            self.toggle_share()
        elif key == "preview":
            self.toggle_preview()
        self.render()

    def route_windows(self, index):
        """Windows -> a device: other apps' sound goes there by making it the Windows default.
        Windows always sends to one default device, so the lit segment cannot be switched off."""
        lanes = self.diagram.lanes
        name = lanes[index] if index < len(lanes) else ""
        rows = self.endpoints.items.values() if self.endpoints else ()
        row = next((d for d in rows if not d.capture and d.name == name), None)
        if row is None:
            self.app.show_warning("장치 확인", "연결된 장치를 찾을 수 없습니다.")
        elif row.muted:
            self.set_mute(row, False)
        elif not row.default:
            try:
                set_default(row.key)
            except OSError as exc:
                messagebox.showerror("기본 출력 변경 실패", str(exc), parent=self.root)
            self.refresh_at = 0  # re-read the roles now
        else:
            self.app.show_warning(
                "Windows 출력은 끌 수 없습니다",
                "아무 장치에도 소리를 보내지 않는 설정은 Windows에서 지원하지 않습니다.\n"
                f"{device_title(row)}을(를) 기본 출력으로 유지합니다. 다른 장치의 선을 누르면 그쪽으로 옮깁니다.")

    def set_mute(self, row, muted):
        try:
            row.apply(row.percent if row.percent is not None else 100, muted)
        except OSError as exc:
            self.app.show_warning("음소거를 바꿀 수 없습니다", str(exc))

    def default_choices(self, rows):
        # CABLE Input would send every app into the virtual mic: never offered.
        return [d for d in rows if not d.capture and not is_cable(d.name)]

    def update_default(self, rows):
        choices = self.default_choices(rows)
        names = [d.name for d in choices]
        if list(self.default_output["values"]) != names:
            self.default_output.configure(values=names)
        current = next((d.name for d in choices if d.default), "")
        if self.default_output.get() != current:
            self.default_output.set(current)
        self.default_output.configure(state="readonly" if names else "disabled")

    def make_default(self):
        rows = list(self.endpoints.items.values()) if self.endpoints else []
        row = next((d for d in self.default_choices(rows) if d.name == self.default_output.get()), None)
        if row is None or row.default:
            return
        try:
            set_default(row.key)
        except OSError as exc:
            messagebox.showerror("기본 출력 변경 실패", str(exc), parent=self.root)
        self.refresh_at = 0  # re-read the roles now; the mic and its engine stay as they are

    # --- dialogs ---------------------------------------------------------------------------
    def chrome_dialog(self):
        sheet = Sheet(self.root, "Chrome 공유 음량", "가상 마이크에 보낼 Chrome 소리",
                      "내가 듣는 음량은 앱별 믹서에서 조절하세요.", CHROME)
        sheet.slider(self.chrome_gain.get(), "chrome", self.chrome_gain.set)
        sheet.buttons(("닫기", sheet.accept, True))
        sheet.exec()

    def device_dialog(self, row):
        if self.host:
            state = self.host.state
            if (state.get("Sink") or {}).get("Name") == row.name and any(
                    a["IsBoosting"] for a in state.get("Apps") or []):
                self.app.show_warning("증폭에 사용 중", "앱별 믹서에서 증폭을 끈 뒤 변경하세요.")
                return
        if row.percent is None:
            self.app.show_warning("장치 음량", "이 장치는 Windows 소리 설정에서 확인하세요.")
            return
        sheet = Sheet(self.root, "Windows 장치 음량", row.name,
                      "바로 적용되며 이 장치를 쓰는 다른 앱에도 적용됩니다.", AMBER)
        original = row.percent, row.muted
        state = {"volume": row.percent, "muted": row.muted, "closed": False}

        def apply(*_):
            # Live while dragging or ticking; a failure (device gone) closes the dialog.
            if state["closed"]:
                return
            try:
                row.apply(state["volume"], state["muted"])
            except OSError as exc:
                state["closed"] = True
                messagebox.showerror("장치 변경 실패", str(exc), parent=sheet)
                sheet.reject()

        def volume(v):
            state["volume"] = v
            apply()

        def mute(on):
            state["muted"] = bool(on)
            apply()

        def cancel():
            state["closed"] = True
            try:
                row.apply(*original)
            except OSError:
                pass
            sheet.reject()

        sheet.volume = sheet.slider(row.percent, "paper", volume)
        sheet.box.addSpacing(12)
        sheet.mute = QCheckBox("음소거")
        sheet.mute.setChecked(row.muted)
        sheet.mute.toggled.connect(mute)
        sheet.box.addWidget(sheet.mute)
        sheet.cancel = cancel
        sheet.buttons(("취소", cancel, False), ("닫기", sheet.accept, True))
        sheet.rejected.connect(lambda: None if state["closed"] else cancel())
        sheet.open() if os.environ.get("QT_QPA_PLATFORM") == "offscreen" else sheet.exec()
        return sheet

    def settings(self):
        try:
            os.startfile("ms-settings:sound")
        except OSError as exc:
            self.app.show_warning("Windows 소리 설정", str(exc))

    # --- services ----------------------------------------------------------------------------
    def voice_gain(self, value):
        self.view.monitor_volume.set(value)
        self.app.set_monitor_volume(value)

    def share_gain(self, value):
        self.stereo.gain = value / 100

    def toggle_preview(self):
        if self.preview.active:
            self.stop_preview()
            return
        if self.app.state != "idle" or "local" not in self.node_devices:
            return
        target = self.node_devices["local"].name
        self.restore_dual = self.app.monitor_on and self.app.dual
        try:
            if self.restore_dual:
                self.app.toggle_destination(False)
                if self.app.dual or not self.app.monitor_on:
                    self.restore_dual = False
                    return
            self.preview.start(target)
        except Exception as exc:
            self.stop_preview()
            self.app.show_warning("최종 입력을 들을 수 없습니다", str(exc))

    def stop_preview(self, restore=True):
        self.preview.stop()
        previous, self.restore_dual = self.restore_dual, False
        if (restore and previous and self.app.monitor_on and self.app.state == "idle"
                and self.app.is_cable(self.view.monitor_output.get())):
            self.app.both_outputs()

    def stop_voice(self):
        if self.app.monitor_on:
            self.app.toggle_monitor()
            self.app.reset_tune_level()
            self.app.update_buttons()

    def toggle_voice(self):
        if self.app.monitor_on:
            self.stop_voice()
        else:
            self.app.toggle_listen(self.app.autotune_version)

    def stop_all(self):
        self.stop_preview(restore=False)
        self.stereo.stop()
        self.stop_voice()
        self.app.update_buttons()
        self.app.stop_playback()

    def toggle_share(self):
        if self.stereo.active:
            self.stereo.stop()
        elif self.app.state == "idle" and self.cable is not None and self.app.native_audio:
            try:
                self.stereo.start(self.cable)
            except Exception as exc:
                messagebox.showerror("Chrome 공유를 시작하지 못했습니다", str(exc), parent=self.root)
        self.app.update_buttons()

    def scan(self):
        if not self.app.native_audio:
            return
        try:
            self.cable = cable_output(self.app.audio)
        except (KeyError, IndexError, self.app.audio.PortAudioError):
            self.cable = None
        if self.endpoints is None:
            self.endpoints = Endpoints()
        self.endpoints.refresh()

    def tick(self):
        if self.closed:
            return
        try:
            if time.monotonic() >= self.refresh_at:
                self.refresh_at = time.monotonic() + 3
                if self.video and self.on_page(self.video.frame):
                    from .gamebar import saved_settings
                    audio, mic = saved_settings()
                    self.video.saved.configure(text=f"Windows 저장값   ·   오디오 {audio}   /   마이크 {mic}")
                self.scan()
            if self.endpoints:
                self.endpoints.sample()
            if self.preview.active:
                devices = list(self.endpoints.items.values())
                if (not self.preview.stream.active
                        or not any(d.capture and d.name.lower().startswith("cable output") for d in devices)
                        or not any(not d.capture and d.name == self.preview.target for d in devices)):
                    self.stop_preview(restore=False)
                    self.app.show_warning("최종 입력 듣기 중지", "가상 마이크와 출력 장치 연결을 확인하세요.")
                elif self.app.dual and self.app.monitor_on:
                    self.stop_preview(restore=False)
            if self.stereo.active and (not self.stereo.healthy() or self.cable is None):
                self.stereo.stop()
                self.app.update_buttons()
                self.app.show_warning("공유 중단", "Chrome 창과 가상 마이크 연결을 확인하세요.")
            self.render()
        except OSError as exc:
            self.stereo.stop()
            self.app.update_buttons()
            self.summary.setText(f"장치 확인 필요  ·  {exc}")
            polish(self.summary, tone="red")
        finally:
            if not self.closed:
                self.tick_id = self.root.after(120, self.tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.root.after_cancel(self.tick_id)
        self.stop_preview(restore=False)
        self.stereo.stop()
        if self.host:
            self.host.close()
        if self.endpoints:
            self.endpoints.close()

    # --- every tick ----------------------------------------------------------------------------
    def render(self):
        app, v = self.app, self.view
        live, sharing = app.monitor_on, self.stereo.active
        enabled = app.state == "idle"
        virtual = app.dual or app.is_cable(v.monitor_output.get())
        audible = live and v.monitor_volume.get() > 0
        music = sharing and self.stereo.gain > 0
        sent = []
        if audible and virtual:
            sent.append("목소리")
        if music:
            sent.append("Chrome")
        if sent:
            status = ("듣기 + 송출 중" if audible and (app.dual or not virtual) else "가상 마이크 송출 중")
            status += "  ·  " + " + ".join(sent)
        elif live or sharing:
            status = "내 출력 장치로 듣는 중" if audible else "음량 0%  ·  출력 없음"
        else:
            status = "마이크·공유 꺼짐"
        if self.preview.active:
            status += "  ·  최종 입력 듣는 중"
        if app.state == "recording":
            status += "   /   녹음 중 " + v.timer.get()
        elif sharing and self.on_page(v.body):
            status += "   /   녹음실 녹음은 공유 끄기"
        if self.host and any(a["IsBoosting"] for a in self.host.state.get("Apps") or []):
            status += "   /   앱 증폭 중"
        self.summary.setText(status)
        tone = "red" if app.state == "recording" else "virtual" if sent else "quiet"
        if self.summary.property("tone") != tone:
            polish(self.summary, tone=tone)
        busy = live or sharing or self.preview.active
        if self.stop_button.property("danger") != ("true" if busy else "false"):
            polish(self.stop_button, danger=busy)
        if self.video and self.on_page(self.video.frame):
            self.video.update()
        if self.host and self.host.mixer and self.app_mixer:
            self.app_mixer.update()
        if not self.on_page(self.home):
            return
        for dest, source in ((self.mic, v.mic),):
            if tuple(dest["values"]) != tuple(source["values"]):
                dest.configure(values=source["values"])
            if dest.get() != source.get():
                dest.set(source.get())
            dest.configure(state=source["state"])
        earphones = [name for _, name in app.outputs if not app.is_cable(name)]
        if list(self.output["values"]) != earphones:
            self.output.configure(values=earphones)
        shown = app.local_output if app.local_output in earphones else ""
        if self.output.get() != shown:
            self.output.set(shown)
        self.output.configure(state=v.monitor_output["state"] if earphones else "disabled")
        if self.mic_gain.get() != v.monitor_volume.get():
            self.mic_gain.blockSignals(True)
            self.mic_gain.set(v.monitor_volume.get())
            self.mic_gain.blockSignals(False)
        self.mic_gain.readout.setText(db_label(app.monitor.output_db()).removesuffix(" dBFS") + " dB"
                                      if live and app.monitor.output_db() is not None and app.monitor.output_db() > -100
                                      else db_label(app.monitor.output_db()) if live else "꺼짐")
        chrome_db = self.stereo.level.db if sharing else None
        self.chrome_gain.readout.setText(
            (db_label(chrome_db).removesuffix(" dBFS") + " dB" if chrome_db is not None and chrome_db > -100
             else db_label(chrome_db)) if sharing else "꺼짐")
        polish_tone(self.mic_gain.readout, "voice" if live else "quiet")
        polish_tone(self.chrome_gain.readout, "chrome" if sharing else "quiet")
        self.voice.setText("마이크 끄기" if live else "마이크 켜기")
        self.share.setText("공유 끄기" if sharing else "공유 켜기")
        rows = list(self.endpoints.items.values()) if self.endpoints else []
        self.update_default(rows)
        cable = next((d for d in rows if d.capture and d.name.lower().startswith("cable output")), None)
        available = self.cable is not None and cable is not None
        set_on(self.voice, live, live or (enabled and bool(app.outputs)))
        set_on(self.share, sharing, sharing or (enabled and available))
        # Filled only while the voice is sent there; chosen but idle is an outline.
        to_local = bool(app.outputs) and (app.dual or not virtual)
        set_on(self.local, to_local and live, enabled and v.local_index is not None)
        set_on(self.virtual, virtual and live, enabled and v.cable_index is not None)
        picked(self.local, to_local and not live)
        picked(self.virtual, virtual and not live)
        self.refresh.setEnabled(enabled)
        if not app.native_audio:
            note = "Chrome 공유를 사용할 수 없습니다. 오디오 엔진을 확인하세요."
        elif not available:
            note = "VB-CABLE 연결을 확인하고 앱을 다시 열어 주세요."
        elif not enabled:
            note = "녹음과 Chrome 공유는 동시에 사용할 수 없습니다."
        else:
            note = "Chrome 전체 탭의 소리와 통화·알림도 포함됩니다. 공유 중에는 녹음할 수 없습니다."
        self.notice.setText(note)
        polish_tone(self.notice, "amber" if not available or not app.native_audio else "quiet")
        self.voice_info.setText(v.monitor_status.get() if live else
                                "마이크를 켜면 선택한 곳으로 보냅니다. 녹음실에서 음정 효과를 바꿀 수 있어요.")
        if app.clip_until > time.monotonic():
            hint = "마이크 입력이 너무 큽니다. 마이크 또는 오디오 인터페이스의 음량을 낮추세요."
        elif app.state == "recording":
            hint = "녹음 중입니다. 녹음실에서 저장하거나 Ctrl+S를 누르세요."
        elif not app.devices:
            hint = "사용할 마이크가 없습니다. 연결한 뒤 새로고침하세요."
        elif cable and (cable.muted or not cable.percent) and sent:
            hint = "Windows에서 CABLE Output의 음소거와 입력 음량을 확인하세요."
        elif self.host and self.host.state.get("Error") and not self.host.worker.is_alive():
            hint = self.host.state["Error"]
        elif sent or virtual:
            hint = "받는 앱의 입력을 CABLE Output으로 고르세요." + (
                "   현재 기본 통신 마이크입니다." if cable and cable.comms else "")
        else:
            hint = "내 목소리 듣기와 가상 마이크를 함께 켤 수 있어요. 파란 선은 Chrome과 다른 앱의 소리입니다."
        explain = hint
        effect = {0: "보정 없음", 1: "하드튠", 2: "클래식", 3: "보컬 믹스"}[app.autotune_version]
        if not app.autotune_level:
            effect = "보정 없음"
        elif app.autotune_level == 2:
            effect += " MAX"
        local = (app.outputs[v.local_index][1] if v.local_index is not None else "")
        selected = local.split(" (마이크와 같은 장치)")[0].removesuffix(" (기본)")
        mic = v.mic.get().removesuffix(" (기본)")
        items = self.endpoints.items if self.endpoints else {}
        outputs = [d.name for d in rows if not d.capture]
        default = next((d.name for d in rows if d.default and not d.capture), "")
        state = self.host.state if self.host else {}
        monitoring = live and (app.dual or not virtual)
        local_name = map_output(state, selected, outputs, default, monitoring) if self.endpoints else selected
        if self.preview.active:
            local_name = self.preview.target
        devices = output_devices(rows)
        missing_output = bool(self.endpoints and selected and selected not in outputs)
        self.node_devices.clear()
        cable_target = None
        for key, d in items.items():
            if d.capture:
                if mic and d.name.startswith(mic):
                    self.node_devices["mic"] = d
                if d is cable:
                    self.node_devices["virtual"] = d
            elif d.name == local_name:
                self.node_devices["local"] = d
            elif d.name.lower().startswith("cable input"):
                cable_target = key
        levels = {}
        if self.host:
            self.host.targets = None, cable_target
            state = self.host.state
            if state.get("targets") == self.host.targets:
                levels = state
        self.preview_button.setText("최종 듣기 끄기" if self.preview.active else "최종 입력 듣기")
        set_on(self.preview_button, self.preview.active,
               self.preview.active or (enabled and available and "local" in self.node_devices))
        self.paths = routes(state, local_name)
        self.local.setText("출력 분리됨" if missing_output else "내 출력 장치")
        if missing_output:
            self.local.setEnabled(False)
            explain = "선택한 출력이 분리됐습니다. 마이크를 들으려면 내 목소리 듣기에서 다른 장치를 선택하세요."
        if self.paths.direct:
            explain = "Chrome이 가상 마이크로 직접 재생 중입니다. 공유를 꺼도 소리가 들어갈 수 있어요."
        elif self.paths.other and not self.paths.local:
            explain = "Chrome 재생 장치    " + " · ".join(self.paths.other)
        if self.preview.active:
            explain = "CABLE Output을 그대로 듣는 중입니다. Chrome 원래 소리도 함께 들릴 수 있어요."
        self.explain.setText(explain)
        warn = app.clip_until > time.monotonic() or missing_output
        polish_tone(self.explain, "red" if warn else "quiet")
        # The app's mic labels are shortened ("USB 마이크"), so a mic that never matched an
        # endpoint proves nothing: only one seen in Windows and then gone counts as unplugged.
        if "mic" in self.node_devices:
            self.mic_seen = mic
        missing_mic = bool(self.endpoints and mic and mic == getattr(self, "mic_seen", None)
                           and "mic" not in self.node_devices)
        mic_row = self.node_devices.get("mic")
        self.diagram.draw(device_title(mic_row) if mic_row else mic,
                          local_name,
                          audible, virtual, music,
                          v.level if live else 0, self.stereo.peak, cable.level if cable else 0,
                          available, effect, app.monitor.input_db() if live else None,
                          levels.get("Cable"),
                          self.node_devices["local"].level if "local" in self.node_devices else 0,
                          self.paths, app.dual,
                          "local" in self.node_devices and (self.node_devices["local"].muted or
                                                            self.node_devices["local"].percent == 0),
                          bool(cable and (cable.muted or cable.percent == 0)),
                          app.monitor.peak_db() if live else None, live,
                          missing_mic=missing_mic,
                          missing_output=missing_output, preview=self.preview.active,
                          tuned=bool(app.autotune_level), default_output=default,
                          devices=devices, partner=companion(mic_row, devices))
        self.stations.set_rows(rows)
        # One source of truth: the legend says what the map draws.
        self._legend(bool(self.diagram.running(VOICE)), bool(self.diagram.running(CHROME)),
                     "virtual" in self.diagram.active)

    def _legend(self, voice, chrome, cable):
        for letter, running in (("V", voice), ("C", chrome), ("M", cable), ("L", self.preview.active)):
            widget = self.legend[letter]
            widget.setText("운행 중" if running else "운행 중지")
            polish_tone(widget, {"V": "voice", "C": "chrome", "M": "virtual", "L": "listen"}[letter]
                        if running else "quiet")


def picked(button, on):
    if button.property("picked") != ("true" if on else "false"):
        polish(button, picked=on)


def polish_tone(widget, tone):
    if widget.property("tone") != tone:
        polish(widget, tone=tone)
