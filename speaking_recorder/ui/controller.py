"""Coordinate signal routing, live monitoring, recording and take playback."""

from __future__ import annotations

import queue
import tempfile
import threading
import time
from pathlib import Path

from .. import tune
from ..config import SONG, Mode, load_mix, load_settings, save_mix, save_settings
from ..core.devices import microphone_choices, output_choices
from ..core.monitor import Monitor
from ..core.recorder import Recorder, RecordingResult
from ..core.routes import is_cable
from ..core.takes import companions
from ..qtui.song import LISTEN_OFF, SELF, SongView
from ..windows import (
    desktop_folder,
    microphone_access_issue,
    open_folder,
    play_file,
    settings_file,
)

# Input-clipping warning on the status line (it covers the status for CLIP_HOLD seconds).
CLIP_WARNING = "입력이 너무 커요 · 오인페 GAIN을 낮춰 주세요"
CLIP_THRESHOLD = 0.891  # -1 dBFS
CLIP_HOLD = 3.0  # seconds the warning stays up
# What the status line and dialogs call each tune version; VER1 keeps its old name.
TUNE_NAMES = {tune.VER1: "하드튠", tune.VER2: "VER2", tune.VER3: "VER3"}
# Ctrl+T / Ctrl+Y / Ctrl+U pick VER1 / VER2 / VER3; Ctrl+I is SELF (the dry voice).
VERSION_SHORTCUTS = {"t": tune.VER1, "y": tune.VER2, "u": tune.VER3, "i": SELF}


