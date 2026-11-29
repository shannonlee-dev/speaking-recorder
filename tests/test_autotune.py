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


def write_voice(path, seconds=1.0, hz=226.0, amplitude=22000):
    """Voice-like test take: harmonic tone with vibrato and a fast attack, loud enough to
    drive the limiter, cut off at full level so the reverb has something to ring out."""
    frames = int(RATE * seconds)
    phase, samples = 0.0, []
    for i in range(frames):
        t = i / RATE
        phase += 2 * math.pi * hz * 2 ** (30 / 1200 * math.sin(2 * math.pi * 5.5 * t)) / RATE
        envelope = min(1.0, t / 0.03)
        value = sum(math.sin(k * phase) / k for k in range(1, 7)) / 1.6
        samples.append(int(amplitude * envelope * max(-1.0, min(1.0, value))))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{frames}h", *samples))
    return frames


def measure_hz(path, start=0.6, seconds=0.6):
    """Zero-crossing frequency of a pure tone (linear-interpolated crossings)."""
    with wave.open(str(path), "rb") as r:
        r.setpos(int(start * RATE))
        data = r.readframes(int(seconds * RATE))
    x = struct.unpack(f"<{len(data) // 2}h", data)
    crossings = [i + x[i] / (x[i] - x[i + 1]) for i in range(len(x) - 1) if x[i] <= 0 < x[i + 1]]
    return RATE * (len(crossings) - 1) / (crossings[-1] - crossings[0])


def cents_track(path, start=1.0, seconds=1.8, window=0.05, hop=0.025):
    """Autocorrelation pitch (cents re A3) over short windows of a voiced WAV."""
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
    return pitches


def cents_spread(path, **kw):
    """Std-dev (cents) of autocorrelation pitch over short windows of a voiced WAV."""
    pitches = cents_track(path, **kw)
    mean = sum(pitches) / len(pitches)
    return math.sqrt(sum((p - mean) ** 2 for p in pitches) / len(pitches))


def write_vibrato(path, centre_cents, depth_cents, seconds=3.0, rate_hz=5.5, amplitude=6000):
    """Harmonic tone around A3 + centre_cents with +-depth_cents sine vibrato."""
    phase, samples = 0.0, []
    for i in range(int(RATE * seconds)):
        t = i / RATE
        phase += 2 * math.pi * 220 * 2 ** ((centre_cents + depth_cents * math.sin(2 * math.pi * rate_hz * t)) / 1200) / RATE
        samples.append(int(amplitude * sum(math.sin(k * phase) / k for k in range(1, 9)) / 2))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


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


def write_noisy(path, parts, seed=5):
    """Mono take from (seconds, tone dBFS or None) parts over -65 dBFS Gaussian noise."""
    import random

    rng = random.Random(seed)
    noise = 32768 * 10 ** (-65 / 20)
    samples = []
    for seconds, tone_db in parts:
        amp = 0 if tone_db is None else 32768 * 10 ** (tone_db / 20) * math.sqrt(2)
        start = len(samples)
        for i in range(int(RATE * seconds)):
            t = (start + i) / RATE
            samples.append(max(-32768, min(32767, round(rng.gauss(0, noise) + amp * math.sin(2 * math.pi * 220 * t)))))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return len(samples)


def rms_dbfs(path, start, end):
    with wave.open(str(path), "rb") as r:
        r.setpos(int(start * RATE))
        data = r.readframes(int((end - start) * RATE))
    values = struct.unpack(f"<{len(data) // 2}h", data)
    return 10 * math.log10(sum(v * v for v in values) / len(values) / 32768 ** 2 + 1e-20)


