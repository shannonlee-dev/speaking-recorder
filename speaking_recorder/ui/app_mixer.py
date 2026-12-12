"""Application session levels and optional Volume Booster routing."""

import time
import tkinter as tk
from tkinter import ttk

from .signal_map import AMBER, BG, BLUE, DIM, FACE, LINE, MINT, PANEL, WHITE


class AppMixer:
    def __init__(self, root, host, button, caption):
        self.host = host
        self.controls = host.controls
        self.frame = page = tk.Frame(root, bg=BG, padx=28, pady=18)
        self.rows = {}
        self.devices = []
        self.button, self.caption = button, caption
        header = tk.Frame(page, bg=BG)
        header.pack(fill="x")
        caption(header, "앱별 볼륨 믹서", 16, WHITE, True).pack(side="left")
        button(header, "증폭 모두 해제", self.reset).pack(side="right")
        caption(page, "Windows가 앱별 음량과 음소거를 기억합니다. 추가 증폭은 Audio Tower를 닫으면 해제됩니다.",
                10).pack(fill="x", pady=(5, 16))
        bar = tk.Frame(page, bg=PANEL, padx=14, pady=12)
        bar.pack(fill="x")
        self.route = caption(bar, "Volume Booster 연결 중", 10, MINT, True)
        self.route.pack(side="left")
        self.sink = ttk.Combobox(bar, state="readonly", width=32, style="Song.TCombobox")
        self.sink.pack(side="right")
        self.sink.bind("<<ComboboxSelected>>", self.change_sink)
        caption(bar, "쓰지 않는 우회 장치  ").pack(side="right")
        self.note = caption(page, "", 10, AMBER)
        self.note.pack(fill="x", pady=(8, 16))
        labels = tk.Frame(page, bg=BG, padx=14)
        labels.pack(fill="x", padx=(0, 16))
        for i, name in enumerate(("앱 / 출력 위치", "Windows 음량", "음소거", "추가 증폭", "상태")):
            caption(labels, name, 10, WHITE, True).grid(row=0, column=i, sticky="w")
        self.columns(labels)
        self.scroller = c = tk.Canvas(page, bg=BG, highlightthickness=0)
        scroll = ttk.Scrollbar(page, command=c.yview)
        scroll.pack(side="right", fill="y", pady=10)
        c.pack(fill="both", expand=True, pady=10)
        c.configure(yscrollcommand=scroll.set, yscrollincrement=24)
        self.list = tk.Frame(c, bg=BG)
        window = c.create_window(0, 0, window=self.list, anchor="nw")
        c.bind("<Configure>", lambda e: c.itemconfigure(window, width=e.width))
        self.list.bind("<Configure>", lambda _: c.configure(scrollregion=c.bbox("all")))
        self.empty = caption(self.list, "소리를 재생한 앱이 여기에 표시됩니다.", 11)
        self.empty.pack(pady=32)

    @staticmethod
    def columns(frame):
        for i, weight in enumerate((30, 25, 11, 21, 13)):
            frame.columnconfigure(i, weight=weight, uniform="mixer")

    def wheel(self, e):
        if self.frame.winfo_ismapped():
            self.scroller.yview_scroll(-int(e.delta / 40), "units")

    def change_sink(self, _):
        idx = self.sink.current()
        if idx >= 0:
            self.controls.configure(self.devices[idx][0])

    def reset(self):
        self.controls.configure(self.controls.sink, reset=True)
        for row in self.rows.values():
            row["boost"].set(100)
            row["boost_text"].configure(text="100%")

    def make_row(self, key):
        line = tk.Frame(self.list, bg=PANEL, pady=13, padx=14)
        line.pack(fill="x", pady=(0, 4))
        self.columns(line)
        row = {"frame": line, "dragging": False, "pending": 0}
        name = tk.Frame(line, bg=PANEL)
        name.grid(row=0, column=0, sticky="ew", padx=(0, 16))
        row["name"] = self.caption(name, "", 11, WHITE, True, width=1)
        row["name"].pack(fill="x")
        row["out"] = self.caption(name, "", 9, DIM, width=1)
        row["out"].pack(fill="x")
        row["status"] = self.caption(line, "", 9, BLUE, wraplength=140)
        row["status"].grid(row=0, column=4, sticky="w")
        row["muted"] = tk.BooleanVar(line)
        def mute():
            row["pending"] = time.monotonic() + 1.2
            self.controls.session(key, muted=row["muted"].get())

        check = tk.Checkbutton(line, text="음소거", variable=row["muted"], bg=PANEL, fg=WHITE,
                               activeforeground=WHITE, activebackground=PANEL, selectcolor=BG,
                               font=(FACE, 10), command=mute)
        check.grid(row=0, column=2, sticky="w")

        def slider(kind, column, low, high, color):
            box = tk.Frame(line, bg=PANEL)
            box.grid(row=0, column=column, sticky="ew", padx=(0, 14))
            label = self.caption(box, "", 10, color, width=5)
            label.pack(side="right")
            control = tk.Scale(box, from_=low, to=high, orient="horizontal", length=50,
                               bg=color, activebackground=WHITE, troughcolor=LINE,
                               sliderrelief="flat", width=12, sliderlength=15, showvalue=False,
                               highlightthickness=0, bd=0, resolution=1 if low == 0 else 5)
            control.pack(fill="x", expand=True, padx=(0, 6))
            row[kind], row[kind + "_text"] = control, label

            def apply(_):
                row["dragging"] = False
                value = control.get()
                if kind == "boost":
                    self.controls.boost(key, value)
                else:
                    row["pending"] = time.monotonic() + 1.2
                    self.controls.session(key, percent=value)
                label.configure(text=f"{value}%")

            control.configure(command=lambda n: label.configure(text=f"{n}%"))
            control.bind("<ButtonPress-1>", lambda _: row.update(dragging=True))
            control.bind("<ButtonRelease-1>", apply)
            control.bind("<KeyRelease>", apply)

        slider("volume", 1, 0, 100, MINT)
        slider("boost", 3, 100, 400, BLUE)
        for child in [line, *line.winfo_children(), *name.winfo_children()]:
            child.bind("<MouseWheel>", self.wheel)
        return row

    def update(self):
        state = self.host.state
        sink, output = state.get("Sink"), state.get("Output")
        if not output and state.get("Error"):
            self.route.configure(text="증폭 연결 안 됨")
        if output:
            self.route.configure(text="듣는 곳    " + output["Name"])
        devices = [(None, "자동  ·  디지털 출력만")] + [
            (d["Id"], d["Name"]) for d in state.get("SinkCandidates") or []]
        if devices != self.devices:
            self.devices = devices
            self.sink.configure(values=[name for _, name in devices])
            self.sink.current(next((i for i, d in enumerate(devices)
                                    if d[0] == self.controls.sink), 0))
        error = state.get("Error")
        self.note.configure(text=error or (
            f"증폭할 때 {sink['Name']} 장치는 음소거됩니다. 현재 쓰지 않는 장치인지 확인하세요."
            if sink else "증폭에는 여분의 출력 장치가 필요합니다."))
        apps = {a["Key"]: a for a in state.get("Apps") or []}
        sessions = {a["Key"]: a for a in state.get("Sessions") or []}
        for key in self.rows.keys() - sessions.keys() - self.controls.apps.keys():
            self.rows.pop(key)["frame"].destroy()
        if sessions:
            self.empty.pack_forget()
        elif not self.rows:
            self.empty.pack(pady=32)
        for key, session in sessions.items():
            if key not in self.rows:
                self.rows[key] = self.make_row(key)
            row = self.rows[key]
            app = apps.get(key, {})
            row["name"].configure(text=session["Name"])
            row["out"].configure(text=output["Name"] if app.get("IsBoosting") else session["Output"])
            if not row["dragging"] and time.monotonic() >= row["pending"]:
                row["muted"].set(session["Muted"])
                for kind, value in (("volume", session["Percent"]),
                                    ("boost", self.controls.apps.get(key, {}).get("Percent", 100))):
                    row[kind].set(value)
                    row[kind + "_text"].configure(text=f"{value}%")
            row["boost"].configure(state="normal" if sink and key in apps and not error else "disabled")
            status = app.get("Error") or ("증폭 중" if app.get("IsBoosting") else
                                          "재생 중" if session["Playing"] else "대기")
            row["status"].configure(text=status, fg=AMBER if app.get("Error") else BLUE)
        for key in self.rows.keys() - sessions.keys():
            self.rows[key]["status"].configure(text="앱 종료됨")

