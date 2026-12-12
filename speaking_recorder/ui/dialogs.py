"""Message boxes and file pickers for whichever toolkit is running.

The controller and studio call ``messagebox.showerror(...)`` as they always have. Under the
Qt app these open the night-map dialogs; elsewhere (the Tk test harness) they go to
tkinter, looked up at call time so tests can patch ``tkinter.messagebox.*``.
"""

from __future__ import annotations

import sys


def _qt(parent=None) -> bool:
    """Qt when the parent is a Qt widget, or with no parent while a QApplication runs."""
    if "PySide6.QtWidgets" not in sys.modules:
        return False
    from PySide6.QtWidgets import QApplication, QWidget

    if parent is not None:
        return isinstance(parent, QWidget)
    return QApplication.instance() is not None


def _tk(module: str):
    import importlib

    return importlib.import_module(f"tkinter.{module}")


class _MessageBox:
    def showinfo(self, title, message, parent=None, **_):
        if _qt(parent):
            from ..qtui.dialogs import notice
            return notice(parent, title, message, "info")
        return _tk("messagebox").showinfo(title, message, parent=parent)

    def showwarning(self, title, message, parent=None, **_):
        if _qt(parent):
            from ..qtui.dialogs import notice
            return notice(parent, title, message, "warning")
        return _tk("messagebox").showwarning(title, message, parent=parent)

    def showerror(self, title, message, parent=None, **_):
        if _qt(parent):
            from ..qtui.dialogs import notice
            return notice(parent, title, message, "error")
        return _tk("messagebox").showerror(title, message, parent=parent)

    def askyesno(self, title, message, parent=None, **_):
        if _qt(parent):
            from ..qtui.dialogs import ask
            return ask(parent, title, message, cancel=False)
        return _tk("messagebox").askyesno(title, message, parent=parent)

    def askyesnocancel(self, title, message, parent=None, **_):
        if _qt(parent):
            from ..qtui.dialogs import ask
            return ask(parent, title, message, cancel=True)
        return _tk("messagebox").askyesnocancel(title, message, parent=parent)


class _FileDialog:
    def askdirectory(self, parent=None, title="", initialdir=None, **options):
        if _qt(parent):
            from PySide6.QtWidgets import QFileDialog
            return QFileDialog.getExistingDirectory(parent, title, str(initialdir or "")) or ""
        return _tk("filedialog").askdirectory(parent=parent, title=title, initialdir=initialdir,
                                              **options)

    def asksaveasfilename(self, parent=None, title="", initialdir=None, initialfile="",
                          defaultextension="", filetypes=(), **options):
        if _qt(parent):
            from pathlib import Path

            from PySide6.QtWidgets import QFileDialog
            start = str(Path(initialdir or "") / initialfile) if initialdir else initialfile
            filters = ";;".join(f"{label} ({pattern})" for label, pattern in filetypes)
            chosen, _ = QFileDialog.getSaveFileName(parent, title, start, filters)
            if chosen and defaultextension and not Path(chosen).suffix:
                chosen += defaultextension
            return chosen or ""
        return _tk("filedialog").asksaveasfilename(
            parent=parent, title=title, initialdir=initialdir, initialfile=initialfile,
            defaultextension=defaultextension, filetypes=filetypes, **options)


messagebox = _MessageBox()
filedialog = _FileDialog()
