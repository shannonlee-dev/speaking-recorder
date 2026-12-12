"""Bind sharing to one visible Chrome browser process, never the system mix."""

import ctypes as c
from ctypes import wintypes as w
from pathlib import PureWindowsPath

from .tune.native import LoopbackCapture

user = c.WinDLL("user32")
kernel = c.WinDLL("kernel32")
kernel.OpenProcess.restype = w.HANDLE
kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
user.IsWindowVisible.argtypes = [w.HWND]
user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
WindowProc = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


def chrome_window():
    """Keep the handle until stop, so an exited PID cannot silently be reused."""
    found = []

    @WindowProc
    def visit(hwnd, _):
        name = c.create_unicode_buffer(128)
        if not user.IsWindowVisible(hwnd) or not user.GetClassNameW(hwnd, name, len(name)):
            return True
        if name.value != "Chrome_WidgetWin_1":
            return True
        pid = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(pid))
        handle = kernel.OpenProcess(0x100000 | 0x1000, False, pid)  # synchronize, query limited
        if handle:
            path = c.create_unicode_buffer(32768)
            size = w.DWORD(len(path))
            if (kernel.QueryFullProcessImageNameW(handle, 0, path, c.byref(size))
                    and PureWindowsPath(path.value).name.casefold() == "chrome.exe"):
                found.append((pid.value, handle))
                return False
            kernel.CloseHandle(handle)
        return True

    user.EnumWindows(visit, 0)
    if not found:
        raise OSError("Chrome 창을 먼저 열고 다시 켜 주세요.")
    return found[0]


class ChromeCapture(LoopbackCapture):
    handle = None

    def start(self):
        pid, self.handle = chrome_window()
        try:
            self.start_process(pid)
        except Exception:
            kernel.CloseHandle(self.handle)
            self.handle = None
            raise

    def alive(self):
        return (self.handle is not None and kernel.WaitForSingleObject(self.handle, 0) == 258
                and super().alive())

    def stop(self):
        super().stop()
        if self.handle is not None:
            kernel.CloseHandle(self.handle)
            self.handle = None

