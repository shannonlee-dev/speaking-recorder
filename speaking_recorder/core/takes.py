"""Saved takes on disk: list them, and find the files that belong to each.

A processed take keeps its untouched original in a hidden ``.raw`` folder beside it,
with a small JSON record of what was applied. A Song take recorded with the MR playing
keeps that backing track in a hidden ``.mr`` folder, with a JSON mix record (where the
voice starts on the MR, and the mixer's settings).
"""

from __future__ import annotations

import json
import os
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from stat import S_ISREG

RAW_FOLDER = ".raw"
MR_FOLDER = ".mr"


@dataclass(frozen=True)
class Recording:
    path: Path
    date: str
    seconds: float
    size: int
    modified: float = 0


def scan_recordings(folder: Path, cancel=None) -> list[Recording]:
    """Every readable WAV under ``folder``, newest first; hidden folders are skipped."""
    records = []
    for parent, dirs, files in os.walk(folder):
        if cancel is not None and cancel.is_set():
            return []
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        for name in files:
            if not name.lower().endswith(".wav"):
                continue
            if cancel is not None and cancel.is_set():
                return []
            path = Path(parent) / name
            try:
                stat = path.stat()
                if not S_ISREG(stat.st_mode):
                    continue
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
    """"tune" (tuned), "mix" (SELF with the mix: not tuned), "gate" (gated only, by the
    removed noise gate) or None (untouched original). A kept original without a readable
    record is a take from before the record: "tune"."""
    if not raw_original(path).exists():
        return None
    try:
        record = json.loads(record_path(path).read_text(encoding="utf-8"))
        if not record.get("tune") and record.get("gate"):
            return "gate"
        if not record.get("tune") and record.get("mix"):
            return "mix"
    except (OSError, ValueError, AttributeError):
        pass
    return "tune"


def backing_track(path: Path) -> Path:
    """Where a take keeps the MR recorded with it (48 kHz stereo WAV)."""
    return path.parent / MR_FOLDER / path.name


def mix_record(path: Path) -> Path:
    """The JSON record of how a take lines up with its MR, and how it is mixed."""
    return path.parent / MR_FOLDER / (path.stem + ".json")


def has_backing(path: Path) -> bool:
    """A finished MR: the recorder writes the record last, so a take cut short by a crash
    has none and plays as a plain take."""
    return backing_track(path).is_file() and mix_record(path).is_file()


def read_mix_record(path: Path) -> dict:
    """The take's mix record; {} when there is none or it cannot be read."""
    try:
        record = json.loads(mix_record(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def write_mix_record(path: Path, record: dict) -> None:
    """Replace the take's mix record atomically."""
    target = mix_record(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, target)


def companions(path: Path) -> list[Path]:
    """The hidden files that belong to a take and go wherever it goes."""
    return [p for p in (raw_original(path), record_path(path), backing_track(path), mix_record(path))
            if p.is_file()]
