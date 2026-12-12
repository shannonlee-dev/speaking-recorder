"""Windows endpoint list and its hit targets."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QWidget

from ..core.routes import device_title
from . import theme
from .metro import meter
from .theme import CHROME, QUIET, RED, TEXT, VOICE


class Stations(QWidget):
    """Every Windows input and output as a station row: name, role, volume and level."""

    ROW = 46

    def __init__(self, on_click):
        super().__init__()
        self.rows = []
        self._snapshot = None
        self.hits = []
        self.on_click = on_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.hover = None

    def set_rows(self, rows):
        # The COM adapter updates rows in place. Snapshot displayed values and
        # identity so reconnecting an identical device also replaces click targets.
        snapshot = tuple((id(r), r.name, r.capture, r.default, r.comms, r.percent,
                          r.muted, r.level, device_title(r)) for r in rows)
        if snapshot == self._snapshot:
            return
        self._snapshot = snapshot
        self.hits.clear()
        self.rows = list(rows)
        groups = sum(1 for capture in (True, False) if any(r.capture == capture for r in rows))
        self.setMinimumHeight(max(80, len(self.rows) * self.ROW + groups * 40 + 8))
        self.update()

    def mousePressEvent(self, event):
        y = event.position().y()
        row = next((r for low, high, r in self.hits if low <= y < high), None)
        if row is not None:
            self.on_click(row)

    def mouseMoveEvent(self, event):
        y = event.position().y()
        hover = next((i for i, (low, high, _) in enumerate(self.hits) if low <= y < high), None)
        if hover != self.hover:
            self.hover = hover
            self.update()

    def leaveEvent(self, _event):
        self.hover = None
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        name_font, small = theme.font(13, "medium"), theme.font(12)
        number = theme.font(12, tabular=True)
        head = theme.font(12, "semibold")
        nf, sf = QFontMetricsF(name_font), QFontMetricsF(small)
        self.hits = []
        y = 4.0
        if not self.rows:
            p.setFont(small)
            p.setPen(QColor(QUIET))
            p.drawText(QRectF(0, y, w, 24), Qt.AlignmentFlag.AlignLeft, "장치 정보를 읽을 수 없습니다.")
            p.end()
            return
        for capture, title, color in ((True, "입력", VOICE), (False, "출력", CHROME)):
            group = sorted((d for d in self.rows if d.capture == capture),
                           key=lambda d: (not d.default, not d.comms, d.name))
            if not group:
                continue
            y += 10
            p.setFont(head)
            p.setPen(QColor(color))
            p.drawText(QRectF(0, y, w, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       f"{title}  {len(group)}")
            y += 26
            for row in group:
                top = y
                if self.hover == len(self.hits):
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(theme.RAISED))
                    p.drawRoundedRect(QRectF(-6, top - 4, w + 12, self.ROW - 2), 8, 8)
                role = " · ".join(r for r, on in (("기본", row.default), ("통신", row.comms)) if on)
                value = "음소거" if row.muted else ("—" if row.percent is None else f"{row.percent}%")
                p.setFont(number)
                vw = QFontMetricsF(number).horizontalAdvance(value)
                p.setPen(QColor(RED if row.muted else QUIET))
                p.drawText(QRectF(w - vw, y, vw, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, value)
                rw = sf.horizontalAdvance(role) + (10 if role else 0)
                p.setFont(small)
                p.setPen(QColor(color))
                p.drawText(QRectF(w - vw - 12 - rw, y, rw, 20),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, role)
                p.setFont(name_font)
                p.setPen(QColor(TEXT))
                room = w - vw - rw - 22
                p.drawText(QRectF(0, y, room, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           nf.elidedText(device_title(row),
                                         Qt.TextElideMode.ElideRight, room))
                meter(p, 0, y + 26, w, row.level, color, 1.0)
                y += self.ROW
                self.hits.append((top - 4, y - 4, row))
        p.end()
