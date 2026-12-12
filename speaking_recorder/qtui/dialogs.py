"""Notices and questions on the night map: one panel, a coloured rule for the kind, pill answers."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme
from .kit import pill
from .theme import polish

TONES = {"info": theme.CHROME, "warning": theme.AMBER, "error": theme.RED, "question": theme.TEXT}


def _host(parent):
    while parent is not None and not isinstance(parent, QWidget):
        parent = getattr(parent, "window", None) or getattr(parent, "root", None)
    return parent


class Sheet(QDialog):
    """A modal panel: a short rule in the line colour, the title, the message, the buttons."""

    def __init__(self, parent, title, message, kind):
        super().__init__(_host(parent))
        self.setWindowTitle(title)
        self.setModal(True)
        self.setObjectName("Sheet")
        self.setStyleSheet(f"QDialog#Sheet {{ background: {theme.PANEL}; }}")
        self.answer = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 22)
        outer.setSpacing(0)
        rule = QFrame()
        rule.setFixedSize(36, 4)
        rule.setStyleSheet(f"background: {TONES[kind]}; border-radius: 2px;")
        outer.addWidget(rule)
        outer.addSpacing(14)
        heading = QLabel(title)
        polish(heading, kind="title")
        heading.setWordWrap(True)
        outer.addWidget(heading)
        outer.addSpacing(8)
        body = QLabel(message)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setMinimumWidth(380)
        body.setMaximumWidth(520)
        polish(body, tone="quiet")
        outer.addWidget(body)
        outer.addSpacing(22)
        self.row = QHBoxLayout()
        self.row.setSpacing(8)
        self.row.addStretch(1)
        outer.addLayout(self.row)

    def add(self, text, answer, primary=False):
        button = pill(text, lambda: self._done(answer), role="paper", on=primary)
        self.row.addWidget(button)
        if primary:
            button.setDefault(True)
            button.setFocus()
        return button

    def _done(self, answer):
        self.answer = answer
        self.accept()


def notice(parent, title, message, kind="info"):
    sheet = Sheet(parent, title, message, kind)
    sheet.add("확인", "ok", primary=True)
    sheet.exec()
    return "ok"


def ask(parent, title, message, cancel=False):
    """Yes/No (and Cancel): True, False, or None for Cancel and the window's close box."""
    sheet = Sheet(parent, title, message, "question")
    if cancel:
        sheet.add("취소", None)
    sheet.add("아니요", False)
    sheet.add("예", True, primary=True)
    sheet.exec()
    return sheet.answer if (sheet.answer is not None or cancel) else False
