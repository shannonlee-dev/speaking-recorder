"""Desktop control surface shared with the recording studio."""

import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

from ..booster import AudioHost, db_label
from ..chrome import ChromeCapture
from .. import tune
from ..config import APP_NAME
from ..core.routes import companion, device_title, is_cable, map_output, routes
from ..core.routes import outputs as output_devices
from ..core.stereo import CablePreview, StereoSend, cable_output
from ..endpoints import Endpoints, set_default
from .app_mixer import AppMixer
from .gamebar import GameBar, saved_settings
from .signal_map import AMBER, BG, BLUE, CORAL, DIM, FACE, LINE, MINT, PANEL, WHITE, Diagram
from .song import SELF
from .theme import center_window


def button(parent, text, action, **options):
    return tk.Button(parent, text=text, command=action, bg=LINE, fg=WHITE,
                     activebackground=WHITE, activeforeground=BG, relief="flat",
                     disabledforeground="#8999aa", padx=12, pady=6, bd=0, cursor="hand2",
                     font=(FACE, 10, "bold"), **options)


def caption(parent, text, size=10, color=DIM, bold=False, **options):
    return tk.Label(parent, text=text, fg=color, bg=parent["bg"], anchor="w",
                    font=(FACE, size, "bold" if bold else "normal"), **options)


def switch(widget, active, color, enabled=True):
    widget.configure(bg=color if active else LINE, fg=BG if active else WHITE,
                     state="normal" if enabled else "disabled")


