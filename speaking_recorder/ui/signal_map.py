"""The signal diagram and the Windows device list."""

from tkinter import font

from ..core.routes import headphone_label, interface_name
from ..booster import db_label, send_level

BG = "#10151c"
PANEL = "#19212b"
LINE = "#33404e"
WHITE = "#f2f5fa"
DIM = "#afbed0"
MINT = "#68e5c2"
BLUE = "#83baff"
AMBER = "#ffcb78"
CORAL = "#ff9187"
FACE = "맑은 고딕"


def fit(face, text, width):
    if face.measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if face.measure(text[:mid] + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


def meter(c, x, y, width, peak, color, height=4):
    c.create_rectangle(x, y, x + width, y + height, fill=LINE, outline="")
    if peak > 0:
        c.create_rectangle(x, y, x + width * min(1, peak ** 0.5), y + height,
                           fill=CORAL if peak > 0.9 else color, outline="")


class Diagram:
    def __init__(self, canvas, inventory, scale):
        self.canvas, self.inventory, self.s = canvas, inventory, scale
        self.small = font.Font(family=FACE, size=9)
        self.bold = font.Font(family=FACE, size=12, weight="bold")
        self.labels = {}
        self.hits = []
        self.nodes = {}

    def label(self, name, width):
        key = name, int(width)
        if key not in self.labels:
            if len(self.labels) > 512:
                self.labels.clear()
            self.labels[key] = fit(self.small, name, width)
        return self.labels[key]

    def devices(self, rows):
        c, s = self.inventory, self.s
        w = c.winfo_width()
        if w < 20:
            return
        c.delete("all")
        self.hits.clear()
        y = 0
        count = max(1, len(rows))
        step = min(43*s, max(29*s, (c.winfo_height() - 70*s)/count))
        for capture, label, color in [(True, "입력", MINT), (False, "출력", BLUE)]:
            group = [d for d in rows if d.capture == capture]
            group.sort(key=lambda d: (not d.default, not d.comms, d.name))
            y += 15*s
            c.create_text(0, y, text=f"{label}    {len(group)}", font=(FACE, 10, "bold"),
                          fill=color, anchor="w")
            y += 13*s
            for row in group:
                role = " · ".join(r for r, on in (("기본", row.default), ("통신", row.comms)) if on)
                value = "음소거" if row.muted else ("—" if row.percent is None else f"{row.percent}%")
                self.hits.append((y, y + step, row))
                y += step*.4
                c.create_text(0, y, text=self.label(row.name, w - 113*s),
                              font=self.small, anchor="w", fill=WHITE)
                c.create_text(w - 48*s, y, text=role, anchor="e", font=self.small, fill=color)
                c.create_text(w, y, text=value, anchor="e", font=self.small,
                              fill=CORAL if row.muted else DIM)
                meter(c, 0, y + 10*s, w, row.level, color, 3*s)
                y += step*.6
            y += 6*s
        if not rows:
            c.create_text(0, y + 20*s, text="장치 정보를 읽을 수 없습니다.",
                          fill=DIM, anchor="w", font=self.small)
        c.configure(scrollregion=(0, 0, w, max(y, c.winfo_height())))

    def icon(self, kind, x, y, color):
        c, s = self.canvas, self.s

        def stroke(*coords):
            pts = [(x if i % 2 == 0 else y) + n*s for i, n in enumerate(coords)]
            c.create_line(*pts, width=1.8*s, capstyle="round", joinstyle="round", fill=color)

        def ring(a, b, d, e):
            c.create_oval(x+a*s, y+b*s, x+d*s, y+e*s, outline=color, width=1.6*s)

        if kind == "mic":
            ring(-3, -10, 3, 2)
            c.create_arc(x-7*s, y-7*s, x+7*s, y+6*s, start=180, extent=180,
                         style="arc", width=1.6*s, outline=color)
            stroke(0, 6, 0, 9)
            stroke(-4, 9, 4, 9)
        elif kind == "browser":
            c.create_rectangle(x-10*s, y-8*s, x+10*s, y+8*s, width=1.6*s, outline=color)
            stroke(-10, -4, 10, -4)
            stroke(-2, -1, 3, 2, -2, 5, -2, -1)
        elif kind == "local":
            c.create_arc(x-9*s, y-9*s, x+9*s, y+9*s, start=0, extent=180,
                         style="arc", width=1.6*s, outline=color)
            for sign in (-1, 1):
                stroke(9*sign, 0, 9*sign, 7, 5*sign, 7, 5*sign, 1, 9*sign, 1)
        else:
            for i, height in enumerate((3, 7, 10, 5, 2)):
                stroke(4*i-8, -height, 4*i-8, height)

    def status_mark(self, x, y, color, active, missing=False):
        c, s = self.canvas, self.s
        radius = 4*s
        tint = CORAL if missing else color if active else DIM
        c.create_oval(x-radius, y-radius, x+radius, y+radius, width=1.5*s,
                      outline=tint, fill=tint if active and not missing else PANEL)
        if missing:
            c.create_line(x-radius, y+radius, x+radius, y-radius, fill=tint, width=1.6*s)

    def draw(self, mic, local, voice_on, virtual, stereo_on, voice_peak, chrome_peak,
             cable_peak, cable_available, effect, input_db, virtual_db, local_peak, paths, dual=False,
             local_muted=False, cable_muted=False, peak_db=None, mic_open=False,
             interface_present=False, missing_mic=False, missing_output=False, preview=False):
        c, s = self.canvas, self.s
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50 or h < 60:
            return
        c.delete("all")
        self.nodes.clear()
        top, bottom = h*.26, h*.74
        voice_on = voice_on and not missing_mic
        mic_live = voice_on and (dual or not virtual) and not missing_output
        shared = voice_on and virtual and cable_available
        hearing = mic_live or paths.local or local_peak > 0 or (preview and not cable_muted)
        sending = shared or stereo_on or paths.direct
        playing = bool(paths.playback)
        source, stage, split, output = .16*w, .205*w, .415*w, .525*w
        small_bold = (FACE, 10, "bold")

        def wire(x1, y1, x2, y2, color, on, bridge=False):
            mid = (x1 + x2) / 2
            points = (x1, y1, mid, y1, mid, y2, x2-2, y2)
            if bridge:
                c.create_line(*points, smooth=True, splinesteps=30, width=8*s, fill=BG)
            c.create_line(*points, smooth=True, splinesteps=30, width=(2.5 if on else 1.5)*s,
                          fill=color if on else "#68788b", dash=() if on else (4, 5),
                          arrow="last", arrowshape=(7*s, 9*s, 3*s))

        def text(x, y, name, color, face=None):
            c.create_text(x, y, text=name, fill=color, font=face or self.small)

        def card(key, a, b, y, title, detail, tint, active, peak=None, icon=None, missing=False):
            half = (42 if icon else 36 if peak is not None else 25)*s
            mid = (a+b)/2
            self.nodes[key] = (a, y, b-a, half)
            color = tint if active else DIM
            c.create_rectangle(a, y-half, b, y+half, fill=PANEL, outline=tint if active else LINE)
            self.status_mark(a+3*s, y-half+3*s, tint, active, missing)
            if icon:
                self.icon(icon, mid, y-23*s, color)
            face = small_bold if self.small.measure(title)*1.25 < b-a-10*s else self.small
            text(mid, y+(0 if icon else -12 if peak is not None else -9)*s,
                 self.label(title, b-a-8*s), WHITE, face)
            text(mid, y+(19 if icon else 8 if peak is not None else 10)*s,
                 self.label(detail, b-a-8*s), color)
            if peak is not None:
                meter(c, a+8*s, y+half-10*s, b-a-16*s, peak, tint, 3*s)

        def readout(key, a, b, y, title, level, detail, tint, active, peak, missing=False):
            half = min(51*s, h*.224)
            mid = (a+b)/2
            self.nodes[key] = (a, y, b-a, half)
            c.create_rectangle(a, y-half, b, y+half, fill=PANEL, outline=tint if active else LINE)
            self.status_mark(a+3*s, y-half+3*s, tint, active, missing)
            text(mid, y-half*.67, title, WHITE, small_bold)
            face = self.bold if self.bold.measure(level) <= b-a-6*s else small_bold
            text(mid, y-half*.17, level, tint if active else DIM, face)
            text(mid, y+half*.32, detail, DIM)
            meter(c, a+8*s, y+half*.68, b-a-16*s, peak if active else 0, tint, 4*s)

        opened = (voice_on or mic_open) and not missing_mic
        maximum = db_label(peak_db).removesuffix(" dBFS")
        readout("mic", 4*s, source, top, "마이크", db_label(input_db) if opened else "분리됨" if missing_mic else "꺼짐",
                f"최대 {maximum}" if opened else "보정 전", MINT, opened, voice_peak, missing_mic)
        wire(source, top, stage, top, MINT, voice_on)
        interface = interface_name(mic)
        card("input", stage, split, top, interface or mic or "입력 없음",
             "연결 끊김" if missing_mic else "Windows · " + (effect if voice_on else "대기"),
             MINT, voice_on, missing=missing_mic or not mic)
        wire(split, top-10*s, output, top-10*s, MINT, mic_live)
        wire(split, top+10*s, output, bottom-14*s, MINT, shared)

        card("browser", 4*s, source, bottom, "Chrome",
             "재생 중" if playing else "공유 중" if stereo_on else "대기",
             BLUE, playing or stereo_on, max(chrome_peak, paths.peak), "browser")
        play_y, share_y = bottom-22*s, bottom+21*s
        if playing:
            # Chrome sharing branches BEFORE the playback booster.
            if paths.booster:
                wire(source, play_y, stage, play_y, BLUE, True)
                self.nodes["boost"] = (stage, play_y, split-stage, 15*s)
                c.create_rectangle(stage, play_y-15*s, split, play_y+15*s, fill=PANEL, outline=AMBER)
                self.status_mark(stage+3*s, play_y-12*s, AMBER, True)
                text((stage+split)/2, play_y, self.label(paths.booster, split-stage-6*s), AMBER)
            if paths.local:
                if not paths.booster:
                    c.create_line(source, play_y, split, play_y, fill=BLUE, width=2.5*s)
                wire(split, play_y, output, top+14*s, BLUE, True, bridge=True)
            if paths.other:
                y = (top+bottom)/2
                start = split if paths.booster or paths.local else source
                end = output if start == split else stage
                wire(start, play_y, end, y, BLUE, True)
                card("steps", end, end+w*.28, y, "Windows 출력", " · ".join(paths.other), BLUE, True)
        wire(source, share_y, output, share_y, BLUE, stereo_on or paths.direct)
        text((stage+split)/2, share_y+14*s,
             "직접 재생" if paths.direct else "공유 중" if stereo_on else "공유 꺼짐",
             BLUE if stereo_on or paths.direct else DIM)

        end = w*.69
        card("local", output, end, top, "Windows", "음소거" if local_muted else "연결됨" if hearing else "대기",
             CORAL if local_muted else MINT, hearing, local_peak, missing=not local)
        audible = hearing and not local_muted and bool(local)
        phones = headphone_label(local)
        if paths.interface:
            wire(end, top, .73*w, top, MINT, audible)
            card("interface", .73*w, .87*w, top, paths.interface,
                 "오인페 출력" if audible else "음소거" if local_muted else "대기", MINT, audible)
            wire(.87*w, top, .91*w, top, MINT, audible)
        else:
            # Park the bypassed interface clear of the direct signal path.
            y = top + min(46*s, h*.18)
            label = "MiniFuse 1 · " + ("미사용" if interface_present else "연결 끊김")
            text(.85*w, y, label, DIM)
            self.status_mark(.85*w-self.small.measure(label)/2-10*s, y, DIM, False, not interface_present)
            if phones:
                wire(end, top, .88*w, top, MINT, audible)
                text(.785*w, top-15*s, "직접 연결", MINT if audible else DIM)
            else:
                wire(end, top, .73*w, top, MINT, audible)
                card("earphones", .73*w, w-4*s, top, local or "장치 없음",
                     "연결됨" if audible else "음소거" if local_muted else "대기", MINT, audible,
                     missing=not local)
        if paths.interface or phones:
            x = .95*w if paths.interface else .936*w
            self.nodes["earphones"] = (x-.06*w, top, .12*w, 24*s)
            self.icon("local", x, top-11*s, MINT if audible else DIM)
            text(x, top+13*s, phones or "이어폰", WHITE if audible else DIM,
                 self.small if len(phones)>4 else small_bold)

        end = w*.725
        source_name, value = send_level(virtual_db, shared, stereo_on or paths.direct)
        title = "가상 마이크" if cable_available else "VB-CABLE 없음"
        if not cable_available:
            value, source_name = "연결 안 됨", "장치 확인"
        elif cable_muted:
            value, source_name = "음소거", "CABLE Output"
        elif not sending:
            value, source_name = "송출 꺼짐", "CABLE Output"
        readout("virtual", output, end, bottom, title, value, source_name,
                CORAL if cable_muted else BLUE, sending and not cable_muted, cable_peak, not cable_available)
        if preview:
            x = .59*w
            y1 = bottom-self.nodes["virtual"][3]
            y2 = top+self.nodes["local"][3]
            color = DIM if cable_muted or local_muted else AMBER
            c.create_line(x, y1, x, y2+1, fill=color, width=2.5*s, tags="preview-edge",
                          arrow="last", arrowshape=(7*s, 9*s, 4*s),
                          dash=(3, 3) if color == DIM else ())
            text(x+36*s, (y1+y2)/2, "듣기", color)
        names = paths.receivers
        connected = bool(names) and cable_available
        wire(end, bottom, w*.78, bottom, BLUE, connected and sending and not cable_muted)
        status = "확인 중" if names is None else "입력 앱 없음"
        if not cable_available:
            status = "장치 없음"
        if connected:
            status = names[0] + (f" 외 {len(names)-1}개" if len(names)>1 else "")
        card("receivers", w*.78, w-4*s, bottom, "입력을 연 앱", status, BLUE, connected, missing=not cable_available)
