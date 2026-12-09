"""Note names for the pitch display and the beat-key hint (no audio, no DLL)."""

from __future__ import annotations

import math

NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

SOLFEGE = ["도", "도#", "레", "레#", "미", "파", "파#", "솔", "솔#", "라", "라#", "시"]
LETTERS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_label(midi: int) -> str:
    """Korean vocal convention: middle C (C4) = 2옥타브 도, G3 = 1옥타브 솔, A4 = 2옥타브 라."""
    return f"{midi // 12 - 3}옥타브 {SOLFEGE[midi % 12]}"


def letter_name(midi: int) -> str:
    return f"{LETTERS[midi % 12]}{midi // 12 - 1}"


def describe_pitch(hz: float):
    """Nearest note of a frequency: midi, Korean label, letter name, cents off, advice."""
    if not hz or hz <= 0:
        return None
    exact = 69 + 12 * math.log2(hz / 440.0)
    midi = round(exact)
    cents = round((exact - midi) * 100)
    if abs(cents) <= 10:
        advice = "정확해요"
    elif cents > 0:
        advice = "조금 높아요" if cents <= 25 else "높아요"
    else:
        advice = "조금 낮아요" if cents >= -25 else "낮아요"
    return {"midi": midi, "exact": exact, "label": note_label(midi), "letter": letter_name(midi),
            "hz": hz, "cents": cents, "advice": advice}


def scale_notes(key) -> str:
    """Notes a beat key snaps to, plus the key that uses exactly the same notes.

    Natural minor and its relative major share all 7 notes, so they tune identically.
    """
    tonic, minor = key
    major = (tonic + 3) % 12 if minor else tonic
    steps = [0, 2, 3, 5, 7, 8, 10] if minor else [0, 2, 4, 5, 7, 9, 11]
    # Proper spelling: each degree gets its own letter (A major -> G#, not Ab).
    letters, naturals = "CDEFGAB", [0, 2, 4, 5, 7, 9, 11]
    first = letters.index(NOTE_NAMES[tonic][0])
    spelled = []
    for degree, step in enumerate(steps):
        letter = (first + degree) % 7
        shift = ((tonic + step) - naturals[letter]) % 12
        spelled.append(letters[letter] + {0: "", 1: "#", 2: "##", 11: "b", 10: "bb"}[shift])
    notes = " ".join(spelled)
    twin = f"{NOTE_NAMES[major]} Major" if minor else f"{NOTE_NAMES[(major + 9) % 12]} Minor"
    return f"{notes}  ·  {twin}와 같은 음"


def notes_name(major_tonic: int) -> str:
    """Notes in use (major-scale tonic) as both names: 'C Major / A Minor'."""
    if major_tonic < 0:
        return ""
    return f"{NOTE_NAMES[major_tonic]} Major / {NOTE_NAMES[(major_tonic + 9) % 12]} Minor"
