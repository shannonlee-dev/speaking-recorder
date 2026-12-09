"""App identity, the two recording modes and their saved settings."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "Speaking Recorder"


@dataclass(frozen=True)
class Mode:
    """English and Song share one recorder but keep separate folders and settings."""

    label: str
    folder_name: str
    settings_name: str


ENGLISH = Mode("English", "Speaking_Recordings", "settings.json")
SONG = Mode("Song", "Song_Recordings", "song-settings.json")


def load_settings(path: Path) -> tuple[Path | None, str | None]:
    """The saved recording folder (None = default) and a warning when the file is bad."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "save_folder" not in data:
            return None, None  # only other keys saved: the default folder
        value = data["save_folder"]
        if not isinstance(value, str) or not value or not Path(value).is_absolute():
            raise ValueError("저장 위치가 올바른 절대 경로가 아닙니다.")
        return Path(value), None
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return None, f"설정을 읽을 수 없어 기본 저장 위치를 사용합니다.\n{exc}"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix="settings-",
            suffix=".tmp",
            delete=False,
        ) as file:
            temp_path = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_mix(path: Path) -> bool:
    """Song's 믹스 switch (VER3's mixing and reverb on VER1/VER2/SELF); on when missing."""
    return _read(path).get("mix", True) is not False


def save_mix(path: Path, on: bool) -> None:
    _write(path, {**_read(path), "mix": bool(on)})


def save_settings(path: Path, folder: Path) -> None:
    """Save the recording folder, keeping the file's other settings."""
    _write(path, {**_read(path), "save_folder": str(folder)})
