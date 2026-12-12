"""Xbox Game Bar setup and predicted audio. Never simulate Game Bar keystrokes."""

import os
import tkinter as tk
from tkinter import ttk

from ..core.gamebar import preview
from .signal_map import AMBER, BG, CORAL, DIM, MINT, PANEL, WHITE


def saved_settings():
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


class GameBar:
    def __init__(self, desk, button, caption, switch):
        self.desk, self.switch = desk, switch
        self.frame = page = tk.Frame(desk.root, bg=BG, padx=24, pady=16)
        head = tk.Frame(page, bg=BG)
        head.pack(fill="x", pady=(0, 14))
        caption(head, "Xbox Game Bar 녹화 준비", 16, WHITE, True).pack(side="left")
        button(head, "Windows 캡처 설정", self.open_settings).pack(side="right")
        self.saved = caption(head, "", 9)
        self.saved.pack(side="right", padx=16)
        footer = tk.Frame(page, bg=BG)
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        caption(footer, "게임으로 돌아가서   Win + G   설정 확인     /     Win + Alt + R   녹화 시작·종료     /     Win + Alt + M   녹화 중 마이크 전환",
                10, WHITE).pack(anchor="w")
        left = tk.Frame(page, bg=PANEL, padx=20, pady=14)
        left.pack(side="left", fill="y", padx=(0, 16))
        right = tk.Frame(page, bg=PANEL, padx=20, pady=14)
        right.pack(side="left", fill="both", expand=True)
        caption(left, "녹화할 때마다 선택", 13, WHITE, True).pack(fill="x")
        caption(left, "아래 조건에 맞춰 Game Bar에서도 직접 설정하세요.", 9, AMBER).pack(
            fill="x", pady=(4, 10))

        def choice(title, values):
            row = tk.Frame(left, bg=PANEL)
            row.pack(fill="x", pady=4)
            caption(row, title, 10, WHITE, width=15).pack(side="left")
            box = ttk.Combobox(row, values=values, width=27, state="readonly",
                               style="Song.TCombobox")
            box.current(0)
            box.pack(side="right")
            box.bind("<<ComboboxSelected>>", lambda _: self.update())
            return box

        self.mode = choice("녹음할 오디오", ("게임", "모두 · 다른 앱과 시스템 포함", "없음 · 무음 영상"))
        self.mic = choice("녹화 마이크", ("끔", "가상 마이크 · CABLE Output", "실제 마이크 · 원본"))
        self.chat = choice("팀원 목소리 출처", ("잘 모르겠어요", "게임 소리에 섞여 있음", "별도 통화 앱", "공유하는 Chrome 탭"))
        caption(left, "가상 마이크로 보내는 소리", 11, WHITE, True).pack(fill="x", pady=(16, 4))
        self.voice = button(left, "내 목소리 보내기", self.toggle_voice)
        self.voice.pack(fill="x", pady=3)
        self.chrome = button(left, "Chrome 보내기", desk.toggle_share)
        self.chrome.pack(fill="x", pady=3)
        caption(left, "두 버튼은 음성 채팅에도 즉시 반영됩니다.\nChrome 안의 통화와 알림도 함께 전달됩니다.",
                9, AMBER, justify="left").pack(fill="x", pady=(6, 0))
        button(left, "소리 지도에서 장치·음량 조절", desk.show_map).pack(side="bottom", fill="x", pady=4)

        caption(right, "영상에 들어갈 소리", 13, WHITE, True).pack(fill="x")
        caption(right, "선택한 녹화 조건과 현재 송출 기준의 예상입니다.", 9).pack(
            fill="x", pady=(4, 10))
        self.rows = []
        for title in ("게임 소리", "팀원 목소리", "내 목소리", "Chrome", "다른 앱·알림"):
            row = tk.Frame(right, bg=PANEL)
            row.pack(fill="x", expand=True)
            caption(row, title, 10, WHITE, True, width=14).pack(side="left")
            state = caption(row, "", 10, MINT, True, width=11)
            state.pack(side="left")
            reason = caption(row, "", 9, DIM, justify="left", wraplength=round(355*desk.view.scale))
            reason.pack(side="left", fill="x", expand=True)
            self.rows.append((state, reason))
        self.guide = caption(right, "", 10, WHITE, True, justify="left")
        self.guide.pack(fill="x", pady=(12, 4))
        self.warning = caption(right, "", 9, AMBER, justify="left")
        self.warning.pack(fill="x", pady=4)

    def open_settings(self):
        try:
            os.startfile("ms-settings:gaming-gamedvr")
        except OSError:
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
            v.cable_button.invoke()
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
        voice = live and v.monitor_volume.get() > 0
        chrome = desk.stereo.active and desk.stereo.gain > 0
        local = app.monitor_on and not virtual and v.monitor_volume.get() > 0
        idle = app.state == "idle"
        self.voice.configure(text="내 목소리 보내기 중지" if live else "내 목소리 보내기")
        self.chrome.configure(text="Chrome 보내기 중지" if desk.stereo.active else "Chrome 보내기")
        self.switch(self.voice, live, MINT, live or (idle and v.cable_index is not None))
        self.switch(self.chrome, desk.stereo.active, MINT, desk.stereo.active or (
            idle and desk.cable is not None and app.native_audio))
        colors = {"포함": MINT, "제외": DIM, "중복 주의": CORAL}
        result = preview(all_audio, mic, voice, chrome, chat, local, silent)
        for (state, reason), (label, detail) in zip(self.rows, result, strict=True):
            state.configure(text=label, fg=colors.get(label, AMBER))
            reason.configure(text=detail)
        source = ("끔", "켬 · CABLE Output", "켬 · 실제 마이크")[self.mic.current()]
        self.guide.configure(text=f"Game Bar에서 확인    {self.mode.get().split(' ·')[0]}    /    마이크 {source}")
        note = "10초 시험 녹화 후 Win + G 갤러리에서 실제 소리를 확인하세요."
        if silent:
            self.guide.configure(text="Game Bar에서 확인    녹음할 오디오 없음 · 마이크 끔")
            note = "무음 녹화와 별개로 가상 마이크 송출은 계속됩니다."
        elif mic == "cable":
            cable = next((d for d in desk.endpoints.items.values()
                          if d.capture and d.name.lower().startswith("cable output")), None) if desk.endpoints else None
            if cable is None or cable.muted or cable.percent == 0:
                note = "CABLE Output의 연결·음소거·음량을 먼저 확인하세요."
            elif not (voice or chrome):
                note = "현재 가상 마이크로 보내는 소리가 없습니다."
            else:
                note = "Game Bar 입력이 CABLE Output인지 확인하세요. 기본 마이크와 다를 수 있어요."
        elif mic == "raw" and app.monitor_on and app.monitor.using_native:
            note = "마이크를 Audio Tower가 독점 중이면 원본 녹음이 안 될 수 있어요."
        self.warning.configure(text=note)

