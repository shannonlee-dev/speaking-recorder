"""Hard Tune bridge: native DLL loads, files are tuned in place, originals are kept."""

import math
import struct
import sys
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from speaking_recorder import autotune
from speaking_recorder.library import scan_recordings

RATE = 48000


def write_tone(path, hz, seconds=1.5, amplitude=6000):
    frames = int(RATE * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(
            struct.pack("<h", int(amplitude * math.sin(2 * math.pi * hz * i / RATE)))
            for i in range(frames)
        ))
    return frames


def measure_hz(path, start=0.6, seconds=0.6):
    """Zero-crossing frequency of a pure tone (linear-interpolated crossings)."""
    with wave.open(str(path), "rb") as r:
        r.setpos(int(start * RATE))
        data = r.readframes(int(seconds * RATE))
    x = struct.unpack(f"<{len(data) // 2}h", data)
    crossings = [i + x[i] / (x[i] - x[i + 1]) for i in range(len(x) - 1) if x[i] <= 0 < x[i + 1]]
    return RATE * (len(crossings) - 1) / (crossings[-1] - crossings[0])


def cents_spread(path, start=1.0, seconds=1.8, window=0.05, hop=0.025):
    """Std-dev (cents) of autocorrelation pitch over short windows of a voiced WAV."""
    with wave.open(str(path), "rb") as r:
        r.setpos(int(start * RATE))
        data = r.readframes(int(seconds * RATE))
    x = struct.unpack(f"<{len(data) // 2}h", data)
    size, step = int(window * RATE), int(hop * RATE)
    lo, hi = int(RATE / 300), int(RATE / 150)
    pitches = []
    for begin in range(0, len(x) - size - hi, step):
        frame = x[begin:begin + size + hi]
        best = max(range(lo, hi), key=lambda lag: sum(frame[i] * frame[i + lag] for i in range(0, size, 2)))
        # parabolic refinement
        def corr(lag):
            return sum(frame[i] * frame[i + lag] for i in range(0, size, 2))
        a, b, c = corr(best - 1), corr(best), corr(best + 1)
        denom = a - 2 * b + c
        lag = best + (0.5 * (a - c) / denom if denom else 0)
        pitches.append(1200 * math.log2(RATE / lag / 220))
    mean = sum(pitches) / len(pitches)
    return math.sqrt(sum((p - mean) ** 2 for p in pitches) / len(pitches))


class NoteNameTests(unittest.TestCase):
    def test_korean_octave_names_and_tuning_advice(self):
        def hz(midi, cents=0):
            return 440 * 2 ** ((midi - 69 + cents / 100) / 12)

        g3 = autotune.describe_pitch(hz(55))
        self.assertEqual((g3["label"], g3["letter"], g3["advice"]), ("1옥타브 솔", "G3", "정확해요"))
        self.assertEqual(autotune.describe_pitch(hz(60))["label"], "2옥타브 도")   # middle C
        self.assertEqual(autotune.describe_pitch(hz(69))["label"], "2옥타브 라")   # A4
        self.assertEqual(autotune.describe_pitch(hz(72))["label"], "3옥타브 도")   # C5
        self.assertEqual(autotune.describe_pitch(hz(58))["label"], "1옥타브 라#")
        sharp = autotune.describe_pitch(hz(55, 18))
        self.assertEqual((sharp["cents"], sharp["advice"]), (18, "조금 높아요"))
        self.assertEqual(autotune.describe_pitch(hz(55, -40))["advice"], "낮아요")
        self.assertIsNone(autotune.describe_pitch(0))


class _OldLib:
    """Stand-in for an older ta_autotune.dll (version 5): no engine-selection symbols."""

    MISSING = ("ta_set_engine", "ta_set_classic", "ta_monitor_set_engine", "ta_monitor_set_classic")

    def __getattr__(self, name):
        if name in self.MISSING:
            raise AttributeError(f"function '{name}' not found")
        fn = _Fn(5 if name == "ta_version" else 0)
        setattr(self, name, fn)
        return fn


class _Fn:
    def __init__(self, result):
        self.result = result

    def __call__(self, *args):
        return self.result


class OldDllTests(unittest.TestCase):
    def test_older_dll_is_unavailable_not_a_crash(self):
        """A DLL without the new symbols makes song mode fall back instead of raising."""
        from unittest.mock import patch

        with patch.object(autotune, "_lib", None), patch.object(autotune.sys, "platform", "win32"), \
                patch.object(autotune.ctypes, "CDLL", return_value=_OldLib()):
            self.assertFalse(autotune.available())
            self.assertIsNone(autotune._lib)
            with self.assertRaises(OSError):
                autotune._load()


