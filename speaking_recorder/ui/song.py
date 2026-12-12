"""Song mode: a dark stage with one record disc, live monitoring and the pitch display.

Only what singing needs is on screen. The controller is shared with English mode,
so this view exposes the same attribute names; controls it leaves out are None.
"""

from __future__ import annotations

import collections
import math

from ..config import APP_NAME, Mode
from ..tune import NOTE_NAMES, SOLFEGE, describe_pitch, note_label, notes_name, scale_notes
from .song_takes import SongTakes
from .theme import (
    FAINT,
    GOLD,
    INK,
    IVORY,
    MUTED,
    PANEL,
    RAISED,
    RED,
    center_window,
    flat_button,
    hex_mix,
    set_app_icon,
)

SECONDARY = "#bbb7b0"
VIOLET = "#8f6bd8"  # Tune ON: the one "electronic" accent on the stage
HOT = "#e0457b"     # Tune MAX
FRAME_MS = 30
PITCH_POINTS = 80  # 4 s of history at the controller's 50 ms poll
ROW_MIN = 20       # px per semitone row (before DPI scale); sets how many rows fit
LISTEN_OFF = "출력 꺼짐  ·  VER1~3을 눌러 시작하세요"
# Tune versions (tune.VER1..VER3): the label beside each button and the stage title.
# SELF (0): the dry voice through the app (no tune), after the versions.
SELF = 0
VERSION_LABELS = {1: "튠 VER1", 2: "VER2", 3: "VER3", SELF: "SELF"}
STAGE_TITLES = {1: "H A R D   T U N E", 2: "V E R 2", 3: "V E R 3"}
PITCH_TARGETS = {1: "하드튠", 2: "VER2", 3: "VER3"}


class _Action:
    """A keyboard-invokable action with Tk-button-like state, drawn by the disc."""

    def __init__(self, command, state="normal"):
        self.command = command
        self.state = state

    def configure(self, state=None, **_options):
        if state is not None:
            self.state = state

    def cget(self, _option):
        return self.state

    def invoke(self):
        if self.state != "disabled":
            self.command()


