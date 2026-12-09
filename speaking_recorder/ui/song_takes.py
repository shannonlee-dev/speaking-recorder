"""Song mode's takes list: newest first, tap to play (or to mix, when the MR was
recorded with it), ✕ to send to the Recycle Bin."""

from __future__ import annotations

import queue
import threading
import wave
from datetime import datetime

from ..core.takes import companions, has_backing, scan_recordings, take_processing
from ..windows import play_file, recycle_file, set_playback_volume, stop_playback
from .mixer import MixerWindow
from .theme import FAINT, GOLD, IVORY, MUTED, PANEL, RAISED, RED, flat_button


class SongTakes:
    """Newest-first list of takes: tap to play or mix, ✕ to send to the Recycle Bin."""

    def __init__(self, parent, fonts, scale):
        import tkinter as tk

        self.fonts = fonts
        self.scale = scale
        self.frame = tk.Frame(parent, bg=PANEL, padx=22, pady=22)
        self.records = []
        self.folder = None
        self.generation = 0
        self.results = queue.Queue()
        self.idle = True
        self.playing = None
        self.play_timer = None
        self.on_deleted = lambda path: None
        self.audio = None  # the sound card for the mixer (set by the app)
        self.mixer = None  # the open MixerWindow
        head = tk.Frame(self.frame, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text="Takes", bg=PANEL, fg=IVORY, font=fonts["title"]).pack(side="left")
        self.folder_button = flat_button(head, "폴더", None)
        self.folder_button.configure(font=fonts["small"], bg=PANEL)
        self.folder_button.pack(side="right")
        self.count = tk.Label(self.frame, text="", bg=PANEL, fg=MUTED, font=fonts["small"],
                              anchor="w")
        self.count.pack(fill="x", pady=(2, 14))
        holder = tk.Frame(self.frame, bg=PANEL)
        holder.pack(fill="both", expand=True)
        self.list_canvas = tk.Canvas(holder, bg=PANEL, highlightthickness=0, bd=0)
        self.list_canvas.pack(fill="both", expand=True)
        self.rows = tk.Frame(self.list_canvas, bg=PANEL)
        window = self.list_canvas.create_window(0, 0, anchor="nw", window=self.rows)
        self.list_canvas.bind(
            "<Configure>", lambda e: self.list_canvas.itemconfigure(window, width=e.width)
        )
        self.rows.bind(
            "<Configure>",
            lambda e: self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all")),
        )
        self.frame.bind("<Enter>", lambda e: self.frame.bind_all("<MouseWheel>", self._wheel))
        self.frame.bind("<Leave>", lambda e: self.frame.unbind_all("<MouseWheel>"))
        foot = tk.Frame(self.frame, bg=PANEL)
        foot.pack(fill="x", pady=(12, 0))
        tk.Label(foot, text="재생 음량", bg=PANEL, fg=MUTED, font=fonts["small"]).pack(side="left")
        self.volume_text = tk.Label(foot, text="100%", width=5, anchor="e", bg=PANEL, fg=IVORY,
                                    font=("Segoe UI", 9))
        self.volume_text.pack(side="right")
        self.volume_scale = tk.Scale(
            foot, from_=0, to=100, orient="horizontal", showvalue=False,
            command=self.volume_changed, bg=PANEL, troughcolor=RAISED, activebackground=GOLD,
            highlightthickness=0, bd=0, sliderrelief="flat", sliderlength=16, width=6,
            cursor="hand2",
        )
        self.volume_scale.set(100)
        self.volume_scale.pack(side="left", fill="x", expand=True, padx=(10, 4))
        self.volume_changed(100)
        self.render()

    def grid(self, **kwargs):
        self.frame.grid(**kwargs)

    def _wheel(self, event):
        self.list_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def volume_changed(self, value):
        percent = int(float(value))
        self.volume_text.config(text=f"{percent}%")
        try:
            set_playback_volume(percent / 100)
        except OSError:
            self.volume_text.config(text="—")

    def load(self, folder):
        self.folder = folder
        self.refresh()

    def refresh(self):
        if self.folder is None:
            return
        self.generation += 1
        generation, folder, results = self.generation, self.folder, self.results

        def scan():
            try:
                results.put((generation, scan_recordings(folder)))
            except OSError:
                results.put((generation, []))

        threading.Thread(target=scan, daemon=True).start()

    def poll(self):
        try:
            while True:
                generation, records = self.results.get_nowait()
                if generation == self.generation:
                    self.records = records
                    self.render()
        except queue.Empty:
            pass

    def set_idle(self, idle):
        if idle != self.idle:
            self.idle = idle
            self.render()

    def render(self):
        import tkinter as tk

        for child in self.rows.winfo_children():
            child.destroy()
        total = len(self.records)
        self.count.config(text=f"{total}개의 테이크" if total else "")
        if not total:
            tk.Label(self.rows, text="아직 테이크가 없어요\n\n가운데 원을 눌러\n첫 곡을 불러 보세요",
                     bg=PANEL, fg=MUTED, font=self.fonts["body"], pady=60).pack(fill="x")
            return
        for position, record in enumerate(self.records):
            number = total - position
            playing = record.path == self.playing
            bg = RAISED if playing else PANEL
            row = tk.Frame(self.rows, bg=bg, padx=12, pady=9,
                           cursor="hand2" if self.idle else "")
            row.pack(fill="x", pady=(0, 2))
            tk.Label(row, text=f"{number:02d}", width=3, anchor="w", bg=bg,
                     fg=GOLD if playing or position == 0 else MUTED,
                     font=self.fonts["take"]).pack(side="left")
            when = datetime.fromtimestamp(record.modified)
            info = tk.Frame(row, bg=bg)
            info.pack(side="left", fill="x", expand=True, padx=(8, 0))
            tk.Label(info, text=("■  재생 중" if playing else f"{when:%m월 %d일}"),
                     anchor="w", bg=bg, fg=GOLD if playing else IVORY,
                     font=self.fonts["body"]).pack(fill="x")
            seconds = int(record.seconds)
            # "gate": a take processed by the removed noise gate (its record still says so).
            badge = "   ·   MR" if has_backing(record.path) else ""
            badge += {"tune": "   ·   튠", "mix": "   ·   믹스", "gate": "   ·   게이트"}.get(take_processing(record.path), "")
            tk.Label(info, text=f"{when:%H:%M}   ·   {seconds // 60:02d}:{seconds % 60:02d}{badge}",
                     anchor="w", bg=bg, fg=MUTED, font=("Segoe UI", 9)).pack(fill="x")
            delete = tk.Label(row, text="✕", bg=bg, fg=FAINT, font=("Segoe UI", 10),
                              cursor="hand2" if self.idle else "", padx=4)
            delete.pack(side="right")
            if self.idle:
                delete.bind("<Enter>", lambda e, w=delete: w.config(fg=RED))
                delete.bind("<Leave>", lambda e, w=delete: w.config(fg=FAINT))
                delete.bind("<ButtonRelease-1>", lambda e, p=record.path: self.delete(p))
            for widget in (row, info, *row.winfo_children(), *info.winfo_children()):
                if widget is not delete:
                    widget.bind("<ButtonRelease-1>",
                                lambda e, r=record: self.toggle(r))

    def toggle(self, record):
        from tkinter import messagebox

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
        self.playing = record.path
        if self.play_timer is not None:
            self.frame.after_cancel(self.play_timer)
        # winsound has no end event; clear the highlight when the take should be over.
        self.play_timer = self.frame.after(int(record.seconds * 1000) + 300, self._ended)
        self.render()

    def open_mixer(self, path):
        from tkinter import messagebox

        if self.mixer is not None and self.mixer.take == path:
            self.mixer.focus()
            return
        self.close_mixer()
        if self.playing is not None:
            self.stop()
        try:
            mixer = MixerWindow(self.frame.winfo_toplevel(), path, self.audio, self.fonts, self.scale)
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
        self.play_timer = None
        self.playing = None
        self.render()

    def stop(self):
        stop_playback()
        if self.play_timer is not None:
            self.frame.after_cancel(self.play_timer)
        self._ended()

    def delete(self, path):
        from tkinter import messagebox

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
