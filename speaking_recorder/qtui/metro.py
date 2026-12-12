"""소리 지도 as a night metro map, and the Windows station list beside it.

Every source runs its own line: voice (green) from the mic through the tuner to its device,
other apps (blue) from Chrome through the Windows hub to the outputs, the virtual mic (orange)
to the apps that opened it, final listen (violet) from the virtual mic back to my device.
Lines bend only at 45 and 90 degrees. A segment that can be switched is drawn with a key;
clicking it puts that service in or out of operation. A suspended segment is greyed with a
dashed centre; a resumed one draws itself in along its path.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from ..booster import db_label, send_level, send_target
from ..core.routes import Output, output_lane, second_lane
from . import theme
from .theme import BG, CHROME, FAINT, LISTEN, QUIET, RED, TEXT, TRACK, VIRTUAL, VOICE

DRAW_IN = 0.2  # seconds a resumed segment takes to draw along its path
IDLE_RING = "#5b616b"  # a station with no service: still readable on the ground (3:1)

# What a click on each switchable segment does, for its tooltip.
EDGE_NAMES = {
    "mic": "마이크 → 입력", "tune": "입력 → 오토튠", "local": "목소리 → 내 출력 장치",
    "virtual": "목소리 → 가상 마이크", "share": "Chrome → 가상 마이크",
    "preview": "가상 마이크 → 최종 입력 듣기", "win0": "Windows → 출력", "win1": "Windows → 출력",
}


@dataclass
class Segment:
    points: list
    color: str
    on: bool
    key: str | None = None
    label: str = ""  # shown beside a segment (e.g. 공유 중)
    note: bool = False  # suspended where the service breaks: say 운행 중지


@dataclass
class Station:
    key: str
    x: float
    y: float
    title: str
    detail: str = ""
    on: bool = False
    color: str = TEXT  # the line colour its level meter and value use
    transfer: bool = False
    tracks: int = 1  # a capsule across parallel tracks
    missing: bool = False
    value: str = ""  # a reading in tabular figures (dBFS)
    peak: float | None = None
    side: str = "above"  # where the name goes: above (detail below), left, below
    width: float = 160  # room for the label
    icon: str = ""  # listener pictogram drawn after the station
    extra: list = field(default_factory=list)
    bypass: bool = False


def rounded(points, radius):
    """A polyline with its corners rounded, as metro bends are drawn."""
    points = [pt for i, pt in enumerate(points)
              if i == 0 or abs(pt[0] - points[i - 1][0]) + abs(pt[1] - points[i - 1][1]) > .5]
    if len(points) < 2:
        points = points * 2
    path = QPainterPath(QPointF(*points[0]))
    for i in range(1, len(points) - 1):
        (ax, ay), (px, py), (bx, by) = points[i - 1], points[i], points[i + 1]
        la = ((px - ax) ** 2 + (py - ay) ** 2) ** .5
        lb = ((bx - px) ** 2 + (by - py) ** 2) ** .5
        if la < 1e-6 or lb < 1e-6:
            continue
        r = min(radius, la / 2, lb / 2)
        path.lineTo(px - (px - ax) / la * r, py - (py - ay) / la * r)
        path.quadTo(QPointF(px, py), QPointF(px + (bx - px) / lb * r, py + (by - py) / lb * r))
    path.lineTo(QPointF(*points[-1]))
    return path


def partial(points, fraction):
    """The first fraction of a polyline's length."""
    lengths = [((bx - ax) ** 2 + (by - ay) ** 2) ** .5
               for (ax, ay), (bx, by) in zip(points, points[1:], strict=False)]
    left = sum(lengths) * max(0.0, min(1.0, fraction))
    out = [points[0]]
    for (ax, ay), (bx, by), length in zip(points, points[1:], lengths, strict=False):
        if left >= length:
            out.append((bx, by))
            left -= length
            continue
        if length:
            t = left / length
            out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
        break
    return out if len(out) > 1 else [points[0], points[0]]