class SongView:
    def __init__(self, root, folder, mode: Mode, actions):
        import tkinter as tk
        from tkinter import font, ttk

        self.root = root
        root.title(f"{APP_NAME} · {mode.label}")
        set_app_icon(root)
        root.configure(background=INK)
        families = set(font.families(root))
        serif = next((f for f in ("Georgia", "Cambria", "Times New Roman") if f in families),
                     "Times")
        light = next((f for f in ("Segoe UI Light", "Segoe UI") if f in families), "Helvetica")
        self.fonts = {
            "kicker": ("Segoe UI", 9),
            "title": (serif, 26, "italic"),
            "timer": (light, 46),
            "small": ("맑은 고딕", 9),
            "body": ("맑은 고딕", 10),
            "take": (serif, 18, "italic"),
            "note": ("맑은 고딕", 22, "bold"),
        }
        self.scale = root.winfo_fpixels("1i") / 96
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Song.TCombobox", fieldbackground=RAISED, background=RAISED,
                        foreground=IVORY, arrowcolor=GOLD, bordercolor=RAISED,
                        lightcolor=RAISED, darkcolor=RAISED, padding=5)
        style.map("Song.TCombobox", fieldbackground=[("readonly", RAISED), ("disabled", PANEL)],
                  foreground=[("readonly", IVORY), ("disabled", FAINT)],
                  selectbackground=[("readonly", RAISED)], selectforeground=[("readonly", IVORY)])
        root.option_add("*TCombobox*Listbox.background", RAISED)
        root.option_add("*TCombobox*Listbox.foreground", IVORY)
        root.option_add("*TCombobox*Listbox.selectBackground", GOLD)
        root.option_add("*TCombobox*Listbox.selectForeground", INK)

        self.body = body = tk.Frame(root, bg=INK)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3, minsize=round(476 * self.scale))
        body.columnconfigure(1, weight=2, minsize=round(340 * self.scale))  # pitch
        body.columnconfigure(2, weight=2, minsize=round(320 * self.scale))  # takes
        body.rowconfigure(0, weight=1)
        stage = tk.Frame(body, bg=INK)
        stage.grid(row=0, column=0, sticky="nsew")

        top = tk.Frame(stage, bg=INK, padx=24, pady=14)
        top.pack(fill="x")
        top.columnconfigure(1, weight=1)
        tk.Label(top, text="마이크", bg=INK, fg=IVORY, font=self.fonts["small"]).grid(
            row=0, column=0, sticky="w", padx=(0, 12))
        self.mic = ttk.Combobox(top, state="readonly", width=16, style="Song.TCombobox")
        self.mic.grid(row=0, column=1, sticky="ew")
        self.refresh_button = flat_button(top, "새로고침", actions["refresh_devices"])
        self.refresh_button.grid(row=0, column=2, padx=(8, 0))

        routes = tk.Frame(top, bg=INK)
        routes.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(12, 6))
        self.local_button = flat_button(routes, "내 이어폰", lambda: self._switch_output(False))
        self.cable_button = flat_button(routes, "가상 마이크", lambda: self._switch_output(True))
        self.both_button = flat_button(routes, "동시", actions["both_outputs"])
        for button in (self.local_button, self.cable_button, self.both_button):
            button.configure(font=("맑은 고딕", 10, "bold"), width=5 if button is self.both_button else 9, pady=5)
            button.pack(side="left", padx=(0, 4))
        self.route_status = tk.StringVar()
        self.route_label = tk.Label(routes, textvariable=self.route_status, bg=INK,
                                    font=("맑은 고딕", 10, "bold"))
        self.route_label.pack(side="right")
        tk.Label(top, text="출력", bg=INK, fg=IVORY, font=self.fonts["small"]).grid(
            row=2, column=0, sticky="w")
        self.monitor_output = ttk.Combobox(top, state="readonly", width=16,
                                           style="Song.TCombobox")
        self.monitor_output.grid(row=2, column=1, columnspan=2, sticky="ew")
        self.monitor_output.bind("<<ComboboxSelected>>",
                                 lambda event: actions["monitor_output_changed"]())
        self.route_hint = tk.StringVar()
        tk.Label(top, textvariable=self.route_hint, bg=INK, fg=SECONDARY, width=1,
                 anchor="w", font=self.fonts["small"]).grid(
            row=3, column=0, columnspan=3, sticky="ew", pady=(6, 0))

        # Bottom: hear yourself, auto-tuned. The dry voice comes from the interface's
        # Direct Monitor, so each version's button both picks the tune level and turns
        # listening on. Only one version is on at a time.
        bar = tk.Frame(stage, bg=PANEL, padx=20, pady=14)
        bar.pack(side="bottom", fill="x", padx=24, pady=(0, 24))
        line = tk.Frame(bar, bg=PANEL)
        line.pack(fill="x")
        self.listen_buttons = {}
        for i, (version, label) in enumerate(VERSION_LABELS.items()):
            line.columnconfigure(2 * i + 1, weight=1, uniform="level")
            tk.Label(line, text=label, bg=PANEL, fg=IVORY, font=("맑은 고딕", 10, "bold")).grid(
                row=0, column=2 * i, padx=(0 if i == 0 else 8, 4))
            button = tk.Button(
                line, command=lambda v=version: actions["toggle_listen"](v), relief="flat",
                bd=0, width=3, padx=2, pady=3, cursor="hand2", font=("Segoe UI", 9, "bold"),
                disabledforeground=FAINT,
            )
            button.grid(row=0, column=2 * i + 1, sticky="ew")
            self.listen_buttons[version] = button
        self.local_index = self.cable_index = None
        self.autotune_version = 1
        self.autotune_level = 0
        # 믹스: VER3's mixing and reverb on VER1, VER2 and SELF too (VER3 has it built in).
        self.mix = tk.BooleanVar(value=True)
        self.mix_box = tk.Checkbutton(
            bar, text="믹스  ·  VER1 · VER2 · SELF에 컴프 · EQ · 리버브 적용", variable=self.mix,
            bg=PANEL, fg=SECONDARY, activebackground=PANEL, activeforeground=IVORY, selectcolor=RAISED,
            disabledforeground=FAINT, font=self.fonts["small"], bd=0, highlightthickness=0,
            cursor="hand2", anchor="w", command=lambda: actions["mix_changed"](self.mix.get()),
        )
        self.mix_box.pack(fill="x", pady=(8, 0))
        # Beat key for the tuner: automatic, or the key/scale of the beat.
        keys = tk.Frame(bar, bg=PANEL)
        keys.pack(fill="x", pady=(10, 0))
        tk.Label(keys, text="비트 키", bg=PANEL, fg=SECONDARY, font=self.fonts["small"]).pack(side="left")
        self.key_box = ttk.Combobox(keys, state="readonly", width=6, style="Song.TCombobox",
                                    values=["자동", *NOTE_NAMES])
        self.key_box.current(0)
        self.key_box.pack(side="left", padx=(10, 6))
        self.scale_box = ttk.Combobox(keys, state="readonly", width=7, style="Song.TCombobox",
                                      values=["Minor", "Major"])
        self.scale_box.current(0)
        self.scale_box.pack(side="left")
        # With a key: a note outside it, sung on pitch and held, stays (not pulled into the key).
        self.out_of_key = tk.BooleanVar(value=False)
        self.out_of_key_box = tk.Checkbutton(
            keys, text="키 밖 음 허용", variable=self.out_of_key, bg=PANEL, fg=MUTED,
            activebackground=PANEL, activeforeground=IVORY, selectcolor=RAISED,
            disabledforeground=FAINT, font=self.fonts["small"], bd=0, highlightthickness=0,
            cursor="hand2", command=lambda: actions["out_of_key_changed"](self.out_of_key.get()),
        )
        self.out_of_key_box.pack(side="left", padx=(10, 0))
        self.key_hint = tk.StringVar(value="")  # own line: the key row is full
        tk.Label(bar, textvariable=self.key_hint, bg=PANEL, fg=MUTED, font=self.fonts["small"],
                 anchor="w").pack(fill="x", pady=(4, 0))
        self._key_action = actions["key_changed"]
        for box in (self.key_box, self.scale_box):
            box.bind("<<ComboboxSelected>>", lambda event: self._key_action(self.selected_key()))
        # A shared gain follows the active output.
        volume = tk.Frame(bar, bg=PANEL)
        volume.pack(fill="x", pady=(10, 0))
        self.volume_label = tk.Label(volume, text="출력 음량", bg=PANEL, fg=IVORY,
                                     font=self.fonts["small"])
        self.volume_label.pack(side="left")
        self.monitor_volume_text = tk.Label(volume, text="100%", width=5, anchor="e", bg=PANEL,
                                            fg=IVORY, font=("Segoe UI", 9))
        self.monitor_volume_text.pack(side="right")
        self.monitor_volume = tk.Scale(
            volume, from_=0, to=200, orient="horizontal", showvalue=False,
            command=actions["monitor_volume"], bg=GOLD, troughcolor="#46464e",
            activebackground=IVORY, highlightthickness=0, bd=0, sliderrelief="flat",
            sliderlength=13, width=9, cursor="hand2",
        )
        self.monitor_volume.set(100)
        self.monitor_volume.pack(side="left", fill="x", expand=True, padx=(10, 4))
        self.monitor_status = tk.StringVar(value=LISTEN_OFF)
        tk.Label(bar, textvariable=self.monitor_status, bg=PANEL, fg=SECONDARY, width=1,
                 font=self.fonts["small"], anchor="w").pack(fill="x", pady=(6, 0))
        self.set_listen(1, 0, False, False)

        # Pitch: the note being sung right now, and where the tuner puts it.
        # Its own column between the stage and the takes, full height: more notes fit.
        pitch_column = tk.Frame(body, bg=INK, pady=22)
        pitch_column.grid(row=0, column=1, sticky="nsew", padx=(0, 12))
        self.pitch_canvas = tk.Canvas(pitch_column, bg=PANEL, highlightthickness=0, bd=0)
        self.pitch_canvas.pack(fill="both", expand=True)
        self.pitch_history = collections.deque(maxlen=PITCH_POINTS)  # (sung midi, target midi)
        self.pitch_now = None      # describe_pitch() of the last voiced moment
        self.pitch_target = None
        self.pitch_quiet = 0       # polls since the voice was last pitched
        self.pitch_live = False
        self.pitch_center = 57.0   # graph centre (midi), follows the singer smoothly

        # Center: the disc is the record button.
        self.canvas = tk.Canvas(stage, bg=INK, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.start_button = _Action(actions["start"])
        self.stop_button = _Action(actions["stop"], "disabled")
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda event: self._set_hover(False))
        self.canvas.bind("<ButtonRelease-1>", self._click)
        self.hovered = False
        self.level = 0.0
        self.t = 0.0
        self.spin = 0.0

        # State the shared controller writes; this view shows only some of it.
        self.timer = tk.StringVar(value="00:00")
        self.status = tk.StringVar(value="대기")
        self.rec_text = tk.StringVar(value="")
        self.format_text = tk.StringVar()
        self.file_text = tk.StringVar()
        self.path_text = tk.StringVar(value=str(folder))
        self.play_button = None
        self.folder_button = None

        self.library = SongTakes(body, self.fonts, self.scale)
        self.library.grid(row=0, column=2, sticky="nsew")
        self.open_folder_button = self.library.folder_button
        self.open_folder_button.configure(command=actions["open_folder"])

        # Wide enough that the sound map leads; center_window clamps it to the screen.
        width, height = round(1840 * self.scale), round(940 * self.scale)
        root.update_idletasks()
        width = max(width, root.winfo_reqwidth())
        height = max(height, root.winfo_reqheight())
        center_window(root, width, height)
        root.minsize(min(root.winfo_screenwidth() - 16, round(1180 * self.scale)),
                     min(root.winfo_screenheight() - 80, round(620 * self.scale)))
        self.after_id = root.after(FRAME_MS, self._tick)
        self.canvas.bind("<Destroy>", lambda event: self._cancel_tick())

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
            button.configure(bg=GOLD if selected else RAISED, fg=INK if selected else IVORY,
                             disabledforeground=INK if selected else MUTED,
                             state="normal" if idle and index is not None else "disabled")
        self.both_button.configure(bg=GOLD if dual else RAISED, fg=INK if dual else IVORY,
                                   state="normal" if idle and local is not None and cable is not None else "disabled")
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
        self.route_label.configure(fg=GOLD if live else IVORY)
        self.route_hint.set(hint)
        self.volume_label.configure(text="공통 음량" if dual else "송출 음량" if virtual else "듣기 음량")

    def _cancel_tick(self):
        try:
            self.root.after_cancel(self.after_id)
        except Exception:
            pass

    # The listen buttons the controller drives.
    def set_listen(self, version: int, level: int, listening: bool, enabled: bool) -> None:
        """Version ``version`` at OFF / ON / MAX; the other versions show OFF. Level 0 while
        listening = plain listening (only when the tuner DLL is missing)."""
        self.autotune_version, self.autotune_level = version, level
        for number, button in self.listen_buttons.items():
            mine = number == version
            plain = mine and listening and not level
            shown = level if mine else 0
            color = GOLD if plain else {0: RAISED, 1: VIOLET, 2: HOT}[shown]
            button.configure(
                text="ON" if plain else {0: "OFF", 1: "ON", 2: "MAX"}[shown],
                bg=color,
                fg=INK if plain else IVORY,
                activebackground=hex_mix(color, IVORY, 0.25) if shown or plain else FAINT,
                state="normal" if enabled else "disabled",
            )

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
        manual = getattr(self, "manual_key", None)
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
        self.pitch_live = sample is not None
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
        self.pitch_history.append((info["exact"], self.pitch_target["midi"] if self.pitch_target else None))

    def show_level(self, peak: float) -> None:
        self.level = max(peak, self.level * 0.85)

    # The disc.
    def _geometry(self):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        radius = min(w * 0.30, h * 0.30)
        if h < 320 * self.scale:
            return w * 0.28, h / 2, min(w * 0.18, h * 0.34)
        return w / 2, h * 0.42, radius

    def _inside(self, x, y):
        cx, cy, r = self._geometry()
        return math.hypot(x - cx, y - cy) <= r

    def _set_hover(self, value):
        self.hovered = value
        self.canvas.configure(cursor="hand2" if value else "")

    def _hover(self, event):
        self._set_hover(self._inside(event.x, event.y))

    def _click(self, event):
        if not self._inside(event.x, event.y):
            return
        if self.stop_button.state != "disabled":
            self.stop_button.invoke()
        else:
            self.start_button.invoke()

    def _tick(self):
        try:
            self.t += FRAME_MS / 1000
            recording = self.stop_button.state != "disabled"
            self.spin += (FRAME_MS / 1000) * (1.6 if recording else 0.25)
            if self.body.winfo_manager():
                self._draw(recording)
                self._draw_pitch()
            self.after_id = self.root.after(FRAME_MS, self._tick)
        except Exception:
            pass  # The window is closing.

    def _draw_pitch(self):
        c = self.pitch_canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w < 2 or h < 2:
            return
        c.delete("all")
        s = self.scale
        c.create_rectangle(0, 0, w, h, fill=PANEL, outline="")
        x = 20 * s
        c.create_text(x, 30 * s, anchor="w", text="Pitch", fill=IVORY, font=self.fonts["title"])
        if not self.pitch_live:
            c.create_text(w / 2, h / 2, text="튠을 켜면\n지금 부르는 음이 여기 보여요",
                          fill=MUTED, font=self.fonts["body"], justify="center")
            return
        tuned = self.autotune_level != 0
        accent = HOT if self.autotune_level == 2 else VIOLET
        # Top: the note in words.
        now, fresh = self.pitch_now, self.pitch_quiet < 6  # hold ~0.3 s through breaths
        if now is not None:
            c.create_text(x, 76 * s, anchor="w", text=now["label"],
                          fill=IVORY if fresh else FAINT, font=self.fonts["note"])
            c.create_text(x, 106 * s, anchor="w", text=f"{now['letter']}  ·  {now['hz']:.0f} Hz",
                          fill=MUTED, font=self.fonts["small"])
            off = abs(now["cents"])
            tone = GOLD if off <= 10 else (RED if off > 25 else IVORY)
            c.create_text(x, 128 * s, anchor="w", text=f"{now['cents']:+d}센트  ·  {now['advice']}",
                          fill=tone if fresh else FAINT, font=self.fonts["small"])
            if tuned and self.pitch_target is not None:
                target = PITCH_TARGETS[self.autotune_version]
                c.create_text(x, 152 * s, anchor="w", text=f"→ {target}: {self.pitch_target['label']}",
                              fill=accent if fresh else FAINT, font=("맑은 고딕", 10, "bold"))
        else:
            c.create_text(x, 100 * s, anchor="w", text="소리를 내 보세요", fill=MUTED,
                          font=self.fonts["body"])
        # Below: scrolling pitch graph, one labelled row per semitone.
        x0, x1 = 12 * s, w - 14 * s
        top, bottom = 178 * s, h - 14 * s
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

        target_now = self.pitch_target["midi"] if (self.pitch_target and fresh) else None
        if target_now is not None and lo <= target_now <= hi:
            band = hex_mix(PANEL, accent if tuned else GOLD, 0.22)
            c.create_rectangle(x0, y(target_now) - row / 2, x1, y(target_now) + row / 2, fill=band, outline="")
        label_w = 86 * s
        for m in range(lo, hi + 1):
            natural = "#" not in SOLFEGE[m % 12]
            c.create_line(x0 + label_w, y(m), x1, y(m), fill=hex_mix(PANEL, IVORY, 0.16 if natural else 0.07))
            # Every semitone is named; the black-key ones a little dimmer.
            c.create_text(x0 + 4 * s, y(m), anchor="w", text=note_label(m),
                          fill=hex_mix(PANEL, IVORY, 0.6 if natural else 0.32),
                          font=("맑은 고딕", 8, "bold" if natural else "normal"))
        points = list(self.pitch_history)
        step = (x1 - (x0 + label_w)) / PITCH_POINTS

        def px(i):
            return x1 - (len(points) - 1 - i) * step

        # Target: where the tuner puts the voice (a faint guide when it is off).
        for i in range(1, len(points)):
            a, b = points[i - 1][1], points[i][1]
            if a is not None and a == b:
                c.create_line(px(i - 1), y(a), px(i), y(b), width=max(3, round(5 * s)),
                              fill=accent if tuned else hex_mix(PANEL, GOLD, 0.45), capstyle="round")
        # The voice itself.
        for i in range(1, len(points)):
            a, b = points[i - 1][0], points[i][0]
            if a is not None and b is not None and abs(a - b) < 3:
                c.create_line(px(i - 1), y(a), px(i), y(b), width=max(2, round(2 * s)), fill=IVORY)
        if points and points[-1][0] is not None:
            r = 4 * s
            c.create_oval(x1 - r, y(points[-1][0]) - r, x1 + r, y(points[-1][0]) + r, fill=IVORY, outline="")

    def _draw(self, recording):
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w < 2 or h < 2:
            return
        c.delete("all")
        cx, cy, r = self._geometry()
        s = self.scale
        ready = self.start_button.state != "disabled" or recording
        live = min(1.0, self.level ** 0.5)
        breath = 0.5 + 0.5 * math.sin(self.t * (4.0 if recording else 1.4))
        accent = RED if recording else GOLD
        if recording:
            glow = r * (1.08 + 0.05 * breath + 0.10 * live)
            c.create_oval(cx - glow, cy - glow, cx + glow, cy + glow,
                          outline=hex_mix(INK, RED, 0.35 + 0.3 * breath), width=max(1, round(2 * s)))
        rings = 9
        for ring in range(rings):
            k = ring / (rings - 1)
            rr = r * (0.42 + 0.58 * k) * (1 + 0.04 * live * math.sin(self.t * 9 + ring))
            heat = (0.15 + 0.35 * self.hovered) if not recording else 0.35
            heat = min(1.0, heat + live * (1 - k) * 0.8)
            color = hex_mix(hex_mix(INK, IVORY, 0.14), accent, heat if ready else 0.05)
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=color, width=max(1, round(s)))
        # The spinning groove highlight makes the disc feel like a record.
        start = math.degrees(self.spin) % 360
        c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=38, style="arc",
                     outline=hex_mix(INK, accent, 0.8 if ready else 0.2), width=max(2, round(3 * s)))
        core = r * (0.34 + (0.02 * breath if recording else 0.015 * self.hovered))
        core_color = RED if recording else (hex_mix(RED, IVORY, 0.12) if self.hovered else RED)
        if not ready:
            core_color = hex_mix(INK, RED, 0.3)
        c.create_oval(cx - core, cy - core, cx + core, cy + core, fill=core_color, outline="")
        if recording:
            q = core * 0.32
            c.create_rectangle(cx - q, cy - q, cx + q, cy + q, fill=IVORY, outline="")
        else:
            c.create_oval(cx - 4 * s, cy - 4 * s, cx + 4 * s, cy + 4 * s, fill=INK, outline="")
        compact = h < 320 * s
        tx, ty = (w * 0.69, cy) if compact else (cx, cy + r + 30 * s)
        if self.autotune_level:
            text = STAGE_TITLES[self.autotune_version] + ("   M A X" if self.autotune_level == 2 else "")
            c.create_text(tx, ty - 45 * s if compact else cy - r - 22 * s, text=text,
                          fill=HOT if self.autotune_level == 2 else VIOLET, font=self.fonts["kicker"])
        label = "탭해서 멈추기" if recording else ("탭해서 녹음" if ready else self.status.get())
        c.create_text(tx, ty, text=self.timer.get(), fill=IVORY, font=self.fonts["timer"])
        c.create_text(tx, ty + 40 * s, text=label,
                      fill=RED if recording else MUTED, font=self.fonts["small"])
