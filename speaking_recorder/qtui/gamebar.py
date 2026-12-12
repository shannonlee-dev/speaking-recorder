"""녹화 소리: Xbox Game Bar setup and the sound a recording should carry.
Never simulate Game Bar keystrokes."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.gamebar import preview
from . import theme
from .app_mixer import Text, badge, type_css
from .kit import Combo, pill, set_on

PAGE_STYLE = f"""
QFrame#Board {{ background: {theme.PANEL}; border: 1px solid {theme.LINE}; border-radius: 14px; }}
QFrame#Rule {{ background: {theme.LINE}; border: 0; }}
QLabel#Key {{
  background: {theme.RAISED}; color: {theme.TEXT}; border: 1px solid {theme.LINE};
  border-radius: 6px; padding: 2px 8px; font-weight: 600;
}}
"""

# How each predicted state reads: a filled tag when the sound is in the video, a quiet one
# when it is not, an amber outline when the owner has to check. Shape and word, not colour alone.
TAGS = {
    "in": f"background: {theme.TEXT}; color: {theme.INK}; border: 1px solid {theme.TEXT};",
    "out": f"background: transparent; color: {theme.QUIET}; border: 1px solid {theme.TRACK};",
    "check": f"background: transparent; color: {theme.AMBER}; border: 1px solid {theme.AMBER};",
}
TAG_OF = {"포함": "in", "제외": "out"}


def saved_settings():
    """What Windows has stored for Game Bar audio and microphone capture."""
    import winreg

    def flag(key, name):
        try:
            return "켜짐" if winreg.QueryValueEx(key, name)[0] else "꺼짐"
        except OSError:
            return "미확인"

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\GameDVR") as key:
            return flag(key, "AudioCaptureEnabled"), flag(key, "MicrophoneCaptureEnabled")
    except OSError:
        return "미확인", "미확인"


def _level(control):
    """A volume the view holds as a Tk-style variable (get) or a Qt slider (value)."""
    return control.get() if hasattr(control, "get") else control.value()


def _press(button):
    """Run a view button: kit.Action and Tk buttons invoke(), a QPushButton click()s."""
    (getattr(button, "invoke", None) or button.click)()


def ring(size=22):
    """A station: a paper ring on the panel, for sounds that run no line of their own."""
    label = QLabel()
    label.setFixedSize(size, size)
    label.setStyleSheet(f"border: 3px solid {theme.TEXT}; border-radius: {size // 2}px;"
                        f" background: {theme.PANEL};")
    return label


def rule():
    line = QFrame()
    line.setObjectName("Rule")
    line.setFixedHeight(1)
    return line


def key(text):
    label = QLabel(text)
    label.setObjectName("Key")
    return label


class GameBar:
    def __init__(self, desk):
        self.desk = desk
        self.frame = page = QWidget()
        page.setObjectName("Page")
        page.setStyleSheet(PAGE_STYLE)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(32, 26, 32, 22)
        outer.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(Text("Xbox Game Bar 녹화 준비", kind="heading"))
        head.addStretch(1)
        self.saved = Text("", tone="quiet", tabular=True, size=12)
        head.addWidget(self.saved)
        head.addWidget(pill("Windows 캡처 설정", self.open_settings))
        outer.addLayout(head)
        outer.addSpacing(20)

        body = QHBoxLayout()
        body.setSpacing(16)
        outer.addLayout(body, 1)
        left, right = QFrame(), QFrame()
        for board in (left, right):
            board.setObjectName("Board")
        left.setFixedWidth(460)
        body.addWidget(left)
        body.addWidget(right, 1)

        # Left: what to pick in Game Bar for this recording, and what goes to the virtual mic.
        lay = QVBoxLayout(left)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(0)
        lay.addWidget(Text("녹화할 때마다 선택", kind="title"))
        lay.addSpacing(6)
        hint = Text("아래 조건에 맞춰 Game Bar에서도 직접 설정하세요.", tone="amber", kind="small")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addSpacing(16)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        def choice(row, title, values):
            grid.addWidget(Text(title, tone="quiet"), row, 0)
            box = Combo()
            box.configure(values=values)
            box.current(0)
            box.bind("<<ComboboxSelected>>", lambda _: self.update())
            grid.addWidget(box, row, 1)
            return box

        self.mode = choice(0, "녹음할 오디오", ("게임", "모두 · 다른 앱과 시스템 포함", "없음 · 무음 영상"))
        self.mic = choice(1, "녹화 마이크", ("끔", "가상 마이크 · CABLE Output", "실제 마이크 · 원본"))
        self.chat = choice(2, "팀원 목소리 출처",
                           ("잘 모르겠어요", "게임 소리에 섞여 있음", "별도 통화 앱", "공유하는 Chrome 탭"))
        lay.addSpacing(28)
        send = QHBoxLayout()
        send.setSpacing(10)
        send.addWidget(badge("M", theme.VIRTUAL, 24))
        send.addWidget(Text("가상 마이크로 보내는 소리", kind="title"), 1)
        lay.addLayout(send)
        lay.addSpacing(14)
        self.voice = pill("내 목소리 보내기", self.toggle_voice, role="voice")
        lay.addWidget(self.voice)
        lay.addSpacing(8)
        self.chrome = pill("Chrome 보내기", desk.toggle_share, role="chrome")
        lay.addWidget(self.chrome)
        lay.addSpacing(12)
        note = Text("두 버튼은 음성 채팅에도 즉시 반영됩니다.\nChrome 안의 통화와 알림도 함께 전달됩니다.",
                    tone="quiet", kind="small")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        lay.addWidget(pill("소리 지도에서 장치·음량 조절", desk.show_map))

        # Right: the predicted soundtrack, one source per row.
        lay = QVBoxLayout(right)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(0)
        lay.addWidget(Text("영상에 들어갈 소리", kind="title"))
        lay.addSpacing(6)
        lay.addWidget(Text("선택한 녹화 조건과 현재 송출 기준의 예상입니다.", tone="quiet", kind="small"))
        lay.addSpacing(14)
        lay.addWidget(rule())
        self.rows = []
        markers = (ring(), ring(), badge("V", theme.VOICE, 24), badge("C", theme.CHROME, 24), ring())
        for title, marker in zip(("게임 소리", "팀원 목소리", "내 목소리", "Chrome", "다른 앱·알림"),
                                 markers, strict=True):
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 14, 0, 14)
            row.setSpacing(14)
            holder = QWidget()
            holder.setFixedWidth(24)
            box = QHBoxLayout(holder)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(marker, 0, Qt.AlignmentFlag.AlignCenter)
            row.addWidget(holder)
            name = Text(title, size=14, weight="semibold")
            name.setFixedWidth(110)
            row.addWidget(name)
            state = QLabel()
            state.setAlignment(Qt.AlignmentFlag.AlignCenter)
            state.setFixedSize(84, 26)
            state.setFont(theme.font(12, "semibold"))
            row.addWidget(state)
            row.addSpacing(6)
            reason = Text("", tone="quiet")
            reason.setWordWrap(True)
            row.addWidget(reason, 1)
            lay.addWidget(line)
            lay.addWidget(rule())
            self.rows.append((state, reason))
        lay.addSpacing(18)
        self.guide = Text("", size=14, weight="semibold")
        self.guide.setWordWrap(True)
        lay.addWidget(self.guide)
        lay.addSpacing(6)
        self.warning = Text("", tone="amber")
        self.warning.setWordWrap(True)
        lay.addWidget(self.warning)
        lay.addStretch(1)

        outer.addSpacing(16)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addWidget(Text("게임으로 돌아가서", tone="quiet"))
        for i, (keys, what) in enumerate((("Win + G", "설정 확인"), ("Win + Alt + R", "녹화 시작·종료"),
                                          ("Win + Alt + M", "녹화 중 마이크 전환"))):
            foot.addSpacing(16 if i else 8)
            foot.addWidget(key(keys))
            foot.addWidget(Text(what))
        foot.addStretch(1)
        outer.addLayout(foot)

    @staticmethod
    def _tag(label, text):
        kind = TAG_OF.get(text, "check")
        style = TAGS[kind] + " border-radius: 13px; " + type_css(12, "semibold")
        if label.text() != text:
            label.setText(text)
        if label.styleSheet() != style:
            label.setStyleSheet(style)

    def open_settings(self):
        try:
            os.startfile("ms-settings:gaming-gamedvr")
        except (OSError, AttributeError):
            self.desk.app.show_warning("캡처 설정", "Windows 설정 → 게임 → 캡처를 열어 주세요.")

    def toggle_voice(self):
        app, v = self.desk.app, self.desk.view
        if app.monitor_on and (app.dual or v.monitor_output.current() == v.cable_index):
            if app.dual and app.state == "idle":
                app.toggle_destination(True)
                return
            self.desk.stop_voice()
            return
        if app.state != "idle" or v.cable_index is None:
            return
        if app.monitor_on:
            app.toggle_destination(True)
        else:
            _press(v.cable_button)
            if v.monitor_output.current() == v.cable_index:
                self.desk.toggle_voice()

    def update(self):
        desk, v, app = self.desk, self.desk.view, self.desk.app
        all_audio = self.mode.current() == 1
        silent = self.mode.current() == 2
        self.mic.configure(state="disabled" if silent else "readonly")
        self.chat.configure(state="disabled" if silent else "readonly")
        mic = ("off", "cable", "raw")[self.mic.current()]
        chat = ("unknown", "same", "separate", "browser")[self.chat.current()]
        virtual = v.monitor_output.current() == v.cable_index
        live = app.monitor_on and (virtual or app.dual)
        level = _level(v.monitor_volume)
        voice = live and level > 0
        chrome = desk.stereo.active and desk.stereo.gain > 0
        local = app.monitor_on and not virtual and level > 0
        idle = app.state == "idle"
        voice_text = "내 목소리 보내기 중지" if live else "내 목소리 보내기"
        chrome_text = "Chrome 보내기 중지" if desk.stereo.active else "Chrome 보내기"
        if self.voice.text() != voice_text:
            self.voice.setText(voice_text)
        if self.chrome.text() != chrome_text:
            self.chrome.setText(chrome_text)
        set_on(self.voice, live, live or (idle and v.cable_index is not None), role="voice")
        set_on(self.chrome, desk.stereo.active, desk.stereo.active or (
            idle and desk.cable is not None and app.native_audio), role="chrome")
        result = preview(all_audio, mic, voice, chrome, chat, local, silent)
        for (state, reason), (label, detail) in zip(self.rows, result, strict=True):
            self._tag(state, label)
            reason.configure(text=detail)
        source = ("끔", "켬 · CABLE Output", "켬 · 실제 마이크")[self.mic.current()]
        guide = f"Game Bar에서 확인    {self.mode.get().split(' ·')[0]}    /    마이크 {source}"
        note = "10초 시험 녹화 후 Win + G 갤러리에서 실제 소리를 확인하세요."
        if silent:
            guide = "Game Bar에서 확인    녹음할 오디오 없음 · 마이크 끔"
            note = "무음 녹화와 별개로 가상 마이크 송출은 계속됩니다."
        elif mic == "cable":
            cable = next((d for d in desk.endpoints.items.values()
                          if d.capture and d.name.lower().startswith("cable output")),
                         None) if desk.endpoints else None
            if cable is None or cable.muted or cable.percent == 0:
                note = "CABLE Output의 연결·음소거·음량을 먼저 확인하세요."
            elif not (voice or chrome):
                note = "현재 가상 마이크로 보내는 소리가 없습니다."
            else:
                note = "Game Bar 입력이 CABLE Output인지 확인하세요. 기본 마이크와 다를 수 있어요."
        elif mic == "raw" and app.monitor_on and app.monitor.using_native:
            note = "마이크를 Audio Tower가 독점 중이면 원본 녹음이 안 될 수 있어요."
        self.guide.configure(text=guide)
        self.warning.configure(text=note)
