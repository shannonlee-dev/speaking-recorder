"""Saved takes on disk: list them, and tell which were processed after recording.

A processed take keeps its untouched original in a hidden ``.raw`` folder beside it,
with a small JSON record of what was applied.
"""

from __future__ import annotations

import json
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

RAW_FOLDER = ".raw"


@dataclass(frozen=True)
class Recording:
    path: Path
    date: str
    seconds: float
    size: int
    modified: float = 0


def scan_recordings(folder: Path) -> list[Recording]:
    """Every readable WAV under ``folder``, newest first; hidden folders are skipped."""
    records = []
    if not folder.exists():
        return records
    for path in folder.rglob("*"):
        if path.suffix.lower() != ".wav" or not path.is_file():
            continue
        if any(part.startswith(".") for part in path.relative_to(folder).parts[:-1]):
            continue  # e.g. the .raw originals kept under tuned takes
        try:
            stat = path.stat()
            with wave.open(str(path), "rb") as audio:
                seconds = audio.getnframes() / audio.getframerate()
            date = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d")
            records.append(Recording(path, date, seconds, stat.st_size, stat.st_mtime))
        except (OSError, EOFError, wave.Error, ZeroDivisionError):
            continue
    return sorted(records, key=lambda item: (item.modified, item.path.name), reverse=True)


def raw_original(path: Path) -> Path:
    """Where a processed take keeps its untouched original."""
    return path.parent / RAW_FOLDER / path.name


def record_path(path: Path) -> Path:
    """The JSON record of what was applied to a take."""
    return path.parent / RAW_FOLDER / (path.stem + ".json")


def take_processing(path: Path) -> str | None:
    """"tune" (tuned), "gate" (gated only, by the removed noise gate) or None (untouched
    original). A kept original without a readable record is a take from before the record:
    "tune"."""
    if not raw_original(path).exists():
        return None
    try:
        record = json.loads(record_path(path).read_text(encoding="utf-8"))
        if not record.get("tune") and record.get("gate"):
            return "gate"
    except (OSError, ValueError, AttributeError):
        pass
    return "tune"
