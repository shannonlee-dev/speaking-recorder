"""Start the app: python -m speaking_recorder (also the EXE's entry script).

Imports are absolute because PyInstaller runs this file as a plain script.
"""

import sys


def main() -> int:
    if sys.platform != "win32":
        print("Windows 10/11 전용 앱입니다. Windows Python에서 python -m speaking_recorder로 실행하세요.")
        return 1
    from speaking_recorder.windows import enable_dpi_awareness

    enable_dpi_awareness()
    import tkinter as tk
    from tkinter import messagebox

    from speaking_recorder.config import APP_NAME
    from speaking_recorder.ui.controller import RecorderApp
    from speaking_recorder.ui.launcher import ModeLauncher

    root = tk.Tk()
    root.withdraw()
    try:
        import sounddevice as sd
    except Exception as exc:
        messagebox.showerror(APP_NAME, f"앱을 시작할 수 없습니다.\n{exc}", parent=root)
        root.destroy()
        return 1

    def open_mode(mode):
        try:
            RecorderApp(root, sd, mode)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"앱을 시작할 수 없습니다.\n{exc}", parent=root)
            root.destroy()

    ModeLauncher(root, open_mode)
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
