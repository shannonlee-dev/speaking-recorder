"""Qt widgets that answer the Tk calls RecorderApp already makes.

The controller predates Qt and speaks Tk: ``root.after``, ``combo.current()``,
``button.configure(state="disabled")``, ``var.set(text)``. These thin wrappers keep that
vocabulary so the same controller drives the night-map UI without a rewrite.
"""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QMainWindow,
    QPushButton,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QWidget,
)

from .theme import polish

# Windows virtual-key codes the controller reads (event.keycode) for Ctrl shortcuts, so they
# work while the Korean IME is composing.
_VK = {Qt.Key.Key_R: 82, Qt.Key.Key_S: 83, Qt.Key.Key_P: 80, Qt.Key.Key_O: 79,
       Qt.Key.Key_T: 84, Qt.Key.Key_Y: 89, Qt.Key.Key_U: 85, Qt.Key.Key_I: 73}


def dark_frame(window: QWidget) -> None:
    """Paint the Windows title bar in the night-map ground instead of a white band."""
    import sys
    if sys.platform != "win32":
        return
    import ctypes

    hwnd = ctypes.c_void_p(int(window.winId()))
    dwm = ctypes.windll.dwmapi
    on = ctypes.c_int(1)
    dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)  # DWMWA_USE_IMMERSIVE_DARK_MODE
    ground = ctypes.c_uint(0x001C1816)  # COLORREF 0x00BBGGRR of #16181c
    dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ground), 4)  # DWMWA_CAPTION_COLOR (Win 11)


