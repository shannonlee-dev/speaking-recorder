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
    from PySide6.QtWidgets import QApplication

    from speaking_recorder.config import APP_NAME
    from speaking_recorder.qtui import theme
    from speaking_recorder.qtui.dialogs import notice
    from speaking_recorder.qtui.kit import Root
    from speaking_recorder.ui.controller import RecorderApp

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    theme.apply(app)
    root = Root()
    try:
        import sounddevice as sd
        RecorderApp(root, sd)
    except Exception as exc:
        notice(None, APP_NAME, f"앱을 시작할 수 없습니다.\n{exc}", "error")
        root.destroy()
        return 1

    root.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
