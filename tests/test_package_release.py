import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts import package_release


class ReleaseTests(unittest.TestCase):
    def test_folder_bundle_keeps_runtime_and_rejects_broken_releases(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = root / "dist/AudioTower"
            runtime = app / "_internal"
            for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "licenses/vendor.txt"):
                for base in (root, runtime):
                    (base / name).parent.mkdir(parents=True, exist_ok=True)
                    (base / name).write_bytes(b"notice")
            for name in ("tune/ta_tune.dll", "audio/VolumeBooster.ConsoleHost.exe",
                         "PySide6/plugins/platforms/qwindows.dll", "PySide6/Qt6Widgets.dll",
                         "assets/audio-tower.ico", "assets/fonts/Pretendard-Regular.otf",
                         "_sounddevice_data/portaudio-binaries/libportaudio64bit.dll"):
                (runtime / name).parent.mkdir(parents=True, exist_ok=True)
                (runtime / name).write_bytes(b"data")
            (app / "AudioTower.exe").write_bytes(b"exe")
            (root / "scripts").mkdir()
            (root / "scripts/install-shortcut.ps1").write_bytes(b"installer")
            with ZipFile(package_release.package(root)) as bundle:
                self.assertEqual(bundle.read("AudioTower.exe"), b"exe")
                self.assertEqual(bundle.read("_internal/tune/ta_tune.dll"), b"data")
                self.assertEqual(bundle.read("licenses/vendor.txt"), b"notice")
                self.assertIn("install-shortcut.ps1", bundle.namelist())
            asio = runtime / "portaudio_asio.dll"
            asio.touch()
            with self.assertRaisesRegex(RuntimeError, "ASIO"):
                package_release.package(root)
            asio.unlink()
            (runtime / "LICENSE").write_bytes(b"old")
            with self.assertRaisesRegex(RuntimeError, "LICENSE"):
                package_release.package(root)
            (runtime / "LICENSE").write_bytes(b"notice")
            (runtime / "tune/ta_tune.dll").unlink()
            with self.assertRaisesRegex(RuntimeError, "ta_tune"):
                package_release.package(root)