class Console:
    def __init__(self, app):
        self.app = app
        self.root, self.view = app.root, app.view
        root, s = self.root, self.view.scale
        self.stereo = StereoSend(app.audio, ChromeCapture() if app.native_audio else None)
        self.preview = CablePreview(app.audio)
        self.restore_dual = False
        self.endpoints = None
        self.host = AudioHost() if app.native_audio else None
        self.node_devices = {}
        self.tune_back = None
        self.app_mixer = None
        self.refresh_at = 0
        self.cable = None
        self.closed = False
        self.view.body.pack_forget()
        root.title(APP_NAME)
        root.configure(bg=BG)
        header = tk.Frame(root, bg=BG, padx=24, pady=13)
        header.pack(fill="x")
        caption(header, APP_NAME, 16, WHITE, True).pack(side="left", padx=(0, 32))
        self.map_button = button(header, "소리 지도", self.show_map)
        self.studio_button = button(header, "녹음실", self.show_studio)
        self.map_button.pack(side="left")
        self.mixer_button = button(header, "앱별 믹서", self.show_mixer)
        self.mixer_button.pack(side="left", padx=4)
        self.video_button = button(header, "영상 녹화", self.show_video)
        self.video_button.pack(side="left", padx=(0, 4))
        self.video = None
        self.studio_button.pack(side="left")
        self.stop_button = button(header, "송출·듣기 중지", self.stop_all)
        self.stop_button.pack(side="right")
        self.summary = caption(header, "", 10, WHITE, True)
        self.summary.pack(side="right", padx=18)
        tk.Frame(root, bg=LINE, height=1).pack(fill="x")
        self.home = tk.Frame(root, bg=BG, padx=24, pady=14)
        # The map takes every extra pixel; the device list keeps a fixed side column.
        self.home.columnconfigure(0, weight=1)
        self.home.columnconfigure(1, minsize=round(340*s), weight=0)
        self.home.rowconfigure(0, weight=1)
        main = tk.Frame(self.home, bg=BG, width=round(694*s))
        main.grid(row=0, column=0, sticky="nsew", padx=(0, 22))
        main.pack_propagate(False)
        top = tk.Frame(main, bg=BG)
        top.pack(fill="x")
        caption(top, "소리 흐름", 15, WHITE, True).pack(side="left")
        self.preview_button = button(top, "최종 입력 듣기", self.toggle_preview)
        self.preview_button.pack(side="right")
        caption(top, "● 연결   ○ 대기   ⊘ 분리    ·    선을 눌러 켜고 끄기    ·    입력 3초 평균", 9).pack(
            side="right", padx=12)
        self.explain = caption(main, "", 10, DIM, width=1)
        self.explain.pack(fill="x", pady=(5, 0))
        canvas = tk.Canvas(main, bg=BG, bd=0, highlightthickness=0)
        self._strips(main)
        canvas.pack(fill="both", expand=True)
        panel = tk.Frame(self.home, bg=PANEL, padx=16, pady=10)
        panel.grid(row=0, column=1, sticky="nsew")
        line = tk.Frame(panel, bg=PANEL)
        line.pack(fill="x")
        caption(line, "Windows 장치", 12, WHITE, True).pack(side="left")
        self.refresh = button(line, "새로고침", self.rescan)
        self.refresh.pack(side="right")
        pick = tk.Frame(panel, bg=PANEL)
        pick.pack(fill="x", pady=(8, 0))
        caption(pick, "기본 출력", 10, WHITE, True).pack(side="left", padx=(0, 10))
        # Where Windows sends every other app (games, Edge, Discord); not my voice.
        self.default_output = ttk.Combobox(pick, state="readonly", style="Song.TCombobox")
        self.default_output.pack(side="left", fill="x", expand=True)
        self.default_output.bind("<<ComboboxSelected>>", lambda _: self.make_default())
        button(panel, "Windows 소리 설정 열기", self.settings).pack(side="bottom", fill="x")
        caption(panel, "장치를 눌러 Windows 음량과 음소거를 조절하세요.", 9).pack(
            side="bottom", pady=7, fill="x")
        inventory = tk.Canvas(panel, bg=PANEL, bd=0, highlightthickness=0, width=1, height=1)
        inventory.configure(cursor="hand2")
        inventory.bind("<Button-1>", self.edit_device)
        scroll = ttk.Scrollbar(panel, command=inventory.yview)
        inventory.configure(yscrollcommand=scroll.set, yscrollincrement=round(20*s))
        inventory.bind("<MouseWheel>", lambda e: inventory.yview_scroll(-int(e.delta/40), "units"))
        scroll.pack(side="right", fill="y", pady=(6, 0))
        inventory.pack(fill="both", expand=True, padx=(0, 8))
        self.diagram = Diagram(canvas, inventory, s)
        canvas.configure(cursor="hand2")
        canvas.bind("<Button-1>", self.click_node)
        self.show_map()
        self.render()
        center_window(root, round(1380*s), round(780*s))
        root.bind("<Control-Shift-X>", lambda _: self.stop_all())
        root.bind("<Destroy>", self._destroy, add="+")
        self.tick_id = root.after(80, self.tick)

    def _strips(self, main):
        strip = tk.Frame(main, bg=PANEL, padx=16, pady=12)
        strip.pack(side="bottom", fill="x")
        strip.columnconfigure(1, weight=1)
        strip.columnconfigure(2, weight=1)
        caption(strip, "마이크", 11, WHITE, True).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.mic = ttk.Combobox(strip, state="readonly", width=14, style="Song.TCombobox")
        self.mic.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.mic.bind("<<ComboboxSelected>>", lambda _: self.select(self.mic, self.view.mic))
        self.voice = button(strip, "마이크 켜기", self.toggle_voice, width=12)
        self.voice.grid(row=0, column=3, padx=(12, 0))
        self.mic_gain = self._slider(strip, 0, MINT, 100, 200, self.voice_gain)
        caption(strip, "내 목소리 듣기").grid(row=1, column=0, sticky="w", pady=10)
        # The earphones for my voice only; the virtual mic has its own button.
        self.output = ttk.Combobox(strip, state="readonly", width=16, style="Song.TCombobox")
        self.output.grid(row=1, column=1, sticky="ew", padx=(0, 8))
        self.output.bind("<<ComboboxSelected>>", lambda _: self.app.choose_local(self.output.get()))
        dest = tk.Frame(strip, bg=PANEL)
        dest.grid(row=1, column=2, columnspan=2, sticky="e")
        self.local = button(dest, "내 출력 장치", lambda: self.app.toggle_destination(False))
        self.virtual = button(dest, "가상 마이크", lambda: self.app.toggle_destination(True))
        self.local.pack(side="left", padx=5)
        self.virtual.pack(side="left")
        self.voice_info = caption(strip, "", 9, DIM, width=1)
        self.voice_info.grid(row=2, column=0, columnspan=4, sticky="ew")
        tk.Frame(strip, bg=LINE, height=1).grid(row=3, column=0, columnspan=4, sticky="ew", pady=10)
        caption(strip, "스믹", 11, WHITE, True).grid(row=4, column=0, sticky="w")
        caption(strip, "Chrome → 가상 마이크", 10, BLUE, True).grid(row=4, column=1, sticky="w")
        self.chrome_gain = self._slider(strip, 4, BLUE, 35, 100, self.share_gain)
        self.share = button(strip, "공유 켜기", self.toggle_share, width=12)
        self.share.grid(row=4, column=3, padx=(12, 0))
        self.notice = caption(strip, "", 9, AMBER, width=1)
        self.notice.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(6, 0))

    @staticmethod
    def _slider(parent, row, color, value, maximum, command):
        line = tk.Frame(parent, bg=PANEL)
        line.grid(row=row, column=2, sticky="ew", padx=(8, 0))
        label = caption(line, f"{value}%", 10, WHITE, width=5)
        label.pack(side="right")

        def change(v):
            label.configure(text=f"{v}%")
            command(int(v))

        control = tk.Scale(line, from_=0, to=maximum, showvalue=False, orient="horizontal",
                           sliderrelief="flat", bd=0, highlightthickness=0, sliderlength=14,
                           width=12, bg=color, activebackground=WHITE, troughcolor=LINE)
        control.readout = caption(line, "꺼짐", 10, color, True, width=12)
        control.readout.pack(side="left")
        control.set(value)
        control.configure(command=change)
        control.pack(fill="x", expand=True, padx=5)
        return control

    def voice_gain(self, value):
        self.view.monitor_volume.set(value)
        self.app.set_monitor_volume(value)

    def share_gain(self, value):
        self.stereo.gain = value / 100

    def show_video(self):
        self.hide_mixer()
        self.view.body.pack_forget()
        self.home.pack_forget()
        if not self.video:
            self.video = GameBar(self, button, caption, switch)
        self.video.frame.pack(fill="both", expand=True)
        switch(self.video_button, True, MINT)
        switch(self.map_button, False, MINT)
        switch(self.studio_button, False, MINT)
        self.video.update()
        self.refresh_at = 0

    def hide_video(self):
        if self.video:
            self.video.frame.pack_forget()
        switch(self.video_button, False, MINT)

    def show_mixer(self):
        if not self.host:
            self.app.show_warning("앱별 믹서", "Windows 오디오 엔진이 필요합니다.")
            return
        self.hide_video()
        if not self.app_mixer:
            self.app_mixer = AppMixer(self.root, self.host, button, caption)
        self.home.pack_forget()
        self.view.body.pack_forget()
        self.host.mixer = True
        self.host.controls.configure(self.host.controls.sink)
        self.app_mixer.frame.pack(fill="both", expand=True)
        self.app_mixer.update()
        switch(self.mixer_button, True, MINT)
        switch(self.map_button, False, MINT)
        switch(self.studio_button, False, MINT)

    def hide_mixer(self):
        if self.app_mixer:
            self.host.mixer = False
            self.app_mixer.frame.pack_forget()
        switch(self.mixer_button, False, MINT)

    def show_map(self):
        self.hide_video()
        self.hide_mixer()
        self.view.body.pack_forget()
        self.home.pack(fill="both", expand=True)
        switch(self.map_button, True, MINT)
        switch(self.studio_button, False, MINT)

    def show_studio(self):
        self.stop_preview()
        self.hide_video()
        self.hide_mixer()
        self.home.pack_forget()
        self.view.body.pack(fill="both", expand=True)
        switch(self.map_button, False, MINT)
        switch(self.studio_button, True, MINT)

    @staticmethod
    def select(src, target):
        if src.current() >= 0 and str(target["state"]) == "readonly":
            target.current(src.current())
            target.event_generate("<<ComboboxSelected>>")

    def rescan(self):
        self.refresh_at = 0
        self.app.refresh_devices()

    def edit_device(self, event):
        y = event.widget.canvasy(event.y)
        row = next((r for low, high, r in self.diagram.hits if low <= y < high), None)
        if row is not None:
            self.device_dialog(row)

    def click_node(self, event):
        for kind, (x, y, w, half) in self.diagram.nodes.items():
            if x <= event.x <= x + w and abs(event.y - y) <= half:
                if kind == "boost":
                    self.show_mixer()
                elif kind == "steps":
                    lines = [" → ".join(chain) for chain in self.paths.playback]
                    messagebox.showinfo("Chrome 재생 경로", "\n".join(lines), parent=self.root)
                elif kind == "receivers":
                    names = self.paths.receivers
                    text = "조회할 수 없습니다." if names is None else (
                        "\n".join(names) or "감지된 앱이 없습니다.")
                    messagebox.showinfo("CABLE Output 입력을 연 앱",
                                        text + "\n\n입력을 열어 둔 상태입니다. 실제 녹화나 상대방 수신 여부는 해당 앱에서 확인하세요.",
                                        parent=self.root)
                elif kind == "browser":
                    dialog = tk.Toplevel(self.root, bg=PANEL, padx=24, pady=18)
                    dialog.title("Chrome 공유 음량")
                    dialog.transient(self.root)
                    caption(dialog, "가상 마이크에 보낼 Chrome 소리", 12, BLUE, True).pack()
                    caption(dialog, "내가 듣는 음량은 앱별 믹서에서 조절하세요.").pack(pady=6)
                    level = tk.Scale(dialog, from_=0, to=100, orient="horizontal", length=320,
                                     bg=PANEL, fg=WHITE, troughcolor=LINE, highlightthickness=0,
                                     command=lambda n: self.chrome_gain.set(int(n)))
                    level.set(self.chrome_gain.get())
                    level.pack(fill="x")
                    button(dialog, "닫기", dialog.destroy).pack(pady=(10, 0))
                    dialog.grab_set()
                    dialog.bind("<Escape>", lambda _: dialog.destroy())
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
                else:
                    self.app.show_warning("장치 확인", "연결된 장치를 찾을 수 없습니다.")
                return
        # Off the nodes: an edge switches its connection.
        edge = self.diagram.edge_at(event.x, event.y)
        if edge:
            self.toggle_edge(edge)

    def toggle_edge(self, key):
        """A click on an edge switches that connection, as its button does: a dashed edge
        turns on, a lit one turns off."""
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
        Windows always sends to one default device, so the lit edge cannot be switched off."""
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
        dialog = tk.Toplevel(self.root, bg=PANEL, padx=22, pady=18)
        dialog.title("Windows 장치 음량")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        caption(dialog, row.name, 11, WHITE, True, wraplength=380).pack(fill="x")
        caption(dialog, "바로 적용되며 이 장치를 쓰는 다른 앱에도 적용됩니다.", 9, AMBER).pack(fill="x", pady=6)
        original = row.percent, row.muted
        mute = tk.BooleanVar(dialog, value=row.muted)

        def apply(*_):
            # Live while dragging or ticking; a failure (device gone) closes the dialog.
            if not dialog.winfo_exists():
                return
            try:
                row.apply(volume.get(), mute.get())
            except OSError as exc:
                messagebox.showerror("장치 변경 실패", str(exc), parent=dialog)
                dialog.destroy()

        def cancel():
            try:
                row.apply(*original)
            except OSError:
                pass
            dialog.destroy()

        volume = tk.Scale(dialog, from_=0, to=100, orient="horizontal", length=360,
                          bg=PANEL, fg=WHITE, troughcolor=LINE, highlightthickness=0)
        volume.set(row.percent)
        volume.configure(command=apply)  # after set(), so opening changes nothing
        volume.pack(fill="x")
        tk.Checkbutton(dialog, text="음소거", variable=mute, command=apply, bg=PANEL, fg=WHITE,
                       selectcolor=BG, activebackground=PANEL, activeforeground=WHITE,
                       font=(FACE, 10)).pack(anchor="w", pady=10)

        button(dialog, "닫기", dialog.destroy).pack(side="right")
        button(dialog, "취소", cancel).pack(side="right", padx=8)
        dialog.bind("<Escape>", lambda _: cancel())
        dialog.geometry(f"+{self.root.winfo_rootx()+140}+{self.root.winfo_rooty()+110}")
        dialog.grab_set()

    def settings(self):
        try:
            os.startfile("ms-settings:sound")
        except OSError as exc:
            self.app.show_warning("Windows 소리 설정", str(exc))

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
                if self.video and self.video.frame.winfo_manager():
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
            self.summary.configure(text=f"장치 확인 필요  ·  {exc}", fg=CORAL)
        finally:
            if not self.closed:
                self.tick_id = self.root.after(120, self.tick)

    def _destroy(self, event):
        if event.widget is self.root:
            self.close()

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
            status += "   ·   " + " + ".join(sent)
        elif live or sharing:
            status = "내 출력 장치로 듣는 중" if audible else "음량 0%  ·  출력 없음"
        else:
            status = "마이크·공유 꺼짐"
        if self.preview.active:
            status += "  ·  최종 입력 듣는 중"
        if app.state == "recording":
            status += "    /    녹음 중 " + v.timer.get()
        elif sharing and self.view.body.winfo_manager():
            status += "    /    녹음실 녹음은 공유 끄기"
        if self.host and any(a["IsBoosting"] for a in self.host.state.get("Apps") or []):
            status += "    /    앱 증폭 중"
        self.summary.configure(text=status, fg=CORAL if sent or app.state == "recording" else DIM)
        self.stop_button.configure(fg=CORAL if live or sharing or self.preview.active else WHITE)
        if self.video and self.video.frame.winfo_manager():
            self.video.update()
        if self.host and self.host.mixer:
            self.app_mixer.update()
        if not self.home.winfo_manager():
            return
        for dest, source in ((self.mic, v.mic),):
            if dest["values"] != source["values"]:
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
            self.mic_gain.set(v.monitor_volume.get())
        self.mic_gain.readout.configure(text=db_label(app.monitor.output_db()) if live else "꺼짐")
        self.chrome_gain.readout.configure(text=db_label(self.stereo.level.db) if sharing else "꺼짐")
        self.voice.configure(text="마이크 끄기" if live else "마이크 켜기")
        self.share.configure(text="공유 끄기" if sharing else "공유 켜기")
        rows = list(self.endpoints.items.values()) if self.endpoints else []
        self.update_default(rows)
        cable = next((d for d in rows if d.capture and d.name.lower().startswith("cable output")), None)
        available = self.cable is not None and cable is not None
        switch(self.voice, live, MINT, live or (enabled and bool(app.outputs)))
        switch(self.share, sharing, BLUE, sharing or (enabled and available))
        switch(self.local, bool(app.outputs) and (app.dual or not virtual), MINT, enabled and v.local_index is not None)
        switch(self.virtual, virtual, MINT, enabled and v.cable_index is not None)
        self.refresh.configure(state="normal" if enabled else "disabled")
        if not app.native_audio:
            note = "Chrome 공유를 사용할 수 없습니다. 오디오 엔진을 확인하세요."
        elif not available:
            note = "VB-CABLE 연결을 확인하고 앱을 다시 열어 주세요."
        elif not enabled:
            note = "녹음과 Chrome 공유는 동시에 사용할 수 없습니다."
        else:
            note = "Chrome 전체 탭의 소리와 통화·알림도 포함됩니다. 공유 중에는 녹음할 수 없습니다."
        self.notice.configure(text=note)
        self.voice_info.configure(text=v.monitor_status.get() if live else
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
            hint = "내 목소리 듣기와 가상 마이크를 함께 켤 수 있어요. 파란 선은 Chrome 소리입니다."
        self.explain.configure(text=hint)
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
        self.preview_button.configure(text="최종 듣기 끄기" if self.preview.active else "최종 입력 듣기")
        switch(self.preview_button, self.preview.active, AMBER,
               self.preview.active or (enabled and available and "local" in self.node_devices))
        self.paths = routes(state, local_name)
        self.local.configure(text="출력 분리됨" if missing_output else
                             "내 출력 장치")
        if missing_output:
            self.local.configure(state="disabled")
            self.explain.configure(text="선택한 출력이 분리됐습니다. 마이크를 들으려면 내 목소리 듣기에서 다른 장치를 선택하세요.")
        if self.paths.direct:
            self.explain.configure(text="Chrome이 가상 마이크로 직접 재생 중입니다. 공유를 꺼도 소리가 들어갈 수 있어요.")
        elif self.paths.other and not self.paths.local:
            self.explain.configure(text="Chrome 재생 장치    " + " · ".join(self.paths.other))
        if self.preview.active:
            self.explain.configure(text="CABLE Output을 그대로 듣는 중입니다. Chrome 원래 소리도 함께 들릴 수 있어요.")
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
        self.diagram.devices(rows)