@unittest.skipUnless(sys.platform == "win32", "native Windows DLL")
class AutoTuneTests(unittest.TestCase):
    def test_dll_loads_with_fixed_latency(self):
        self.assertTrue(autotune.available())
        tuner = autotune.AutoTune(RATE)
        self.assertEqual(tuner.latency, 144)  # live: 3.0 ms on attacks and consonants
        self.assertEqual(autotune.AutoTune(RATE, live=False).latency, 1024)  # files: cleaner
        self.assertEqual(len(tuner.process(bytes(960))), 960)
        tuner.close()

    def test_dll_is_version_6(self):
        self.assertEqual(autotune._load().ta_version(), 6)

    def test_ver1_take_matches_previous_engine(self):
        from unittest.mock import patch

        with TemporaryDirectory() as temp:
            folder = Path(temp)
            write_tone(folder / "a.wav", 226.0)
            autotune.tune_file(folder / "a.wav", folder / "default.wav")
            lib = autotune._load()
            calls = []
            real = lib.ta_set_engine
            with patch.object(lib, "ta_set_engine", side_effect=lambda *a: (calls.append(a[1]), real(*a))[1]):
                autotune.tune_file(folder / "a.wav", folder / "ver1.wav", version=autotune.VER1)
            self.assertEqual(calls, [0])  # VER1 selects the original engine
            self.assertEqual((folder / "default.wav").read_bytes(), (folder / "ver1.wav").read_bytes())

    def test_ver3_max_snaps_and_ver2_keeps_vibrato(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "vib.wav"
            seconds, phase = 3.0, 0.0
            samples = []
            for i in range(int(RATE * seconds)):
                t = i / RATE
                hz = 220 * 2 ** (40 / 1200 * math.sin(2 * math.pi * 5.5 * t))
                phase += 2 * math.pi * hz / RATE
                samples.append(int(6000 * math.sin(phase)))
            with wave.open(str(source), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
            autotune.tune_file(source, folder / "v3.wav", autotune.MAX, version=autotune.VER3)
            autotune.tune_file(source, folder / "v2.wav", autotune.ON, version=autotune.VER2)
            self.assertLess(cents_spread(folder / "v3.wav"), 5)
            self.assertGreater(cents_spread(folder / "v2.wav"), 15)

    def test_take_is_tuned_aligned_and_original_kept(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            take = folder / "2026-11-19" / "take.wav"
            take.parent.mkdir()
            frames = write_tone(take, 226.0)  # +46 cents above A3
            self.assertAlmostEqual(measure_hz(take), 226.0, delta=0.5)
            raw = autotune.apply_to_take(take)
            self.assertEqual(raw, take.parent / ".raw" / "take.wav")
            self.assertAlmostEqual(measure_hz(raw), 226.0, delta=0.5)  # original untouched
            tuned = measure_hz(take)
            self.assertLess(abs(1200 * math.log2(tuned / 220.0)), 10, tuned)
            with wave.open(str(take), "rb") as r:
                self.assertEqual(r.getnframes(), frames)  # same length: latency removed
            self.assertTrue(autotune.is_tuned(take))
            # MAX on a separate copy also lands exactly on a note.
            maxed = take.parent / "max.wav"
            write_tone(maxed, 226.0)
            autotune.apply_to_take(maxed, autotune.MAX)
            self.assertLess(abs(1200 * math.log2(measure_hz(maxed) / 220.0)), 10)
            # Beat key A major: C sung 20 cents sharp goes to C# (A minor would keep C).
            keyed = take.parent / "keyed.wav"
            write_tone(keyed, 440 * 2 ** ((60.2 - 69) / 12))
            autotune.apply_to_take(keyed, autotune.ON, (9, False))
            self.assertLess(abs(1200 * math.log2(measure_hz(keyed) / (440 * 2 ** ((61 - 69) / 12)))), 10)
            self.assertEqual(autotune.key_name((9, True)), "A Minor")
            self.assertEqual(autotune.notes_name(0), "C Major / A Minor")
            self.assertEqual(autotune.scale_notes((9, True)), "A B C D E F G  ·  C Major와 같은 음")
            self.assertEqual(autotune.scale_notes((7, False)), "G A B C D E F#  ·  E Minor와 같은 음")
            self.assertEqual(autotune.scale_notes((3, False)).split("  ")[0], "Eb F G Ab Bb C D")
            self.assertEqual(autotune.scale_notes((4, True)).split("  ")[0], "E F# G A B C D")
            self.assertEqual(sorted(r.path.name for r in scan_recordings(folder)),
                             ["keyed.wav", "max.wav", "take.wav"])  # .raw originals hidden

    def test_failed_tuning_leaves_the_take_untouched(self):
        with TemporaryDirectory() as temp:
            take = Path(temp) / "stereo.wav"
            with wave.open(str(take), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(bytes(400))
            before = take.read_bytes()
            with self.assertRaises(ValueError):
                autotune.apply_to_take(take)
            self.assertEqual(take.read_bytes(), before)
            self.assertFalse((Path(temp) / ".raw").exists())
            self.assertEqual(sorted(p.name for p in Path(temp).iterdir()), ["stereo.wav"])


if __name__ == "__main__":
    unittest.main()