class Root(QMainWindow):
    """The main window, with the handful of Tk root methods the controller calls."""

    def __init__(self):
        super().__init__()
        self._timers: dict[int, QTimer] = {}
        self._next = 0
        self._close = None
        self._control = None
        self._destroyed = False
        self._closing = []
        self.setObjectName("Root")
        QApplication.instance().installEventFilter(self)

    # --- timers -------------------------------------------------------------------------
    def after(self, ms, callback):
        self._next += 1
        ident = self._next
        timer = QTimer(self)
        timer.setSingleShot(True)

        def fire():
            self._timers.pop(ident, None)
            timer.deleteLater()
            callback()

        timer.timeout.connect(fire)
        self._timers[ident] = timer
        timer.start(max(0, int(ms)))
        return ident

    def after_cancel(self, ident):
        timer = self._timers.pop(ident, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    # --- window -------------------------------------------------------------------------
    def protocol(self, name, callback):
        if name == "WM_DELETE_WINDOW":
            self._close = callback

    def title(self, text=None):
        if text is None:
            return self.windowTitle()
        self.setWindowTitle(text)
        return None

    def on_destroy(self, callback):
        """Run callback once when the window goes away (Tk's <Destroy> on the root)."""
        self._closing.append(callback)

    def closeEvent(self, event):
        if self._close is not None and not self._destroyed:
            event.ignore()
            self._close()
            return
        event.accept()

    def destroy(self):
        if self._destroyed:
            return
        self._destroyed = True
        for timer in self._timers.values():
            timer.stop()
        self._timers.clear()
        for callback in self._closing:
            try:
                callback()
            except Exception:
                pass
        QApplication.instance().removeEventFilter(self)
        self.close()
        self.deleteLater()

    def grab_current(self):
        """A modal dialog is open (Tk's grab): shortcuts must not reach the window behind."""
        return QApplication.activeModalWidget()

    # --- keys ---------------------------------------------------------------------------
    def bind(self, sequence, callback, add=None):
        if sequence == "<Control-KeyPress>":
            self._control = callback
            return
        keys = {"<F5>": "F5", "<F1>": "F1", "<Escape>": "Escape",
                "<Control-Shift-X>": "Ctrl+Shift+X"}
        if sequence in keys:
            shortcut = QShortcut(QKeySequence(keys[sequence]), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(lambda: callback(SimpleNamespace(widget=self)))

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow()
                and not obj.property("darkFrame")):
            obj.setProperty("darkFrame", True)
            try:
                dark_frame(obj)
            except (OSError, AttributeError):
                pass  # older Windows: the system frame stays
        if (event.type() == QEvent.Type.KeyPress and self._control is not None
                and isinstance(obj, QWidget) and obj.window() is self and not event.isAutoRepeat()):
            mods = event.modifiers()
            if mods & Qt.KeyboardModifier.ControlModifier and not mods & (
                    Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier):
                # The Korean IME can hide the letter; the virtual key survives it.
                code = event.nativeVirtualKey() or _VK.get(event.key(), 0)
                if code in _VK.values():
                    text = chr(code).lower()
                    if self._control(SimpleNamespace(keycode=code, state=0, keysym=text)) == "break":
                        return True
        return False


class Var(QObject):
    """StringVar / BooleanVar / IntVar: get, set and a change signal for the widgets showing it."""

    changed = Signal(object)

    def __init__(self, value=""):
        super().__init__()
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        if value != self._value:
            self._value = value
            self.changed.emit(value)


class Action:
    """A command with Tk's button surface (configure/cget/invoke) and any number of Qt
    buttons showing it: the studio's record button and the dock's record pill stay in step."""

    def __init__(self, command, text=""):
        self.command = command
        self.state = "normal"
        self.text = text
        self.buttons: list[QPushButton] = []
        self.listeners = []

    def attach(self, button: QPushButton):
        self.buttons.append(button)
        button.clicked.connect(lambda: self.invoke())
        button.setEnabled(self.state != "disabled")
        return button

    def configure(self, state=None, text=None, **_options):
        if state is not None and state != self.state:
            self.state = state
            for button in self.buttons:
                button.setEnabled(state != "disabled")
        if text is not None and text != self.text:
            self.text = text
            for button in self.buttons:
                button.setText(text)
        for listener in self.listeners:
            listener(self)

    config = configure

    def cget(self, option):
        return self.state if option == "state" else self.text

    def __getitem__(self, option):
        return self.cget(option)

    def invoke(self):
        if self.state != "disabled":
            return self.command()
        return None


class Combo(QComboBox):
    """ttk.Combobox calls: current(i), get(), set(text), ["values"], configure(state=...),
    bind("<<ComboboxSelected>>"). Choosing in the list runs the bound handlers; current()
    and set() from code do not, as in Tk."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._handlers = []
        self._quiet = False
        self._state = "readonly"
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.activated.connect(self._chosen)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event):
        """Long device names lose their middle, not their end: "Main Left/Ri…Start)"."""
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                            QStyle.SubControl.SC_ComboBoxEditField, self)
        option.currentText = self.fontMetrics().elidedText(
            option.currentText, Qt.TextElideMode.ElideMiddle, max(0, field.width() - 4))
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)

    def _chosen(self, _index):
        for handler in list(self._handlers):
            handler(SimpleNamespace(widget=self))

    def bind(self, sequence, handler, add=None):
        if sequence == "<<ComboboxSelected>>":
            self._handlers.append(handler)

    def event_generate(self, sequence):
        if sequence == "<<ComboboxSelected>>":
            self._chosen(self.currentIndex())

    def current(self, index=None):
        if index is None:
            return self.currentIndex()
        self.setCurrentIndex(int(index))
        return None

    def get(self):
        return self.currentText() if self.currentIndex() >= 0 else self._loose

    _loose = ""

    def set(self, text):
        index = self.findText(text)
        self._loose = "" if index >= 0 else text
        self.setCurrentIndex(index)

    def values(self):
        return [self.itemText(i) for i in range(self.count())]

    def set_values(self, values):
        values = list(values)
        if values == self.values():
            return
        keep = self.currentText()
        self.blockSignals(True)
        self.clear()
        self.addItems(values)
        self.setCurrentIndex(values.index(keep) if keep in values else -1)
        self.blockSignals(False)

    def __getitem__(self, option):
        if option == "values":
            return tuple(self.values())
        if option == "state":
            return self._state
        raise KeyError(option)

    def __setitem__(self, option, value):
        self.configure(**{option: value})

    def configure(self, state=None, values=None, **_options):
        if values is not None:
            self.set_values(values)
        if state is not None:
            self._state = state
            self.setEnabled(state != "disabled")

    config = configure

    def cget(self, option):
        return self[option]


def pill(text, action=None, role=None, on=False, parent=None, **props) -> QPushButton:
    """The app's one button shape. role picks the line colour it fills with when on."""
    button = QPushButton(text, parent)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    # Tab reaches it; a mouse click does not leave a focus ring behind.
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if action is not None:
        button.clicked.connect(lambda: action())
    polish(button, on=on, **({"role": role} if role else {}), **props)
    return button


def set_on(button: QPushButton, on: bool, enabled: bool = True, role: str | None = None):
    """Light a pill in its line colour (or clear it) and enable it; restyle only on change."""
    want = "true" if on else "false"
    if button.property("on") != want or (role and button.property("role") != role):
        polish(button, on=on, **({"role": role} if role else {}))
    if button.isEnabled() != enabled:
        button.setEnabled(enabled)