class RecorderApp:
    def __init__(self, root, audio, mode: Mode | None = None, view=SongView):
        open_console = mode is None
        mode = mode or SONG
        self.console = None
        self.root = root
        self.audio = audio
        self.mode = mode
        self.recorder = Recorder(audio)
        self.config = settings_file(mode.settings_name)
        saved, warning = load_settings(self.config)
        self.folder = saved if saved is not None else desktop_folder() / mode.folder_name
        self.state = "idle"
        self.started = None
        self.clip_until = 0.0  # monotonic time the clipping warning ends (0 = not shown)
        self.clip_restore = ""  # the status the warning covers, put back when it ends
        self.last_file = None
        self.playable = False
        self.close_mode = None
        self.device_events = queue.Queue()
        self.devices = []
        self.outputs = []
        self.local_output = None
        self.dual = False
        self.monitor = None
        # The DLL's monitor and MR capture need the real sound card, not a test double.
        self.native_audio = (mode is SONG and getattr(audio, "__name__", "") == "sounddevice"
                             and tune.available())
        if mode is SONG:
            self.monitor = Monitor(audio, tune.NativeMonitor() if self.native_audio else None)
        self.recording_via_monitor = False
        self.monitor_on = False
        self.loopback_ok = True  # MR capture worked or was not tried yet this session
        self.backing_offered = False
        # Song mode: pitch correction for live monitoring and for the saved take.
        self.autotune_ready = mode is SONG and tune.available()
        self.autotune_version = tune.VER1  # the one version shown ON/MAX (or last chosen)
        self.autotune_level = tune.OFF
        self.tune_take = tune.OFF
        self.tune_version_take = tune.VER1
        self.autotune_key = None  # (tonic, minor) chosen to match the beat; None = automatic
        self.take_key = None
        self.out_of_key = False  # "키 밖 음 허용": only acts with a chosen key (loose())
        self.take_out_of_key = False
        # 믹스: VER3's mixing and reverb on VER1/VER2/SELF, heard and on the take; saved.
        self.mix = mode is SONG and load_mix(self.config)
        self.take_mix = False
        self.tune_events = queue.Queue()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        actions = {
            "refresh_devices": self.refresh_devices,
            "start": self.start,
            "stop": self.stop,
            "play": self.play,
            "open_folder": self.open_folder,
            "change_folder": self.change_folder,
            "show_shortcuts": self.show_shortcuts,
        }
        if self.monitor is not None:
            actions.update(
                toggle_listen=self.toggle_listen,
                monitor_output_changed=self.output_changed,
                both_outputs=self.both_outputs,
                monitor_volume=self.set_monitor_volume,
                key_changed=self.key_changed,
                out_of_key_changed=self.out_of_key_changed,
                mix_changed=self.mix_changed,
            )
        self.view = view(root, self.folder, mode, actions)
        self.view.mic.bind("<<ComboboxSelected>>", lambda event: self.mic_changed())
        self.view.library.on_deleted = self.on_recording_deleted
        if mode is SONG:
            self.view.library.audio = audio  # the mixer plays through it
            self.view.mix.set(self.mix)
        self.view.library.load(self.folder)
        # A view may omit a control; its shortcut then does nothing.
        self.shortcut_buttons = {
            key: button
            for key, button in {
                "r": self.view.start_button,
                "s": self.view.stop_button,
                "p": self.view.play_button,
                "o": self.view.open_folder_button,
                "F5": self.view.refresh_button,
            }.items()
            if button is not None
        }
        # 한글 IME에서도 Ctrl 단축키가 동작하도록 Windows 가상 키를 사용한다.
        root.bind("<Control-KeyPress>", self.on_control_shortcut)
        for key in ("F5", "F1", "Escape"):
            root.bind(f"<{key}>", lambda event, action=key: self.run_shortcut(action))
        if open_console:
            from ..qtui.console import Console

            self.console = Console(self)
        self.refresh_devices()
        self.poll_id = root.after(50, self.poll)
        if warning:
            root.after(100, lambda: self.show_warning("설정 안내", warning))

    def on_control_shortcut(self, event):
        # Windows Tk에서 0x8은 NumLock이다. Alt 비트만 검사한다.
        if event.state & 0x20000:  # AltGr 및 Ctrl+Alt 조합은 가로채지 않는다.
            return None
        key = {82: "r", 83: "s", 80: "p", 79: "o", 84: "t", 89: "y", 85: "u", 73: "i"}.get(
            event.keycode, event.keysym.lower()
        )
        return self.run_shortcut(key)

    def run_shortcut(self, action):
        # 모달 창이 열린 동안에는 뒤쪽 녹음 버튼을 단축키로 실행하지 않는다.
        if self.root.grab_current() is not None:
            return None
        if action in self.shortcut_buttons:
            button = self.shortcut_buttons[action]
            if str(button.cget("state")) != "disabled":
                button.invoke()
        elif action in VERSION_SHORTCUTS and self.monitor is not None:
            version = VERSION_SHORTCUTS[action]
            if str(self.view.listen_buttons[version].cget("state")) != "disabled":
                self.toggle_listen(version)
        elif action == "F1":
            self.show_shortcuts()
        elif action == "Escape":
            self.stop_playback()
        else:
            return None
        return "break"

    def show_shortcuts(self):
        from .dialogs import messagebox

        messagebox.showinfo(
            "단축키 안내",
            "Ctrl+Shift+X  마이크 출력과 Chrome 공유 중지\n"
            "Ctrl+R  녹음 시작\n"
            "Ctrl+S  녹음 종료 및 저장\n"
            "Ctrl+P  최근 파일 재생\n"
            "Esc  재생 중지 (녹음은 계속)\n"
            "Ctrl+O  저장 폴더 열기\n"
            + ("Ctrl+T/Y/U  튠 VER1/VER2/VER3 OFF → ON → MAX\n"
               "    VER3 = mode3 믹싱 체인: 잡음 정리 → 튠 → 컴프·EQ → 리버브\n"
               "    (MAX는 하드튠 + 딜레이), 저장 파일엔 잔향 꼬리 최대 2초\n"
               "Ctrl+I  SELF (튠 없이 내 목소리 듣기)\n"
               if self.monitor is not None else "")
            + "F5  마이크 새로 고침\n"
            "F1  단축키 안내\n\n"
            "Tab / Shift+Tab  다음 / 이전 항목\n"
            "Space  선택한 버튼 실행\n\n"
            "앱 창이 활성화되어 있을 때 사용할 수 있습니다.\n"
            "사용할 수 없는 버튼의 단축키는 동작하지 않습니다.",
            parent=self.root,
        )

    def show_warning(self, title, message):
        from .dialogs import messagebox

        messagebox.showwarning(title, message, parent=self.root)

    def refresh_devices(self):
        if self.state != "idle":
            return
        self.state = "loading"
        self.update_buttons()
        self.view.status.set("마이크 확인 중…")

        audio, results = self.audio, self.device_events

        def scan():
            try:
                devices, default = microphone_choices(audio)
                results.put((devices, default, None))
            except Exception as exc:
                results.put(([], -1, str(exc)))

        threading.Thread(target=scan, name="Microphone list", daemon=True).start()

    def update_buttons(self):
        idle = self.state == "idle"
        self.view.library.set_idle(idle)
        self.view.start_button.configure(state="normal" if idle and self.devices else "disabled")
        self.view.stop_button.configure(state="normal" if self.state == "recording" else "disabled")
        self.view.mic.configure(state="readonly" if idle else "disabled")
        for button, enabled in (
            (self.view.refresh_button, idle),
            (self.view.folder_button, idle),
            (self.view.play_button, idle and self.playable),
        ):
            if button is not None:
                button.configure(state="normal" if enabled else "disabled")
        if self.console and self.console.stereo.active:
            self.view.start_button.configure(state="disabled")
        if self.monitor is not None:
            ready = self.state != "loading" and bool(self.outputs)
            self.view.set_listen(self.autotune_version, self.autotune_level, self.monitor_on,
                                 ready)
            # Switching output restarts the engine, which would cut a take fed by it.
            self.view.monitor_output.configure(state="readonly" if ready and idle else "disabled")
            self.update_route(ready and idle)
            self.view.set_key(self.autotune_key, self.autotune_ready and self.state != "tuning")
            self.view.mix_box.configure(
                state="normal" if self.autotune_ready and self.state != "tuning" else "disabled")

    is_cable = staticmethod(is_cable)

    def update_route(self, enabled):
        names = [name for _, name in self.outputs]
        current = self.view.monitor_output.current()
        virtual = 0 <= current < len(names) and self.is_cable(names[current])
        if 0 <= current < len(names) and not virtual:
            self.local_output = names[current]
        local = next((i for i, name in enumerate(names) if name == self.local_output), None)
        cable = next((i for i, name in enumerate(names)
                      if name.casefold().startswith("cable input")), None)
        if local is None or cable is None or virtual:
            self.dual = False
        self.view.set_route(local, cable, enabled, self.monitor_on, virtual, self.dual)

    def both_outputs(self):
        v = self.view
        if self.state != "idle" or v.local_index is None or v.cable_index is None:
            return
        v.monitor_output.current(v.local_index)
        self.dual = True
        self.restart_monitor()
        self.update_buttons()

    def toggle_destination(self, cable):
        v = self.view
        if self.state != "idle":
            return
        current_cable = self.is_cable(v.monitor_output.get())
        if self.dual:
            index = v.local_index if cable else v.cable_index
        elif current_cable == cable:
            if self.monitor_on:
                self.toggle_monitor()
                self.reset_tune_level()
                self.update_buttons()
            return
        else:
            self.both_outputs()
            return
        if index is not None:
            v.monitor_output.current(index)
            self.output_changed()

    def output_changed(self):
        self.dual = False
        self.restart_monitor()
        self.update_buttons()

    def choose_local(self, name):
        """Pick the earphones for my voice without touching the virtual mic: with both outputs
        the engine moves to them; with the virtual mic alone they are only remembered for
        오인페 → 이어폰."""
        names = [n for _, n in self.outputs]
        if self.state != "idle" or name not in names or self.is_cable(name):
            return
        self.local_output = name
        current = self.view.monitor_output.current()
        if 0 <= current < len(names) and self.is_cable(names[current]) and not self.dual:
            self.update_buttons()
            return
        self.view.monitor_output.current(names.index(name))
        self.restart_monitor()  # keeps self.dual
        self.update_buttons()

    def mic_changed(self):
        if self.monitor is None:
            return
        self.refresh_outputs()
        self.restart_monitor()

    def refresh_outputs(self):
        if self.monitor is None:
            return
        index = self.view.mic.current()
        try:
            outputs, preferred = (
                output_choices(self.audio, self.devices[index][0]) if index >= 0 else ([], -1)
            )
        except Exception:
            outputs, preferred = [], -1
        previous = self.view.monitor_output.current()
        previous = self.outputs[previous][0] if 0 <= previous < len(self.outputs) else None
        self.outputs = outputs
        self.view.monitor_output["values"] = [name for _, name in outputs]
        indices = [i for i, _ in outputs]
        if outputs:
            local = [name for _, name in outputs if not self.is_cable(name)]
            if self.local_output not in local:
                self.local_output = next((name for i, name in outputs
                                          if i == preferred and name in local),
                                         local[0] if local else None)
            keep = previous if previous in indices else preferred
            self.view.monitor_output.current(indices.index(keep) if keep in indices else 0)
        else:
            self.view.monitor_output.set("")
            if self.monitor_on:
                self.toggle_monitor()
            self.reset_tune_level()
        self.update_buttons()

    def toggle_monitor(self):
        from .dialogs import messagebox

        if self.monitor is None:
            return
        if self.monitor_on:
            self.monitor_on = False
            if self.recording_via_monitor and self.state != "idle":
                self.monitor.gain = 0.0  # keep capturing for the take; just go silent
            else:
                self.monitor.stop()
            self.view.monitor_status.set(LISTEN_OFF)
        else:
            mic, out = self.view.mic.current(), self.view.monitor_output.current()
            if mic < 0 or out < 0:
                return
            if self.recording_via_monitor and self.state != "idle" and self.monitor.active:
                self.monitor.gain = self.view.monitor_volume.get() / 100  # un-mute the same engine
                self.monitor_on = True
                self.show_monitor_status()
                self.update_buttons()
                return
            try:
                if (self.devices[mic][1].casefold().startswith("cable output")
                        and (self.dual or self.is_cable(self.outputs[out][1]))):
                    raise ValueError("소리가 반복됩니다. 입력을 실제 마이크로 바꾸세요.")
                if self.dual:
                    self.monitor.start(self.devices[mic][0], self.outputs[out][0],
                                       self.outputs[self.view.cable_index][0])
                else:
                    self.monitor.start(self.devices[mic][0], self.outputs[out][0])
            except Exception as exc:
                self.view.monitor_status.set("모니터링을 시작하지 못했어요")
                messagebox.showerror("모니터링 시작 실패", str(exc), parent=self.root)
                self.update_buttons()
                return
            self.monitor_on = True
            self.show_monitor_status()
        self.update_buttons()

    def show_monitor_status(self):
        latency = self.monitor.latency_ms
        path = "저지연 엔진" if self.monitor.using_native else f"{self.monitor.rate:,} Hz"
        virtual = self.is_cable(self.view.monitor_output.get())
        voice = TUNE_NAMES[self.autotune_version] if self.autotune_level else "내 목소리"
        self.view.monitor_status.set(
            voice + (" 듣기 + 송출 중" if self.dual else " 송출 중" if virtual else " 듣는 중")
            + (" + 믹스" if self.mixed(self.autotune_version, self.autotune_level, True) else "")
            + f" · {path}"
            + (f" · 지연 {'최소' if self.monitor.latency_is_minimum else '약'} {latency} ms (추정)"
               if latency else "")
        )

    def restart_monitor(self):
        if self.monitor_on:
            self.toggle_monitor()
            self.toggle_monitor()
            if not self.monitor_on:
                self.reset_tune_level()
                self.update_buttons()

    def toggle_listen(self, version: int = tune.VER1):
        """Listen button of one tune version (VER1 hard tune; VER2 Classic preset; VER3 mode3 pro vocal chain).
        Pressing another version (or any while all are OFF) switches to it at ON; pressing the
        version that is on steps ON -> MAX -> OFF. ON/MAX play the tuned voice; OFF bypasses
        the tuner and keeps the mic going dry, as SELF. These buttons never switch the mic off:
        only toggle_monitor (송출·듣기 중지) does. Without the tuner DLL it only switches plain
        listening on and off."""
        from .dialogs import messagebox

        if self.monitor is None:
            return
        same = version == self.autotune_version
        if (version != SELF and self.autotune_ready and same and self.monitor_on
                and self.autotune_level == tune.MAX):
            version, same = SELF, False  # MAX -> OFF: around the tuner, mic still on
        if version == SELF:
            # The dry voice through the app: tuning off (mode3 at level 0).
            if self.autotune_ready:
                try:
                    self.monitor.set_autotune(tune.OFF, self.autotune_key, tune.VER3,
                                              self.loose(self.autotune_key), self.mix)
                except OSError as exc:
                    messagebox.showerror("SELF 시작 실패", str(exc), parent=self.root)
                    return
            level, listen = tune.OFF, True  # SELF never switches the mic off
        elif self.autotune_ready:
            level = (self.autotune_level + 1) % 3 if same and self.autotune_level else tune.ON
            try:
                self.monitor.set_autotune(level, self.autotune_key, version,
                                          self.loose(self.autotune_key), self.mix)
            except OSError as exc:
                messagebox.showerror(f"{TUNE_NAMES[version]} 시작 실패", str(exc),
                                     parent=self.root)
                return
            listen = level != tune.OFF
        else:
            level, listen = tune.OFF, not (self.monitor_on and same)
        self.autotune_version = version
        self.autotune_level = level
        if listen != self.monitor_on:
            self.toggle_monitor()
        if listen and not self.monitor_on:  # could not start: nothing is heard
            self.reset_tune_level()
        elif self.monitor_on:
            self.show_monitor_status()  # the tuner's delay changes the total
        self.update_buttons()

    def reset_tune_level(self):
        """Listening stopped on its own: show OFF, as nothing tuned is heard any more.
        The version stays chosen. A take already recording keeps the version and level it
        started with (tune_version_take, tune_take)."""
        if self.autotune_level == tune.OFF:
            return
        self.autotune_level = tune.OFF
        try:
            self.monitor.set_autotune(tune.OFF, self.autotune_key, self.autotune_version,
                                      self.loose(self.autotune_key), self.mix)
        except OSError:
            pass

    def key_changed(self, key):
        from .dialogs import messagebox

        # SELF listens on mode3 at level 0 (dry); it is not an engine of its own.
        version = tune.VER3 if self.autotune_version == SELF else self.autotune_version
        try:
            self.monitor.set_autotune(self.autotune_level, key, version, self.loose(key), self.mix)
        except OSError as exc:
            messagebox.showerror("튠 키 변경 실패", str(exc), parent=self.root)
            return
        self.autotune_key = key
        self.update_buttons()

    def loose(self, key) -> bool:
        """Out-of-key notes pass only with a chosen key."""
        return self.out_of_key and key is not None

    def out_of_key_changed(self, on: bool):
        from .dialogs import messagebox

        version = tune.VER3 if self.autotune_version == SELF else self.autotune_version
        previous, self.out_of_key = self.out_of_key, on
        try:
            self.monitor.set_autotune(self.autotune_level, self.autotune_key, version,
                                      self.loose(self.autotune_key), self.mix)
        except OSError as exc:
            self.out_of_key = previous
            self.view.out_of_key.set(previous)
            messagebox.showerror("튠 모드 변경 실패", str(exc), parent=self.root)

    def mix_changed(self, on: bool):
        from .dialogs import messagebox

        version = tune.VER3 if self.autotune_version == SELF else self.autotune_version
        previous, self.mix = self.mix, on
        try:
            self.monitor.set_autotune(self.autotune_level, self.autotune_key, version,
                                      self.loose(self.autotune_key), self.mix)
        except OSError as exc:
            self.mix = previous
            self.view.mix.set(previous)
            messagebox.showerror("믹스 변경 실패", str(exc), parent=self.root)
            return
        try:
            save_mix(self.config, on)
        except OSError:
            pass  # still applies this session
        if self.monitor_on:
            self.show_monitor_status()

    def mixed(self, version, level, listening) -> bool:
        """The mix acts on what VER1/VER2 tune and on SELF; a tuning VER3 is mixed already."""
        if not self.mix:
            return False
        return bool(level) and version != tune.VER3 or version == SELF and listening

    def begin_tuning(self, path, level, key, version=tune.VER1, out_of_key=False, mix=False):
        self.state = "tuning"
        if version == SELF:  # the dry voice is VER3 at OFF
            self.tuning_name, version = "믹스", tune.VER3
        else:
            self.tuning_name = TUNE_NAMES[version] + (" + 믹스" if mix else "")
        self.view.status.set(f"{self.tuning_name} 적용 중…")
        self.update_buttons()
        events = self.tune_events

        def work():
            try:
                tune.apply_to_take(path, level=level, key=key, version=version,
                                   out_of_key=out_of_key, mix=mix)
                events.put((path, None))
            except Exception as exc:
                events.put((path, str(exc)))

        threading.Thread(target=work, name="Tune take", daemon=False).start()

    def set_monitor_volume(self, value):
        percent = int(float(value))
        if self.monitor_on or not self.recording_via_monitor:
            self.monitor.gain = percent / 100  # stays muted if switched off mid-take
        self.view.monitor_volume_text.configure(text=f"{percent}%")

    def stop_playback(self):
        self.view.library.stop()

    def start(self):
        from .dialogs import messagebox

        if self.state != "idle" or self.view.mic.current() < 0:
            return
        if self.console and self.console.stereo.active:
            self.show_warning("스믹 켜짐", "녹음하려면 먼저 Chrome 공유를 꺼 주세요.")
            return
        issue = microphone_access_issue()
        if issue:
            messagebox.showerror("Windows 마이크 접근 차단", issue, parent=self.root)
            return
        try:
            self.stop_playback()
            # A monitor holding the mic exclusively feeds the recorder the same samples.
            tap = self.monitor.capture_audio(self.audio) if self.monitor and self.monitor_on else None
            self.recorder.audio = tap or self.audio
            self.recording_via_monitor = tap is not None
            # Song takes also record the MR that other apps (a browser) play meanwhile.
            backing = None
            if self.native_audio and self.loopback_ok:
                backing = tune.LoopbackCapture()
            self.backing_offered = backing is not None
            self.recorder.start(self.folder, self.devices[self.view.mic.current()][0], backing)
        except Exception as exc:
            messagebox.showerror("녹음 시작 실패", str(exc), parent=self.root)
            return
        self.state = "starting"
        self.started = None
        self.tune_take = self.autotune_level
        self.tune_version_take = self.autotune_version
        self.take_key = self.autotune_key
        self.take_out_of_key = self.loose(self.autotune_key)
        self.take_mix = self.mixed(self.autotune_version, self.autotune_level, self.monitor_on)
        self.view.timer.set("00:00")
        self.view.status.set("마이크 여는 중…")
        self.update_buttons()

    def stop(self):
        if self.state not in ("starting", "recording"):
            return
        self.recorder.stop()
        self.state = "saving"
        self.view.status.set("녹음 종료 및 저장 중…")
        self.view.rec_text.set("")
        self.update_buttons()

    def check_clipping(self, listen_peak: float):
        """Show the input-clipping warning for CLIP_HOLD seconds after a peak at or above
        -1 dBFS (the louder of the take's and the listening engine's peak). The recorder's
        peak is read here only, because reading resets it. When the warning ends, the status
        it covered comes back - unless something newer replaced the warning meanwhile."""
        peak = self.recorder.take_peak() if self.state == "recording" else 0.0
        now = time.monotonic()
        if max(peak, listen_peak) >= CLIP_THRESHOLD:
            self.clip_until = now + CLIP_HOLD
            if self.view.status.get() != CLIP_WARNING:
                self.clip_restore = self.view.status.get()
                self.view.status.set(CLIP_WARNING)
        elif self.clip_until and now >= self.clip_until:
            self.clip_until = 0.0
            if self.view.status.get() == CLIP_WARNING:
                self.view.status.set(self.clip_restore)

    def poll(self):
        self.view.library.poll()
        from .dialogs import messagebox

        try:
            devices, default, error = self.device_events.get_nowait()
            previous = self.view.mic.get()
            self.devices = devices
            self.view.mic["values"] = [name for _, name in devices]
            if devices:
                selected = next(
                    (i for i, (_, name) in enumerate(devices) if name == previous), None
                )
                if selected is None:
                    selected = next(
                        (i for i, (index, _) in enumerate(devices) if index == default), 0
                    )
                if self.console and not previous and devices[selected][1].lower().startswith("cable output"):
                    selected = next((i for i, (_, name) in enumerate(devices)
                                     if not name.lower().startswith("cable output")), selected)
                self.view.mic.current(selected)
                self.view.status.set("대기")
                self.refresh_outputs()
            else:
                self.view.mic.set("")
                self.view.status.set("마이크 없음")
                if self.console:
                    self.refresh_outputs()
                else:
                    messagebox.showerror(
                        "마이크 확인",
                        "사용 가능한 마이크가 없습니다.\n마이크 연결과 Windows 설정 → "
                        "개인 정보(및 보안) → 마이크 권한을 확인하세요.\n"
                        "새 장치가 보이지 않으면 앱을 다시 실행하세요.\n" + (error or ""),
                        parent=self.root,
                    )
            self.state = "idle"
            self.update_buttons()
        except queue.Empty:
            pass
        while True:
            try:
                kind, data = self.recorder.events.get_nowait()
            except queue.Empty:
                break
            if kind == "started":
                self.started = data["started"]
                rate = data["rate"]
                suffix = " · 호환 레이트 사용" if rate != 48000 else ""
                if data.get("backing"):
                    suffix += " · MR 함께 녹음"
                elif self.backing_offered:
                    self.loopback_ok = False  # unsupported here: don't retry (and wait) every take
                self.view.format_text.set(f"WAV · PCM 16-bit · Mono · {rate:,} Hz{suffix}")
                if self.state == "starting":
                    self.state = "recording"
                    self.view.status.set("녹음 중")
                    self.view.rec_text.set("● REC")
                    self.update_buttons()
            elif kind == "finished":
                # 완료 이벤트 뒤 작업 스레드가 반환할 때까지 Tk를 막지 않고 기다린다.
                self.root.after(10, lambda result=data: self.finish(result))
        try:
            path, error = self.tune_events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.state = "idle"
            name = self.tuning_name  # no new take starts while tuning
            if error:
                self.view.status.set(f"{name} 실패 · 원본 그대로 저장됨")
                self.show_warning(f"{name} 적용 실패", f"원본 녹음은 그대로 남아 있습니다.\n{path}\n{error}")
            else:
                self.view.status.set(f"{name} 적용 완료")
            self.update_buttons()
            self.view.library.refresh()
        if self.monitor is not None:
            if self.monitor_on and not self.monitor.active:
                self.monitor.stop()
                self.monitor_on = False
                self.reset_tune_level()
                self.view.monitor_status.set("모니터링이 중단됐어요 · 장치 연결을 확인하세요")
                self.update_buttons()
            level = self.monitor.take_peak() if self.monitor_on else 0.0
            self.view.show_level(level)
            self.check_clipping(level)
            self.view.show_notes_in_use(self.monitor.notes_in_use() if self.monitor_on else None)
            # Pitch only while the button is ON/MAX, even if a muted engine still feeds a take.
            self.view.show_pitch(self.monitor.pitch() if self.monitor_on else None)
        if self.monitor is None:
            self.check_clipping(0.0)
        if self.state == "recording" and self.started is not None:
            seconds = int(time.monotonic() - self.started)
            self.view.timer.set(f"{seconds // 60:02d}:{seconds % 60:02d}")
        self.poll_id = self.root.after(50, self.poll)

    def finish(self, result: RecordingResult):
        from .dialogs import messagebox

        if self.recorder.thread.is_alive():
            self.root.after(10, lambda: self.finish(result))
            return
        if self.recording_via_monitor:
            self.recording_via_monitor = False
            self.recorder.audio = self.audio
            if not self.monitor_on:
                self.monitor.stop()
        self.state = "idle"
        self.view.rec_text.set("")
        seconds = result.frames // result.rate
        self.view.timer.set(f"{seconds // 60:02d}:{seconds % 60:02d}")
        discard = self.close_mode == "discard" and not result.error
        if discard and result.path is not None:
            try:
                for extra in companions(result.path):  # the MR and its record
                    extra.unlink()
                result.path.unlink()
            except OSError as exc:
                self.close_mode = None
                self.show_warning("녹음 삭제 실패", f"파일을 보존했습니다.\n{result.path}\n{exc}")
        if result.path is not None and not discard:
            self.last_file = result.path
            self.playable = result.playable
            self.view.file_text.set(f"최근 파일: {result.path.name}")
            self.view.path_text.set(str(result.path))
        saved = "저장 완료"
        if result.backing is not None:
            saved += " · MR 포함"
        elif result.backing_error:
            saved += " · MR 없음"
        self.view.status.set(
            "오류 · 보존 파일 확인"
            if result.error
            else (saved if result.path else "대기 · 녹음 데이터 없음")
        )
        if result.backing_error and result.path is not None and not discard \
                and not result.error and not self.close_mode:
            self.show_warning("MR 녹음", f"목소리는 그대로 저장됐어요.\n{result.backing_error}")
        self.update_buttons()
        if (self.tune_take or self.take_mix) and result.path is not None and not discard \
                and not result.error and not self.close_mode:
            self.begin_tuning(result.path, self.tune_take, self.take_key, self.tune_version_take,
                              self.take_out_of_key, self.take_mix)
            return
        if result.error:
            self.close_mode = None
            messagebox.showerror(
                "녹음 / 저장 오류",
                result.error
                + "\n\n"
                + (
                    f"보존된 파일: {result.path}\n음성을 확인한 뒤 다시 녹음하세요."
                    if result.path
                    else "저장된 음성 파일이 없습니다."
                )
                + "\n마이크 권한, 연결 및 저장 공간을 확인하세요.",
                parent=self.root,
            )
        elif self.close_mode:
            self.shutdown()
        if not self.close_mode:
            self.view.library.refresh()

    def shutdown(self):
        self.root.after_cancel(self.poll_id)
        if self.console and self.console.host:
            self.console.host.request_stop()
        if getattr(self.view.library, "mixer", None) is not None:
            self.view.library.close_mixer()
        if self.monitor is not None:
            self.monitor.stop()
        self.stop_playback()
        if self.console:
            self.console.close()
        self.root.destroy()

    def on_recording_deleted(self, path):
        if self.last_file == path:
            self.last_file = None
            self.playable = False
            self.view.file_text.set("최근 녹음 삭제됨")
            self.view.path_text.set(f"저장 위치: {self.folder}")
            self.update_buttons()

    def open_folder(self):
        from .dialogs import messagebox

        try:
            folder = (
                self.last_file.parent
                if self.last_file and self.last_file.parent.exists()
                else self.folder
            )
            open_folder(folder)
        except OSError as exc:
            messagebox.showerror("폴더 열기 실패", str(exc), parent=self.root)

    def change_folder(self):
        from .dialogs import filedialog, messagebox

        selected = filedialog.askdirectory(
            title="녹음 저장 위치 선택", initialdir=str(self.folder), parent=self.root
        )
        if not selected:
            return
        try:
            folder = Path(selected)
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=folder):
                pass
            save_settings(self.config, folder)
        except OSError as exc:
            messagebox.showerror("저장 위치 변경 실패", str(exc), parent=self.root)
            return
        self.folder = folder
        self.view.library.load(folder)
        self.last_file = None
        self.playable = False
        self.view.file_text.set("최근 저장 파일 없음")
        self.view.path_text.set(f"저장 위치: {folder}")
        self.update_buttons()

    def play(self):
        from .dialogs import messagebox

        if self.state != "idle" or self.last_file is None:
            return
        try:
            play_file(self.last_file)
        except (OSError, RuntimeError) as exc:
            messagebox.showerror("재생 실패", str(exc), parent=self.root)

    def on_close(self):
        from .dialogs import messagebox

        if self.state in ("starting", "recording"):
            answer = messagebox.askyesnocancel(
                "녹음 중 종료",
                "현재 녹음을 저장하고 종료할까요?\n\n"
                "예: 저장 후 종료\n아니요: 현재 녹음 삭제 후 종료\n"
                "취소: 계속 녹음",
                parent=self.root,
            )
            # 모달 창이 열린 동안에도 녹음 오류로 완료 이벤트가 도착할 수 있다.
            if answer is None:
                return
            if self.state not in ("starting", "recording"):
                return
            self.close_mode = "save" if answer else "discard"
            self.stop()
        elif self.state in ("saving", "tuning"):
            self.show_warning("저장 중", "녹음 버퍼를 저장하고 있습니다. 잠시 기다려 주세요.")
        else:
            self.shutdown()
