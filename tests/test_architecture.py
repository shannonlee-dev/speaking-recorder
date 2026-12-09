"""Keep the recording core headless: no GUI, Windows APIs or audio driver imports."""

import subprocess
import sys
import unittest
from pathlib import Path


class ArchitectureTests(unittest.TestCase):
    def test_core_imports_without_gui_windows_or_audio_driver(self):
        code = """
import importlib.abc
import sys

class BlockDesktopImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'tkinter', 'winsound', 'winreg', 'sounddevice'}:
            raise AssertionError('Core imported desktop dependency: ' + fullname)
        if fullname in {'speaking_recorder.windows', 'speaking_recorder.ui'}:
            raise AssertionError('Core imported application layer: ' + fullname)

sys.meta_path.insert(0, BlockDesktopImports())
from speaking_recorder import config, tune
from speaking_recorder.core import devices, mix, monitor, recorder, takes, wav
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