def trim(points, head, tail):
    """The polyline without its first head and last tail pixels: a line's casing must not
    notch the line it branches from or the station it ends at."""
    total = sum(((bx - ax) ** 2 + (by - ay) ** 2) ** .5 for (ax, ay), (bx, by) in zip(points, points[1:], strict=False))
    if total <= head + tail:
        return None
    start = partial(points, head / total)[-1]
    body = partial(points, (total - tail) / total)
    cut = partial(points, head / total)
    return [start] + body[len(cut) - 1:]


def midpoint(points):
    """Middle of the longest straight piece: where a segment's words go."""
    best = max(zip(points, points[1:], strict=False), key=lambda p: abs(p[1][0] - p[0][0]) + abs(p[1][1] - p[0][1]))
    (ax, ay), (bx, by) = best
    return (ax + bx) / 2, (ay + by) / 2, abs(by - ay) < 1


class Metro(QWidget):
    """The map. draw() takes the console's readings; paintEvent draws the stored scene."""

    pressed = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(640, 380)
        self.segments: list[Segment] = []
        self.stations: list[Station] = []
        self.nodes: dict[str, QRectF] = {}
        self.edges: list = []  # (key, hit shape)
        self.lanes: list[str] = []
        self.active: set[str] = set()
        self.lit: dict[str, bool] = {}
        self.started: dict[str, float] = {}
        self.hover = None
        self.z = 1.0
        self.args = None
        self._font_scale = None
        self.animator = QTimer(self)
        self.animator.setInterval(16)
        self.animator.timeout.connect(self._animate)

    # --- geometry ------------------------------------------------------------------------
    def zoom(self):
        w, h = self.width(), self.height()
        return max(.85, min(1.45, w / 1280, h / 620))

    def node_at(self, x, y):
        for key, rect in self.nodes.items():
            if rect.contains(QPointF(x, y)):
                return key
        return None

    def edge_at(self, x, y):
        point = QPointF(x, y)
        for key, shape in reversed(self.edges):
            if shape.contains(point):
                return key
        return None

    def texts(self):
        """Every word the map shows (for tests and accessibility)."""
        out = []
        for st in self.stations:
            out += [st.title, st.detail] + ([st.value] if st.value else [])
            out += [text for text, _ in st.extra] + ([st.icon] if st.icon else [])
        out += [seg.label for seg in self.segments if seg.label]
        out += ["운행 중지" for seg in self.segments if seg.note and not seg.on]
        return out

    def segment(self, key):
        return next((seg for seg in self.segments if seg.key == key), None)

    def running(self, color):
        return [seg for seg in self.segments if seg.on and seg.color == color]

    # --- input ---------------------------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            p = event.position()
            self.pressed.emit(p.x(), p.y())

    def mouseMoveEvent(self, event):
        p = event.position()
        node = self.node_at(p.x(), p.y())
        edge = None if node else self.edge_at(p.x(), p.y())
        target = edge or node
        self.setCursor(Qt.CursorShape.PointingHandCursor if target else Qt.CursorShape.ArrowCursor)
        if edge != self.hover:
            self.hover = edge
            self.update()
            if edge:
                state = "운행 중 · 눌러서 중지" if self.lit.get(edge) else "운행 중지 · 눌러서 운행"
                if edge.startswith("win"):
                    state = ("기본 출력 · Windows 소리가 여기로 갑니다" if self.lanes[int(edge[3:])] == self.default_output
                             else "눌러서 이 장치를 Windows 기본 출력으로")
                QToolTip.showText(event.globalPosition().toPoint(),
                                  f"{EDGE_NAMES.get(edge, edge)}\n{state}", self)
            else:
                QToolTip.hideText()

    def leaveEvent(self, _event):
        if self.hover:
            self.hover = None
            self.update()

    def resizeEvent(self, event):
        if self.args is not None:
            self._build(*self.args)
        super().resizeEvent(event)

    # --- scene ---------------------------------------------------------------------------
    def draw(self, *args, **kwargs):
        # Endpoint snapshots are immutable values. Copy the mutable name index
        # so replacing an entry in the same dictionary also invalidates the scene.
        if kwargs.get("devices") is not None:
            kwargs["devices"] = kwargs["devices"].copy()
        if self.args == (args, kwargs):
            return
        self.args = (args, kwargs)
        self._build(args, kwargs)

    def _build(self, args, kwargs):
        self._scene(*args, **kwargs)
        now = time.monotonic()
        keys = {key for key, _ in self.edges}
        self.lit = {k: v for k, v in self.lit.items() if k in keys}
        self.started = {k: v for k, v in self.started.items() if k in keys}
        if self.hover and self.hover not in keys:
            self.hover = None
            QToolTip.hideText()
        for seg in self.segments:
            if seg.key not in keys:
                continue
            was = self.lit.get(seg.key)
            if seg.on and was is False:
                self.started[seg.key] = now
            self.lit[seg.key] = seg.on
        if self.started and not self.animator.isActive():
            self.animator.start()
        self.update()

    def _animate(self):
        now = time.monotonic()
        self.started = {k: t for k, t in self.started.items() if now - t < DRAW_IN}
        if not self.started:
            self.animator.stop()
        self.update()

    def _scene(self, mic, local, voice_on, virtual, stereo_on, voice_peak, chrome_peak,
               cable_peak, cable_available, effect, input_db, virtual_db, local_peak, paths,
               dual=False, local_muted=False, cable_muted=False, peak_db=None, mic_open=False,
               missing_mic=False, missing_output=False, preview=False, tuned=True,
               default_output="", devices=None, partner="", local_switch=True):
        w, h = self.width(), self.height()
        z = self.z = self.zoom()
        self.segments, self.stations = [], []
        self.active = set()
        left, right, top, bottom = 34 * z, w - 30 * z, 84 * z, h - 70 * z

        def X(f):
            return left + (right - left) * f

        def Y(f):
            return top + (bottom - top) * f

        track = 11 * z  # distance between parallel lines in one corridor
        yV, yH, yC, yS = Y(0), Y(.36), Y(.62), Y(.9)
        voice_on = voice_on and not missing_mic
        mic_live = voice_on and (dual or not virtual) and not missing_output
        shared = voice_on and virtual and cable_available
        preview = preview and cable_available and bool(local)
        stereo_on = stereo_on and cable_available
        direct = paths.direct and cable_available
        sending = shared or stereo_on or direct
        playing = bool(paths.local or paths.other or direct)
        devices = devices or {}

        def device(name):
            return devices.get(name) or Output(name, name, "", default=name == default_output)

        # ---- stations' positions
        mic_x, input_x, tune_x, split_x = X(.015), X(.16), X(.31), X(.42)
        hub_x, lane_x, listen_x = X(.6), X(.8), X(.975)
        chrome_x, boost_x = X(.015), X(.2)
        cable_x, recv_x = X(.6), X(.8)

        # ---- the voice line
        opened = (voice_on or mic_open) and not missing_mic
        tuning = voice_on and tuned
        self.segments.append(Segment([(mic_x, yV), (input_x, yV)], VOICE, voice_on, "mic"))
        if voice_on and not tuned:
            # The switch still controls tuning while the signal bypasses the station.
            offset = 20 * z
            self.segments.append(Segment(
                [(input_x, yV), (tune_x - 2 * offset, yV),
                 (tune_x - offset, yV - offset), (tune_x + offset, yV - offset),
                 (tune_x + 2 * offset, yV), (split_x, yV)], VOICE, True, "tune"))
        else:
            self.segments.append(Segment([(input_x, yV), (tune_x, yV)], VOICE, voice_on, "tune"))
            self.segments.append(Segment([(tune_x, yV), (split_x, yV)], VOICE, voice_on))
        maximum = db_label(peak_db).removesuffix(" dBFS")
        self.stations.append(Station(
            "mic", mic_x, yV, "마이크",
            f"최대 {maximum}" if opened else "보정 전", opened, VOICE,
            value=(db_label(input_db) if opened else "분리됨" if missing_mic else "꺼짐"),
            peak=voice_peak if opened else 0, missing=missing_mic, width=input_x - mic_x - 18 * z))
        self.stations.append(Station(
            "input", input_x, yV, mic or "입력 없음",
            "연결 끊김" if missing_mic else "Windows 입력" if voice_on else "대기",
            voice_on, VOICE, missing=missing_mic or not mic, width=tune_x - input_x - 18 * z))
        self.stations.append(Station(
            "tune", tune_x, yV, "오토튠",
            effect if tuning else "꺼짐 · 통과" if voice_on else "꺼짐", tuning, VOICE,
            transfer=True, bypass=voice_on and not tuned, width=split_x - tune_x + 60 * z))

        # ---- outputs: my voice's device, then one more lane
        second = second_lane(local, paths.other, devices, default_output, partner)
        self.lanes = [local, second] if second else [local] if local else []

        def lane(name, voice):
            out = device(name)
            chrome = name in paths.other or (voice and paths.local)
            lane_state = output_lane(
                out, voice=voice and mic_live, preview=voice and preview and not cable_muted,
                chrome=chrome, muted=voice and local_muted)
            muted, on = lane_state.muted, lane_state.on
            role = ("최종 듣기" if voice and preview else "내 목소리" if voice and mic_live
                    else "Chrome" if chrome and not out.default
                    else "기본 출력" if out.default
                    else "내 목소리" if voice else "마이크 장치" if name == partner else "출력")
            status = "음소거" if muted else "재생 중" if on else "대기"
            return out, on, f"{role} · {status}", lane_state.windows

        rows = [(local, True)] + ([(second, False)] if second else [])
        drawn = [lane(name, voice) if name else None for name, voice in rows]
        through = any(d and d[3] and (d[1] or d[0].name in paths.other) for d in drawn)
        hub_on = through or direct or (paths.local and playing)
        self.default_output = default_output
        lane_ys = [yV, yH]

        # Windows -> lane 0 joins the voice corridor one track below it; final listen two.
        win0_y, listen_y = yV + track, yV + 2 * track
        rise = yH - win0_y
        bend = min(hub_x + rise, lane_x - 40 * z)
        violet_x = max(X(.715), bend + 22 * z)
        violet_x = min(violet_x, lane_x - 30 * z)

        for index, ((_name, voice), d) in enumerate(zip(rows, drawn, strict=False)):
            y = lane_ys[index]
            if d is None:
                self.stations.append(Station("earphones", lane_x, y, "장치 없음", "대기",
                                             missing=True, tracks=3 if preview else 2, width=listen_x - lane_x - 30 * z))
                continue
            out, on, detail, routed = d
            if index == 0:
                pts = [(hub_x, yH), (hub_x + (yH - win0_y), win0_y), (lane_x, win0_y)]
                if hub_x + (yH - win0_y) > lane_x - 30 * z:
                    pts = [(hub_x, yH), (lane_x - (yH - win0_y) - 30 * z, yH),
                           (lane_x - 30 * z, win0_y), (lane_x, win0_y)]
            else:
                pts = [(hub_x, yH), (lane_x, yH)]
            self.segments.append(Segment(pts, CHROME, routed, f"win{index}"))
            missing = voice and missing_output
            # Filled with the line that arrives: my voice green, other apps blue; paper when
            # only the device's meter shows sound (an app the map does not trace).
            arriving = (LISTEN if voice and preview and not cable_muted else
                        VOICE if voice and mic_live and not local_muted
                        else CHROME if routed else TEXT)
            self.stations.append(Station(
                "earphones" if voice else "second", lane_x, y, out.title, detail, on, arriving,
                tracks=(3 if preview else 2) if voice else 1, missing=missing, width=listen_x - lane_x - 42 * z,
                icon=out.listener, peak=out.level if on else 0))
        if local and not missing_output and local_switch:
            on = mic_live and not local_muted
            self.segments.append(Segment([(split_x, yV), (lane_x, yV)], VOICE, on, "local"))

        default_title = device(default_output).title if default_output else ""
        self.stations.append(Station(
            "local", hub_x, yH, "Windows",
            "기본 · " + default_title if default_title else "기본 출력 없음", hub_on, CHROME,
            transfer=True, side="left", width=hub_x - split_x - 40 * z,
            peak=local_peak if through else 0))

        # ---- Chrome and other apps
        chrome_on = playing or stereo_on
        play = [(chrome_x, yC)]
        if paths.booster and playing:
            play.append((boost_x, yC))
        # Keep the browser line clear of the Windows label and the cable below.
        elbow = min(36 * z, (yC - yH) * .45)
        play += [(hub_x - elbow, yC), (hub_x, yC - elbow), (hub_x, yH)]
        self.segments.insert(0, Segment(play, CHROME, playing))
        self.stations.append(Station(
            "browser", chrome_x, yC, "Chrome",
            "재생 중" if playing else "공유 중" if stereo_on else "대기", chrome_on, CHROME,
            peak=max(chrome_peak, paths.peak), width=boost_x - chrome_x - 24 * z, tracks=2))
        if paths.booster and playing:
            self.stations.append(Station("boost", boost_x, yC, paths.booster, "앱별 믹서에서 조절",
                                         True, CHROME, width=X(.38) - boost_x))
        # Sharing leaves Chrome one track below playback, then drops to the virtual mic.
        share_y, fork = yC + track, chrome_x + 64 * z
        # A Windows session routed to CABLE is independent of our share switch.
        if direct:
            self.segments.append(Segment(
                [(hub_x, yH), (hub_x + elbow, yH + elbow),
                 (cable_x + elbow, yS - elbow), (cable_x, yS)],
                CHROME, True, label="직접 재생"))
        self.segments.append(Segment(
            [(chrome_x, share_y), (fork, share_y), (fork + yS - share_y, yS), (cable_x, yS)],
            CHROME, stereo_on, "share", "공유 중" if stereo_on else ""))

        # ---- voice -> virtual mic: down beside the tuner, then 45 degrees into the cable
        reach = cable_x - split_x
        if yS - reach > yV:
            path = [(split_x, yV), (split_x, yS - reach), (cable_x, yS)]
        else:
            path = [(split_x, yV), (cable_x - (yS - yV), yV), (cable_x, yS)]
        self.segments.append(Segment(path, VOICE, shared, "virtual"))

        # ---- the virtual mic and the apps that opened it
        source_name, value = send_level(virtual_db, shared, stereo_on or direct)
        title = "가상 마이크" if cable_available else "VB-CABLE 없음"
        if not cable_available:
            value, source_name = "연결 안 됨", "장치 확인"
        elif cable_muted:
            value, source_name = "음소거", "CABLE Output"
        elif not sending:
            value, source_name = "송출 꺼짐", "CABLE Output"
        cable_on = sending and not cable_muted
        self.stations.append(Station(
            "virtual", cable_x, yS, title, source_name, cable_on, RED if cable_muted else VIRTUAL,
            transfer=True, value=value, peak=cable_peak if cable_on else 0,
            missing=not cable_available, side="below", width=recv_x - cable_x - 60 * z))
        names = paths.receivers
        connected = bool(names) and cable_available
        status = "확인 중" if names is None else "입력 앱 없음"
        if not cable_available:
            status = "장치 없음"
        if connected:
            status = names[0] + (f" 외 {len(names) - 1}개" if len(names) > 1 else "")
        self.segments.append(Segment([(cable_x, yS), (recv_x, yS)], VIRTUAL,
                                     connected and cable_on))
        guide, tone = send_target(virtual_db if cable_on and cable_available else None)
        self.stations.append(Station(
            "receivers", recv_x, yS, "입력을 연 앱", status, connected, VIRTUAL,
            missing=not cable_available, width=listen_x - recv_x,
            extra=[(guide, {"ok": VOICE, "low": theme.AMBER, "high": theme.AMBER}.get(tone, QUIET))]))

        # ---- final listen: the virtual mic's output back to my device
        lift = min(violet_x - cable_x, yS - listen_y - 20 * z)
        if preview:
            self.segments.append(Segment(
                [(cable_x, yS), (cable_x + lift, yS - lift), (violet_x, yS - lift),
                 (violet_x, listen_y), (lane_x, listen_y)],
                FAINT if cable_muted or local_muted else LISTEN, True, "preview"))

        # 운행 중지 only where a running service stops, not on every line behind it.
        breaks = {"mic": True, "local": voice_on, "virtual": voice_on and cable_available,
                  "share": cable_available and not paths.direct, "preview": cable_on}
        for seg in self.segments:
            seg.note = breaks.get(seg.key, False)
        for st in self.stations:
            if st.on:
                self.active.add(st.key)
        blocked = set()
        if not cable_available:
            blocked.update(("virtual", "share", "preview"))
        if missing_mic:
            blocked.update(("mic", "tune", "virtual", "local"))
        self._hits(blocked)

    def _hits(self, blocked):
        z = self.z
        self.nodes, self.edges = {}, []
        stroker = QPainterPathStroker()
        stroker.setWidth(18 * z)
        stroker.setCapStyle(Qt.PenCapStyle.FlatCap)
        for seg in self.segments:
            if seg.key and seg.key not in blocked:
                self.edges.append((seg.key, stroker.createStroke(rounded(seg.points, 16 * z))))
        for st in self.stations:
            if st.missing:
                continue
            r = 15 * z
            box = QRectF(st.x - r, st.y - r, 2 * r, 2 * r + (st.tracks - 1) * 11 * z)
            box = box.united(self._label_box(st))
            self.nodes[st.key] = box

    # --- painting ------------------------------------------------------------------------
    def _fonts(self):
        z = self.z
        if self._font_scale != z:
            self._station_fonts = (theme.font(14 * z, "semibold"), theme.font(12 * z),
                                   theme.font(14 * z, "semibold", True))
            self._font_scale = z
        return self._station_fonts

    def _label_box(self, st):
        z = self.z
        title, small, _ = self._fonts()
        th, sh = QFontMetricsF(title).height(), QFontMetricsF(small).height()
        lines = 2 + (1 if st.value else 0) + len(st.extra)
        height = th + sh * (lines - 1) + 10 * z
        if st.side == "left":
            return QRectF(st.x - 22 * z - st.width, st.y - th - 4 * z, st.width, height)
        if st.side == "below":
            return QRectF(st.x - 14 * z, st.y + 20 * z, st.width, height)
        lift = th + (th if st.value or st.bypass else 0)
        return QRectF(st.x - 8 * z, st.y - 22 * z - lift, st.width, height + 22 * z)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.fillRect(self.rect(), QColor(BG))
        if not self.segments:
            return
        z = self.z
        now = time.monotonic()
        width, casing, radius = 6 * z, 14 * z, 18 * z
        # Suspended service first, running service over it; each line cuts a gap where it
        # crosses an earlier one.
        ordered = ([s for s in self.segments if not s.on] + [s for s in self.segments if s.on])
        for seg in ordered:
            points = seg.points
            hovered = seg.key is not None and seg.key == self.hover
            path = rounded(points, radius)
            inner = trim(points, 16 * z, 16 * z)
            if inner:
                p.setPen(QPen(QColor(BG), casing, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap,
                              Qt.PenJoinStyle.RoundJoin))
                p.drawPath(rounded(inner, radius))
            started = self.started.get(seg.key) if seg.key else None
            if seg.on and started is not None:
                f = min(1.0, (now - started) / DRAW_IN)
                f = 1 - (1 - f) ** 3
                self._suspended(p, path, width, hovered)
                path = rounded(partial(points, f), radius)
            if seg.on:
                color = QColor(seg.color)
                if hovered:
                    color = color.lighter(118)
                p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap,
                              Qt.PenJoinStyle.RoundJoin))
                p.drawPath(path)
            else:
                self._suspended(p, path, width, hovered)
        for seg in self.segments:
            self._direction(p, seg)
        self._segment_words(p)
        for st in self.stations:
            self._station(p, st)
        p.end()

    def _direction(self, p, seg):
        """A chevron in the line, pointing the way the sound travels."""
        if seg.key in self.started or not seg.on:
            return
        z = self.z
        best = max(zip(seg.points, seg.points[1:], strict=False),
                   key=lambda q: abs(q[1][0] - q[0][0]) + abs(q[1][1] - q[0][1]))
        (ax, ay), (bx, by) = best
        length = ((bx - ax) ** 2 + (by - ay) ** 2) ** .5
        if length < 60 * z:
            return
        ux, uy = (bx - ax) / length, (by - ay) / length
        cx, cy = (ax + bx) / 2 + ux * 18 * z, (ay + by) / 2 + uy * 18 * z
        d = 2.6 * z
        p.setPen(round_pen(theme.INK, 1.8 * z))
        p.drawPolyline([QPointF(cx - ux * d - uy * d * 1.3, cy - uy * d + ux * d * 1.3),
                        QPointF(cx + ux * d, cy + uy * d),
                        QPointF(cx - ux * d + uy * d * 1.3, cy - uy * d - ux * d * 1.3)])

    def _suspended(self, p, path, width, hovered):
        p.setPen(QPen(QColor(theme.HOVER if hovered else TRACK), width, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
        dash = QPen(QColor(BG), 1.6 * self.z, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.FlatCap)
        dash.setDashPattern([3, 3])
        p.setPen(dash)
        p.drawPath(path)

    def _segment_words(self, p):
        z = self.z
        _, small, _ = self._fonts()
        p.setFont(small)
        fm = QFontMetricsF(small)
        for seg in self.segments:
            words = seg.label or ("운행 중지" if seg.note and not seg.on else "")
            if not words:
                continue
            x, y, flat = midpoint(seg.points)
            tw = fm.horizontalAdvance(words)
            if flat:
                box = QRectF(x - tw / 2 - 6 * z, y + 9 * z, tw + 12 * z, fm.height())
            else:
                box = QRectF(x + 12 * z, y - fm.height() / 2, tw + 12 * z, fm.height())
            color = seg.color if seg.on else QUIET
            if seg.key == self.hover:
                color = TEXT
            p.setPen(QColor(color))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, words)

    def _station(self, p, st):
        z = self.z
        title_font, small, number = self._fonts()
        ring = IDLE_RING if st.missing or not st.on else TEXT
        fill = QColor(st.color if st.on and not st.missing else BG)
        r = (10 if st.transfer else 7) * z
        if st.tracks > 1:
            span = (st.tracks - 1) * 11 * z
            box = QRectF(st.x - 8 * z, st.y - 8 * z, 16 * z, 16 * z + span)
            p.setPen(QPen(QColor(ring), 3 * z))
            p.setBrush(fill)
            p.drawRoundedRect(box, 8 * z, 8 * z)
        else:
            p.setPen(QPen(QColor(ring), 3 * z))
            p.setBrush(fill)
            p.drawEllipse(QPointF(st.x, st.y), r, r)
            if st.transfer:
                p.setPen(QPen(QColor(BG if st.on and not st.missing else ring), 2.2 * z))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(st.x, st.y), r - 4.5 * z, r - 4.5 * z)
        if st.missing:
            p.setPen(round_pen(IDLE_RING, 2.2 * z))
            d = r * .62
            p.drawLine(QPointF(st.x - d, st.y + d), QPointF(st.x + d, st.y - d))

        # The name, its reading and its meter.
        box = self._label_box(st)
        tf, sf = QFontMetricsF(title_font), QFontMetricsF(small)
        align = Qt.AlignmentFlag.AlignRight if st.side == "left" else Qt.AlignmentFlag.AlignLeft
        x, y = box.left(), box.top()
        if st.side == "above":
            y = st.y - 22 * z - tf.height() - (QFontMetricsF(number).height() if st.value else 0)
        if st.bypass:
            y -= tf.height()
        lines = [(st.title, title_font, TEXT if st.on or not st.missing else RED)]
        if st.value:
            lines.append((st.value, number, st.color if st.on else QUIET))
        for text, font, color in lines:
            p.setFont(font)
            p.setPen(QColor(color))
            fm = QFontMetricsF(font)
            p.drawText(QRectF(x, y, box.width(), fm.height()), align | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(text, Qt.TextElideMode.ElideRight, box.width()))
            y += fm.height()
        if st.side == "above":
            span = (st.tracks - 1) * 11 * z
            y = st.y + (16 if st.transfer else 13) * z + span
        detail_y = y
        p.setFont(small)
        p.setPen(QColor(st.color if st.on and st.side != "above" else QUIET if not st.on else TEXT))
        if st.side == "above":
            p.setPen(QColor(QUIET if not st.on else st.color if st.color != TEXT else TEXT))
        p.drawText(QRectF(x, detail_y, box.width(), sf.height()),
                   align | Qt.AlignmentFlag.AlignVCenter,
                   sf.elidedText(st.detail, Qt.TextElideMode.ElideRight, box.width()))
        y = detail_y + sf.height()
        for text, color in st.extra:
            p.setPen(QColor(color))
            p.drawText(QRectF(x, y, box.width(), sf.height()), align | Qt.AlignmentFlag.AlignVCenter,
                       sf.elidedText(text, Qt.TextElideMode.ElideRight, box.width()))
            y += sf.height()
        if st.peak is not None:
            length = min(84 * z, box.width())
            mx = box.right() - length if st.side == "left" else x
            meter(p, mx, y + 5 * z, length, st.peak, st.color, z)
        if st.icon:
            listener(p, st, z)