class GateRecordTests(unittest.TestCase):
    def test_gate_floor_hint_clamps(self):
        with TemporaryDirectory() as temp:
            silent, loud = Path(temp) / "silent.wav", Path(temp) / "loud.wav"
            with wave.open(str(silent), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(bytes(RATE * 2))
            write_tone(loud, 220.0, seconds=1.0, amplitude=1500)  # about -30 dBFS
            for path, expected in ((silent, -80.0), (loud, -45.0)):
                with wave.open(str(path), "rb") as reader:
                    self.assertEqual(autotune.gate_floor_dbfs(reader), expected)
                    self.assertEqual(reader.tell(), 0)  # rewound for the render

    def test_legacy_raw_without_record_is_tune(self):
        with TemporaryDirectory() as temp:
            take = Path(temp) / "take.wav"
            write_tone(take, 220.0, seconds=0.1)
            self.assertIsNone(autotune.take_processing(take))
            self.assertFalse(autotune.is_tuned(take))
            (take.parent / ".raw").mkdir()
            write_tone(take.parent / ".raw" / "take.wav", 220.0, seconds=0.1)
            self.assertEqual(autotune.take_processing(take), "tune")
            self.assertTrue(autotune.is_tuned(take))
            (take.parent / ".raw" / "take.json").write_text('{"tune": false, "gate": true}', encoding="utf-8")
            self.assertEqual(autotune.take_processing(take), "gate")
            (take.parent / ".raw" / "take.json").write_text("not json", encoding="utf-8")
            self.assertEqual(autotune.take_processing(take), "tune")


class _OldLib:
    """Stand-in for an older ta_autotune.dll: version 5 lacks engine selection, version 6
    lacks the mode3 level calls."""

    MISSING = {
        5: ("ta_set_engine", "ta_set_classic", "ta_monitor_set_engine", "ta_monitor_set_classic",
            "ta_set_level", "ta_set_level_hint"),
        6: ("ta_set_level", "ta_set_level_hint", "ta_set_gate", "ta_set_gate_floor_hint", "ta_monitor_set_gate"),
        7: ("ta_set_gate", "ta_set_gate_floor_hint", "ta_monitor_set_gate"),
    }

    def __init__(self, version=5):
        self.version = version

    def __getattr__(self, name):
        if name in self.MISSING[self.version]:
            raise AttributeError(f"function '{name}' not found")
        fn = _Fn(self.version if name == "ta_version" else 0)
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

        for version in (5, 6, 7):
            with self.subTest(version=version), patch.object(autotune, "_lib", None), \
                    patch.object(autotune.sys, "platform", "win32"), \
                    patch.object(autotune.ctypes, "CDLL", return_value=_OldLib(version)):
                self.assertFalse(autotune.available())
                self.assertIsNone(autotune._lib)
                with self.assertRaises(OSError):
                    autotune._load()


class PresetTests(unittest.TestCase):
    def test_ver3_is_mode3_without_classic_presets(self):
        """VER3 is the mode3 chain (engine 2); its presets live in the DLL, not in PRESETS."""
        self.assertEqual({version for version, _ in autotune.PRESETS}, {autotune.VER2})
        self.assertIsNone(autotune._classic(autotune.VER3, autotune.ON))
        self.assertIsNone(autotune._classic(autotune.VER3, autotune.MAX))


def write_samples(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def sine_samples(seconds, rms_dbfs, hz=220.0):
    amplitude = 32768 * 10 ** (rms_dbfs / 20) * math.sqrt(2)
    return [int(amplitude * math.sin(2 * math.pi * hz * i / RATE)) for i in range(int(seconds * RATE))]


def beat_bleed(seconds, rms_dbfs, seed=3):
    """Headphone beat bleed: a 60 Hz kick and 30 ms noise hits (snare/hat) on every half
    beat at 90 BPM, quiet on average but with hits well above -45 dBFS."""
    import random

    rng = random.Random(seed)
    n = int(seconds * RATE)
    x = [0.0] * n
    step = int(RATE * 60 / 90 / 2)
    for start in range(0, n, step):
        for i in range(min(int(0.15 * RATE), n - start)):  # kick
            t = i / RATE
            x[start + i] += math.sin(2 * math.pi * 60 * t) * math.exp(-t * 20)
        for i in range(min(int(0.03 * RATE), n - start)):  # hit
            x[start + i] += 0.8 * rng.gauss(0, 1) * math.exp(-i / RATE * 60)
    scale = 32768 * 10 ** (rms_dbfs / 20) / math.sqrt(sum(v * v for v in x) / n)
    return [int(v * scale) for v in x]


class VoicedLevelTests(unittest.TestCase):
    def level(self, samples):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "take.wav"
            write_samples(path, samples)
            with wave.open(str(path), "rb") as r:
                level = autotune.voiced_rms_dbfs(r)
                self.assertEqual(r.tell(), 0)  # rewound for the render
            return level

    def test_beat_bleed_intro_does_not_set_the_level(self):
        """The take usually starts with headphone beat bleed; the hint must be the voice's
        level, not the bleed's drum hits (the first 3 s alone gave about -40 here)."""
        for bleed_db in (-55.0, -45.0):
            with self.subTest(bleed=bleed_db):
                samples = beat_bleed(10.0, bleed_db) + sine_samples(4.0, -20.0)
                self.assertAlmostEqual(self.level(samples), -20.0, delta=2.0)

    def test_whole_take_counts_frames_near_the_loud_end(self):
        # 1 s silence, 1 s at -30 dBFS (over 20 dB under the loud part: not counted),
        # 1 s silence, then 2 s at -6 dBFS - after the first 3 s, still counted.
        samples = [0] * RATE + sine_samples(1.0, -30.0) + [0] * RATE + sine_samples(2.0, -6.0)
        self.assertAlmostEqual(self.level(samples), -6.0, delta=0.3)
        # Frames within 20 dB of the loud end count, as a power mean.
        samples = sine_samples(2.0, -6.0) + sine_samples(2.0, -16.0)
        expected = 10 * math.log10((10 ** -0.6 + 10 ** -1.6) / 2)
        self.assertAlmostEqual(self.level(samples), expected, delta=0.3)

    def test_rumble_is_high_passed_like_the_chain(self):
        # Voice at -26 dBFS over 20 Hz rumble at -14 dBFS: after the 90 Hz high-pass the
        # rumble is ~ -42 dBFS and barely counts.
        voice = sine_samples(3.0, -26.0)
        rumble = sine_samples(3.0, -14.0, hz=20.0)
        self.assertAlmostEqual(self.level([a + b for a, b in zip(voice, rumble)]), -26.0, delta=1.0)

    def test_silent_take_has_no_voiced_level(self):
        self.assertIsNone(self.level([50, -50] * (RATE // 2)))  # about -56 dBFS
        self.assertIsNone(self.level([0] * RATE))


class FakeLib:
    """Stands in for the DLL: records every call; processing leaves the audio unchanged."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append((name,) + args[1:])
            return {"ta_create_ex": 1, "ta_latency": 0}.get(name, 0)
        return call


class TuneFileHintTests(unittest.TestCase):
    def test_ver3_render_starts_the_autolevel_from_the_whole_take_level(self):
        from unittest.mock import patch

        with TemporaryDirectory() as temp:
            source = Path(temp) / "take.wav"
            write_samples(source, beat_bleed(4.0, -55.0) + sine_samples(2.0, -20.0))
            with wave.open(str(source), "rb") as r:
                expected = autotune.voiced_rms_dbfs(r)
            for version in (autotune.VER1, autotune.VER2, autotune.VER3):
                lib = FakeLib()
                with self.subTest(version=version), patch.object(autotune, "_load", return_value=lib):
                    autotune.tune_file(source, Path(temp) / "out.wav", autotune.ON, version=version)
                    hints = [c[1] for c in lib.calls if c[0] == "ta_set_level_hint"]
                    if version == autotune.VER3:
                        self.assertEqual(len(hints), 1)
                        self.assertAlmostEqual(hints[0], expected, places=6)
                        self.assertAlmostEqual(hints[0], -20.0, delta=2.0)
                    else:
                        self.assertEqual(hints, [])


@unittest.skipUnless(sys.platform == "win32", "native Windows DLL")
class AutoTuneTests(unittest.TestCase):
    def test_dll_loads_with_fixed_latency(self):
        self.assertTrue(autotune.available())
        tuner = autotune.AutoTune(RATE)
        self.assertEqual(tuner.latency, 144)  # live: 3.0 ms on attacks and consonants
        self.assertEqual(autotune.AutoTune(RATE, live=False).latency, 1024)  # files: cleaner
        self.assertEqual(len(tuner.process(bytes(960))), 960)
        tuner.close()

    def test_dll_is_version_8(self):
        self.assertEqual(autotune._load().ta_version(), 8)
        self.assertEqual(autotune.AutoTune(RATE, version=autotune.VER3).latency, 59)

    def test_gate_off_matches_v7(self):
        """With the gate off, every version renders byte-identical to the version-7 DLL."""
        import ctypes
        import shutil
        import _ctypes
        from unittest.mock import patch

        baseline = Path(__file__).resolve().parents[1] / ".superpowers" / "testdata" / "baseline-v7" / "ta_autotune.dll"
        if not baseline.exists():
            self.skipTest("baseline-v7 DLL not available")
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "sing.wav"
            write_voice(source, seconds=1.0)
            copy = folder / "ta_autotune_v7.dll"
            shutil.copyfile(baseline, copy)
            old = ctypes.CDLL(str(copy))
            try:
                old.ta_version.restype = ctypes.c_int
                self.assertEqual(old.ta_version(), 7)
                autotune._bind(old)
                old.ta_set_level.argtypes = [ctypes.c_void_p, ctypes.c_int32]
                old.ta_set_level_hint.argtypes = [ctypes.c_void_p, ctypes.c_float]
                for version in (autotune.VER1, autotune.VER2, autotune.VER3):
                    with self.subTest(version=version):
                        new_out, old_out = folder / "new.wav", folder / "old.wav"
                        autotune.tune_file(source, new_out, autotune.ON, version=version)
                        with patch.object(autotune, "_lib", old):
                            autotune.tune_file(source, old_out, autotune.ON, version=version)
                        self.assertEqual(new_out.read_bytes(), old_out.read_bytes())
            finally:
                _ctypes.FreeLibrary(old._handle)

    def test_gate_only_take_quiets_noise_and_keeps_voice(self):
        with TemporaryDirectory() as temp:
            take = Path(temp) / "take.wav"
            frames = write_noisy(take, [(1.0, None), (1.0, -20.0), (1.0, None)])
            original = take.read_bytes()
            raw = autotune.apply_to_take(take, autotune.OFF, gate=True)
            self.assertEqual(raw.read_bytes(), original)
            with wave.open(str(take), "rb") as r:
                self.assertEqual(r.getnframes(), frames)
            self.assertLessEqual(rms_dbfs(take, 2.5, 3.0), -90.0)
            self.assertLessEqual(abs(rms_dbfs(take, 1.25, 1.75) - rms_dbfs(raw, 1.25, 1.75)), 0.5)
            self.assertEqual(autotune.take_processing(take), "gate")

    def test_tuned_and_gated_take_is_tune(self):
        with TemporaryDirectory() as temp:
            take = Path(temp) / "take.wav"
            write_tone(take, 226.0)
            autotune.apply_to_take(take, autotune.ON, gate=True)
            self.assertEqual(autotune.take_processing(take), "tune")
            self.assertLess(abs(1200 * math.log2(measure_hz(take) / 220.0)), 10)

    def test_ver3_selects_mode3_with_level_then_hint(self):
        from unittest.mock import patch

        lib = autotune._load()
        calls = []

        def spy(name):
            real = getattr(lib, name)
            return patch.object(lib, name, side_effect=lambda *a: (calls.append((name,) + a[1:]), real(*a))[1])

        with spy("ta_set_engine"), spy("ta_set_level"), spy("ta_set_level_hint"), spy("ta_set_classic"):
            autotune.AutoTune(RATE, autotune.MAX, version=autotune.VER3, live=False, level_hint=-24.0).close()
        # The hint goes last: selecting the engine resets the chain, which clears it.
        self.assertEqual(calls, [("ta_set_engine", 2), ("ta_set_level", 2), ("ta_set_level_hint", -24.0)])

    def test_ver3_take_has_reverb_tail_and_is_mixed(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "sing.wav"
            total = write_voice(source, seconds=1.0)
            autotune.tune_file(source, folder / "on.wav", autotune.ON, version=autotune.VER3)
            autotune.tune_file(source, folder / "max.wav", autotune.MAX, version=autotune.VER3)
            ceiling = 32768 * 10 ** (-1 / 20)
            for name in ("on.wav", "max.wav"):
                with wave.open(str(folder / name), "rb") as r:
                    n = r.getnframes()
                    out = struct.unpack(f"<{n}h", r.readframes(n))
                with self.subTest(name=name):
                    self.assertGreater(n, total)               # the reverb rings past the take
                    self.assertLessEqual(n, total + 2 * RATE)  # at most 2 s of tail
                    self.assertLessEqual(abs(out[-1]), 1)      # faded to silence, no click
                    self.assertLessEqual(max(map(abs, out)), ceiling)  # limiter: <= -1 dBFS
                    self.assertGreater(max(map(abs, out[total:])), 33)  # a real tail (> -60 dBFS), not padding

    def test_ver1_and_ver2_unchanged(self):
        """VER1 takes are byte-identical to the version-6 DLL (engine 0 untouched); VER2 still tunes.

        VER2 is no longer compared byte-for-byte: the 2026-11-28 DLL fixed "ignore vibrato"
        flipping notes on wide (+-60c) off-centre vibrato (trap-autotune "fix: VER2
        ignore-vibrato no longer flips on wide off-centre vibrato"), which deliberately
        changes VER2 output. VER2 must still pull a 20c-sharp tone onto A3 and keep a
        +-60c vibrato sung 20c sharp centred on A3 (the version-6 DLL left it ~30c sharp).
        """
        import ctypes
        import shutil
        from unittest.mock import patch

        baseline = Path(__file__).resolve().parents[1] / ".superpowers" / "testdata" / "baseline-v6" / "ta_autotune.dll"
        if not baseline.exists():
            self.skipTest("baseline-v6 DLL not available")
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "sing.wav"
            write_voice(source, seconds=1.0)
            # A different file name, so Windows loads it instead of reusing the app's DLL.
            copy = folder / "ta_autotune_v6.dll"
            shutil.copyfile(baseline, copy)
            import _ctypes

            old = ctypes.CDLL(str(copy))
            try:
                old.ta_version.restype = ctypes.c_int
                self.assertEqual(old.ta_version(), 6)
                autotune._bind(old)
                for level in (autotune.ON, autotune.MAX):
                    with self.subTest(version=autotune.VER1, level=level):
                        new_out, old_out = folder / "new.wav", folder / "old.wav"
                        autotune.tune_file(source, new_out, level, version=autotune.VER1)
                        with patch.object(autotune, "_lib", old):
                            autotune.tune_file(source, old_out, level, version=autotune.VER1)
                        self.assertEqual(new_out.read_bytes(), old_out.read_bytes())
            finally:
                _ctypes.FreeLibrary(old._handle)  # so the temporary copy can be deleted

            sharp, wide = folder / "sharp.wav", folder / "wide.wav"
            write_tone(sharp, 220 * 2 ** (20 / 1200))
            write_vibrato(wide, 20, 60)
            for level in (autotune.ON, autotune.MAX):
                with self.subTest(version=autotune.VER2, level=level):
                    out = folder / "v2.wav"
                    autotune.tune_file(sharp, out, level, version=autotune.VER2)
                    self.assertNotEqual(out.read_bytes(), sharp.read_bytes())
                    self.assertLess(abs(1200 * math.log2(measure_hz(out) / 220)), 3)  # on A3, not +20c
                    autotune.tune_file(wide, out, level, version=autotune.VER2)
                    track = cents_track(out)
                    self.assertLess(abs(sum(track) / len(track)), 10)  # vibrato centred on A3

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
