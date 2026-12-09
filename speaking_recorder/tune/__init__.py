"""Pitch correction ("튠") through the native vocal-tune-engine DLL.

The same DSP runs live (monitoring) and offline (saved takes), so a take sounds exactly
like what the singer heard. Versions: VER1 hard tune, VER2 gentle Classic tune, VER3
mode3 vocal chain; each at OFF / ON / MAX. The DLL also records the MR (LoopbackCapture).
"""

from .native import (
    MAX,
    OFF,
    ON,
    VER1,
    VER2,
    VER3,
    AutoTune,
    LoopbackCapture,
    NativeCaptureAudio,
    NativeMonitor,
    available,
)
from .notes import NOTE_NAMES, SOLFEGE, describe_pitch, note_label, notes_name, scale_notes
from .render import apply_to_take, tune_file

__all__ = [
    "MAX", "OFF", "ON", "VER1", "VER2", "VER3", "AutoTune", "LoopbackCapture", "NativeCaptureAudio",
    "NativeMonitor", "available", "NOTE_NAMES", "SOLFEGE", "describe_pitch", "note_label",
    "notes_name", "scale_notes", "apply_to_take", "tune_file",
]
