"""Validate and ship the same application directory as the desktop installer."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def package(root: Path) -> Path:
    app = root / "dist/AudioTower"
    runtime = app / "_internal"
    files = sorted(path for path in runtime.rglob("*") if path.is_file())
    if any("asio" in path.name.lower() and path.suffix.lower() == ".dll" for path in files):
        raise RuntimeError("ASIO DLL found in release")
    executable = app / "AudioTower.exe"
    required = ("_sounddevice_data/portaudio-binaries/libportaudio64bit.dll",
                "tune/ta_tune.dll", "audio/VolumeBooster.ConsoleHost.exe",
                "PySide6/plugins/platforms/qwindows.dll", "PySide6/Qt6Widgets.dll",
                "assets/audio-tower.ico", "assets/fonts/Pretendard-Regular.otf")
    for path in [executable, *(runtime / name for name in required)]:
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"Missing release file: {path}")
    documents = [root / "LICENSE", root / "THIRD_PARTY_NOTICES.md"]
    documents.extend(sorted((root / "licenses").glob("*.txt")))
    for document in documents:
        name = document.relative_to(root)
        bundled = runtime / name
        if not bundled.is_file() or bundled.read_bytes() != document.read_bytes():
            raise RuntimeError(f"Missing or outdated notice: {name}")
    destination = root / "dist/AudioTower-windows.zip"
    temporary = destination.with_suffix(".zip.part")
    with ZipFile(temporary, "w", ZIP_DEFLATED) as bundle:
        for path in [executable, *files]:
            bundle.write(path, path.relative_to(app).as_posix())
        for document in documents:
            bundle.write(document, document.relative_to(root).as_posix())
        bundle.write(root / "scripts/install-shortcut.ps1", "install-shortcut.ps1")
    with ZipFile(temporary) as bundle:
        bad = bundle.testzip()
        if bad:
            raise RuntimeError(f"Corrupt release entry: {bad}")
    temporary.replace(destination)
    return destination


if __name__ == "__main__":
    print("Verified notices and non-ASIO PortAudio. Release:", package(Path(__file__).resolve().parents[1]))