def round_pen(color, width):
    return QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin)


def meter(p, x, y, length, peak, color, z):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(TRACK))
    p.drawRoundedRect(QRectF(x, y, length, 3 * z), 1.5 * z, 1.5 * z)
    if peak > 0:
        p.setBrush(QColor(RED if peak > .9 else color))
        p.drawRoundedRect(QRectF(x, y, length * min(1, peak ** .5), 3 * z), 1.5 * z, 1.5 * z)


def listener(p, st, z):
    """What the device is listened through, past the end of the line: a small pictogram."""
    x = st.x + st.width + 26 * z
    y = st.y + (st.tracks - 1) * 11 * z / 2
    color = QColor(TEXT if st.on else IDLE_RING)
    p.setPen(round_pen(color, 1.8 * z))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if st.icon in ("스피커", "모니터", "디지털", "라인 출력", "출력"):
        body = QPainterPath()
        body.moveTo(x - 8 * z, y - 3 * z)
        body.lineTo(x - 4 * z, y - 3 * z)
        body.lineTo(x + 1 * z, y - 8 * z)
        body.lineTo(x + 1 * z, y + 8 * z)
        body.lineTo(x - 4 * z, y + 3 * z)
        body.lineTo(x - 8 * z, y + 3 * z)
        body.closeSubpath()
        p.drawPath(body)
        for k in (1, 2):
            p.drawArc(QRectF(x - 3 * z * k, y - 4 * z * k, 8 * z * k, 8 * z * k),
                      -45 * 16, 90 * 16)
    else:
        p.drawArc(QRectF(x - 9 * z, y - 9 * z, 18 * z, 18 * z), 0, 180 * 16)
        for sign in (-1, 1):
            p.drawRoundedRect(QRectF(x + sign * 9 * z - (4 * z if sign > 0 else 0), y - 1 * z,
                                     4 * z, 8 * z), 1.5 * z, 1.5 * z)
    p.setFont(theme.font(12 * z))
    p.setPen(color if st.on else QColor(QUIET))
    p.drawText(QRectF(x - 30 * z, y + 12 * z, 60 * z, 18 * z), Qt.AlignmentFlag.AlignCenter, st.icon)
