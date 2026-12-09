"""The mixer window: a Song take and the MR recorded with it, each with its own fader.

Per track: volume, mute (M), solo (S) and a waveform on the shared timeline (click to
seek). Below: the sync nudge for the voice. Export writes the mix as one WAV.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..core.mix import MAX_VOLUME, RATE, SYNC_RANGE_MS, Mix, Player
from ..core.takes import backing_track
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
)

MR_COLOR = hex_mix(IVORY, PANEL, 0.3)
TRACKS = (("voice", "목소리", GOLD), ("mr", "MR", MR_COLOR))
SAVE_DELAY_MS = 600


class Fader:
    """A flat slider on a canvas: trough, the part filled from ``origin``, a round knob.
    Click or drag to set, wheel to step, double-click for ``default``."""

    def __init__(self, parent, low, high, command, color, length, scale, origin=None,
                 default=None, step=1):
        import tkinter as tk

        self.low, self.high, self.command, self.color, self.step = low, high, command, color, step
        self.origin = low if origin is None else origin
        self.default = self.origin if default is None else default
        self.value = self.default
        self.scale = scale
        self.canvas = tk.Canvas(parent, width=length, height=round(20 * scale), bg=PANEL,
                                highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.bind("<Configure>", lambda event: self.draw())
        self.canvas.bind("<Button-1>", self._pointer)
        self.canvas.bind("<B1-Motion>", self._pointer)
        self.canvas.bind("<Double-Button-1>", lambda event: self.set(self.default))
        self.canvas.bind("<MouseWheel>",
                         lambda event: self.set(self.value + (step if event.delta > 0 else -step)))

    def grid(self, **kwargs):
        self.canvas.grid(**kwargs)

    def pack(self, **kwargs):
        self.canvas.pack(**kwargs)

    def get(self):
        return self.value

    def set(self, value):
        self.value = round(min(max(value, self.low), self.high))
        self.draw()
        self.command(self.value)

    def _span(self):
        pad = round(8 * self.scale)
        return pad, max(pad + 1, self.canvas.winfo_width() - pad)

    def _x(self, value):
        left, right = self._span()
        return left + (value - self.low) / (self.high - self.low) * (right - left)

    def _pointer(self, event):
        left, right = self._span()
        self.set(self.low + (event.x - left) / (right - left) * (self.high - self.low))

    def draw(self):
        c, s = self.canvas, self.scale
        c.delete("all")
        middle = c.winfo_height() / 2
        left, right = self._span()
        c.create_line(left, middle, right, middle, fill=RAISED, width=round(4 * s), capstyle="round")
        x = self._x(self.value)
        c.create_line(self._x(self.origin), middle, x, middle, fill=self.color, width=round(4 * s),
                      capstyle="round")
        r = round(6 * s)
        c.create_oval(x - r, middle - r, x + r, middle + r, fill=IVORY, outline="")


def clock(frames: int) -> str:
    seconds = int(frames // RATE)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class MixerWindow:
    def __init__(self, parent, take: Path, audio, fonts, scale):
        """Raises OSError/ValueError when the take or its MR cannot be read."""
        import tkinter as tk

        self.take = take
        when = datetime.fromtimestamp(take.stat().st_mtime)
        self.mix = Mix(take)
        self.player = Player(audio, self.mix)
        self.scale = scale
        self.on_exported = lambda path: None
        self.on_closed = lambda: None
        self.save_id = None
        self.ready = False  # no saving while the faders take their first values
        self.tick_id = None
        self.audible = {}
        s = scale

        self.window = tk.Toplevel(parent, bg=PANEL)
        self.window.title(f"믹스 · {when:%m월 %d일 %H:%M}")
        center_window(self.window, round(860 * s), round(420 * s))
        self.window.minsize(round(600 * s), round(380 * s))
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<space>", lambda event: self.toggle())

        frame = tk.Frame(self.window, bg=PANEL, padx=round(24 * s), pady=round(20 * s))
        frame.pack(fill="both", expand=True)
        head = tk.Frame(frame, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text="Mix", bg=PANEL, fg=IVORY, font=fonts["title"]).pack(side="left")
        self.export_button = flat_button(head, "내보내기", self.export)
        self.export_button.pack(side="right")
        self.status = tk.Label(head, text="", bg=PANEL, fg=MUTED, font=fonts["small"])
        self.status.pack(side="right", padx=(0, round(12 * s)))

        transport = tk.Frame(frame, bg=PANEL)
        transport.pack(fill="x", pady=(round(10 * s), round(12 * s)))
        self.play_button = tk.Button(
            transport, text="▶", command=self.toggle, bg=GOLD, fg=INK, activebackground=IVORY,
            activeforeground=INK, relief="flat", bd=0, width=3, font=("Segoe UI Symbol", 13),
            cursor="hand2")
        self.play_button.pack(side="left")
        self.time = tk.Label(transport, text="", bg=PANEL, fg=IVORY, font=("Segoe UI", 12))
        self.time.pack(side="left", padx=(round(12 * s), 0))

        grid = tk.Frame(frame, bg=PANEL)
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(3, weight=1)
        self.canvases, self.mute_buttons, self.solo_buttons = {}, {}, {}
        self.volume_scales, self.volume_texts = {}, {}
        for row, (key, label, color) in enumerate(TRACKS):
            grid.rowconfigure(row, weight=1)
            tk.Label(grid, text=label, bg=PANEL, fg=color, font=fonts["body"], width=6,
                     anchor="w").grid(row=row, column=0, sticky="w")
            mute = flat_button(grid, "M", lambda k=key: self.toggle_flag(k, "mute"))
            mute.configure(padx=6, width=2)
            mute.grid(row=row, column=1, padx=(0, 3))
            solo = flat_button(grid, "S", lambda k=key: self.toggle_flag(k, "solo"))
            solo.configure(padx=6, width=2)
            solo.grid(row=row, column=2, padx=(0, round(10 * s)))
            canvas = tk.Canvas(grid, bg=RAISED, highlightthickness=0, bd=0,
                               height=round(64 * s), cursor="hand2")
            canvas.grid(row=row, column=3, sticky="nsew", pady=round(4 * s))
            canvas.bind("<Configure>", lambda event, k=key: self.draw(k))
            canvas.bind("<Button-1>", self.seek_click)
            volume = Fader(grid, 0, round(MAX_VOLUME * 100),
                           lambda value, k=key: self.volume_changed(k, value), color,
                           round(140 * s), s, default=100, step=5)
            volume.grid(row=row, column=4, padx=(round(14 * s), 4))
            text = tk.Label(grid, text="", width=5, anchor="e", bg=PANEL, fg=IVORY,
                            font=("Segoe UI", 9))
            text.grid(row=row, column=5)
            self.canvases[key], self.mute_buttons[key], self.solo_buttons[key] = canvas, mute, solo
            self.volume_scales[key], self.volume_texts[key] = volume, text

        sync = tk.Frame(frame, bg=PANEL)
        sync.pack(fill="x", pady=(round(14 * s), 0))
        tk.Label(sync, text="싱크", bg=PANEL, fg=IVORY, font=fonts["body"], width=6,
                 anchor="w").pack(side="left")
        tk.Label(sync, text="목소리 앞으로", bg=PANEL, fg=MUTED, font=fonts["small"]).pack(side="left")
        self.sync_scale = Fader(sync, -SYNC_RANGE_MS, SYNC_RANGE_MS, self.sync_changed, GOLD,
                                round(300 * s), s, origin=0, step=5)
        self.sync_scale.pack(side="left", fill="x", expand=True, padx=8)
        tk.Label(sync, text="뒤로", bg=PANEL, fg=MUTED, font=fonts["small"]).pack(side="left")
        self.sync_text = tk.Label(sync, text="", width=8, anchor="e", bg=PANEL, fg=IVORY,
                                  font=("Segoe UI", 9))
        self.sync_text.pack(side="left")
        # Set the faders once every widget their commands touch exists.
        for key, _, _ in TRACKS:
            self.volume_scales[key].set(round(getattr(self.mix.settings, key) * 100))
        self.sync_scale.set(round(self.mix.settings.sync_ms))
        self.ready = True
        tk.Label(frame, text="파형 클릭: 그 위치부터 재생  ·  Space: 재생/일시정지  ·  "
                             "슬라이더 더블클릭: 기본값  ·  목소리가 늦게 들리면 싱크를 앞으로",
                 bg=PANEL, fg=FAINT, font=fonts["small"], anchor="w").pack(fill="x", pady=(8, 0))

        self.paint_buttons()
        self.tick()
        self.window.focus_set()

    # ---- settings -----------------------------------------------------------------
    def schedule_save(self):
        if not self.ready:
            return
        if self.save_id is not None:
            self.window.after_cancel(self.save_id)
        self.save_id = self.window.after(SAVE_DELAY_MS, self.save)

    def save(self):
        if self.save_id is not None:
            self.window.after_cancel(self.save_id)
        self.save_id = None
        try:
            self.mix.save()
        except OSError:
            self.status.config(text="설정을 저장하지 못했어요")

    def volume_changed(self, key, value):
        percent = int(float(value))
        setattr(self.mix.settings, key, percent / 100)
        self.volume_texts[key].config(text=f"{percent}%")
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
        self.sync_text.config(text=f"{ms:+d} ms")
        for key, _, _ in TRACKS:
            self.draw(key)
        self.schedule_save()

    def paint_buttons(self):
        settings = self.mix.settings
        for key, _, _ in TRACKS:
            muted = getattr(settings, f"{key}_mute")
            soloed = getattr(settings, f"{key}_solo")
            self.mute_buttons[key].configure(bg=RED if muted else RAISED, fg=IVORY)
            self.solo_buttons[key].configure(bg=GOLD if soloed else RAISED,
                                             fg=INK if soloed else IVORY)

    def refresh_tracks(self):
        """Redraw a track whose waveform flips between heard and silent."""
        for key, gain in zip(("voice", "mr"), self.mix.settings.gains(), strict=True):
            if self.audible.get(key) != bool(gain):
                self.draw(key)

    # ---- waveforms and playhead -----------------------------------------------------
    def draw(self, key):
        canvas = self.canvases[key]
        canvas.delete("wave")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        gain = self.mix.settings.gains()[0 if key == "voice" else 1]
        self.audible[key] = bool(gain)
        if width < 4 or height < 4:
            return
        step = max(2, round(2 * self.scale))
        peaks = self.mix.peaks(key, width // step)
        top = max(peaks, default=0.0)
        color = dict((k, c) for k, _, c in TRACKS)[key] if gain else FAINT
        middle, reach = height / 2, height / 2 - 3
        for column, peak in enumerate(peaks):
            if peak <= 0 or not top:
                continue
            half = max(1.0, peak / top * reach)
            x = column * step + step / 2
            canvas.create_line(x, middle - half, x, middle + half, fill=color,
                               width=max(1, step - 1), tags="wave")
        self.move_playhead()

    def move_playhead(self):
        length = self.mix.length() or 1
        for canvas in self.canvases.values():
            x = min(self.player.position / length, 1.0) * canvas.winfo_width()
            canvas.delete("head")
            canvas.create_line(x, 0, x, canvas.winfo_height(), fill=RED, width=2, tags="head")

    def seek_click(self, event):
        width = event.widget.winfo_width() or 1
        self.player.seek(event.x / width * self.mix.length())
        self.move_playhead()
        self.show_time()

    def show_time(self):
        self.time.config(text=f"{clock(self.player.position)} / {clock(self.mix.length())}")

    def tick(self):
        if self.player.ended():
            self.play_button.config(text="▶")
        self.show_time()
        self.move_playhead()
        self.tick_id = self.window.after(40, self.tick)

    # ---- transport, export, close ----------------------------------------------------
    def toggle(self):
        from tkinter import messagebox

        if self.player.playing:
            self.player.pause()
            self.play_button.config(text="▶")
            return
        try:
            self.player.play()
        except Exception as exc:
            messagebox.showerror("재생 실패", str(exc), parent=self.window)
            return
        self.play_button.config(text="❚❚")

    def export(self):
        from tkinter import filedialog, messagebox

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
        self.status.config(text=f"내보냄 · {destination.name}")
        self.on_exported(destination)

    def focus(self):
        self.window.deiconify()
        self.window.lift()
        self.window.focus_set()

    def close(self):
        self.player.pause()
        if self.tick_id is not None:
            self.window.after_cancel(self.tick_id)
        self.save()
        self.window.destroy()
        self.on_closed()
