"""Hard-tune pitch correction through the native trap-autotune DLL (C ABI).

The same DSP runs live (monitoring) and offline (saved takes), so a take sounds
exactly like what the singer heard. Saving never risks the original: the raw
recording is kept in a hidden ``.raw`` folder next to the tuned take.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import sys
import threading
import time
import wave
from array import array
from pathlib import Path

RAW_FOLDER = ".raw"
# Levels shown in the app. MAX snaps to the key detected from the singing, so the
# voice jumps in bigger, more mechanical steps (the hard trap-vocal sound).
OFF, ON, MAX = 0, 1, 2
LABELS = {OFF: "OFF", ON: "ON", MAX: "MAX"}
# Versions: VER1 = the original hard tune (engine 0); VER2 = gentle Classic tune (engine 1);
# VER3 = mode3, a mixed vocal chain (cleanup -> Classic tune -> mixing -> reverb/delay ->
# limiter, engine 2) whose ON/MAX presets are fixed inside the DLL.
VER1, VER2, VER3 = 1, 2, 3
ENGINES = {VER1: 0, VER2: 1, VER3: 2}
PRESETS = {
    (VER2, ON): dict(retune_ms=35.0, humanize=30.0, flex=30.0, hysteresis_cents=12.0, eps=0.10, ignore_vibrato=1),
    (VER2, MAX): dict(retune_ms=20.0, humanize=20.0, flex=20.0, hysteresis_cents=12.0, eps=0.10, ignore_vibrato=1),
}
DLL_VERSION = 8
# Saved mode3 takes keep the reverb/delay tail: until the output stays below -60 dBFS,
# at most 2 s, with the last 50 ms faded out.
TAIL_MAX_SECONDS = 2.0
TAIL_FLOOR_DBFS = -60.0
TAIL_FADE_SECONDS = 0.05
# The chain's AutoLevel starts from the voiced RMS of the whole take, measured like its own
# detector hears it: high-passed at 90 Hz, 20 ms frames, only frames within HINT_RANGE_DB of
# the take's loud end (95th-percentile frame) and at HINT_FLOOR_DBFS or more. Takes start
# with headphone beat bleed; a fixed gate let its drum hits through and set the level.
HINT_HIGHPASS_HZ = 90.0
HINT_PERCENTILE = 0.95
HINT_RANGE_DB = 20.0
HINT_FLOOR_DBFS = -50.0
# Noise gate floor hint for a file render: the 10th percentile of the take's 20 ms frame
# RMS, within the gate's floor range. Live gating starts from the running floor instead.
GATE_FRAME_SECONDS = 0.02
GATE_HINT_PERCENTILE = 0.10
GATE_FLOOR_MIN_DBFS, GATE_FLOOR_MAX_DBFS = -80.0, -45.0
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


def key_name(key) -> str:
    """(tonic, minor) -> 'A Minor'; None -> '자동'."""
    if key is None:
        return "자동"
    tonic, minor = key
    return f"{NOTE_NAMES[tonic]} {'Minor' if minor else 'Major'}"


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
_lib = None


class _ClassicParams(ctypes.Structure):
    _fields_ = [(name, ctypes.c_float) for name in
                ("retune_ms", "humanize", "flex", "hysteresis_cents", "eps")] + [
        ("ignore_vibrato", ctypes.c_int32)]


def _classic(version: int, level: int):
    """ctypes params for a Classic version/level, or None when no preset applies."""
    preset = PRESETS.get((version, level))
    return _ClassicParams(**preset) if preset else None


def _dll_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "native" / "ta_autotune.dll"
    return Path(__file__).resolve().parent / "native" / "ta_autotune.dll"


def _load():
    global _lib
    if _lib is None:
        if sys.platform != "win32":
            raise OSError("하드튠은 Windows에서만 사용할 수 있습니다.")
        lib = ctypes.CDLL(str(_dll_path()))
        lib.ta_version.restype = ctypes.c_int
        # Version first: an older DLL lacks symbols declared below (AttributeError, which
        # available() would not catch) - it must read as "unavailable" instead.
        if lib.ta_version() != DLL_VERSION:
            raise OSError("하드튠 엔진 버전이 맞지 않습니다.")
        _bind(lib)
        lib.ta_set_level.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        lib.ta_set_level_hint.argtypes = [ctypes.c_void_p, ctypes.c_float]
        lib.ta_set_gate.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        lib.ta_set_gate_floor_hint.argtypes = [ctypes.c_void_p, ctypes.c_float]
        lib.ta_monitor_set_gate.argtypes = [ctypes.c_int32]
        _lib = lib
    return _lib


def _bind(lib) -> None:
    """Declare the C signatures every version-6+ DLL has (the version-7 and -8 additions
    are in _load). Tests also bind the version-6 and -7 baseline DLLs with it."""
    lib.ta_create.argtypes = [ctypes.c_double]
    lib.ta_create.restype = ctypes.c_void_p
    lib.ta_destroy.argtypes = [ctypes.c_void_p]
    lib.ta_latency.argtypes = [ctypes.c_void_p]
    lib.ta_latency.restype = ctypes.c_int64
    lib.ta_process_i16.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32]
    lib.ta_set_strength.argtypes = [ctypes.c_void_p, ctypes.c_float]
    lib.ta_set_key.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32]
    lib.ta_key.argtypes = [ctypes.c_void_p]
    lib.ta_key.restype = ctypes.c_int32
    lib.ta_create_ex.argtypes = [ctypes.c_double, ctypes.c_int32]
    lib.ta_create_ex.restype = ctypes.c_void_p
    lib.ta_monitor_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int32,
                                     ctypes.c_char_p, ctypes.c_int32]
    lib.ta_monitor_set_gain.argtypes = [ctypes.c_float]
    lib.ta_monitor_set_tune.argtypes = [ctypes.c_int32, ctypes.c_int32, ctypes.c_int32]
    lib.ta_set_engine.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    lib.ta_set_classic.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ClassicParams)]
    lib.ta_monitor_set_engine.argtypes = [ctypes.c_int32]
    lib.ta_monitor_set_classic.argtypes = [ctypes.POINTER(_ClassicParams)]
    lib.ta_monitor_peak.restype = ctypes.c_float
    lib.ta_monitor_get_info.argtypes = [ctypes.c_void_p]
    lib.ta_monitor_read.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    lib.ta_monitor_pitch.argtypes = [ctypes.POINTER(ctypes.c_float)] * 3
    lib.ta_state.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_float)] * 3


def available() -> bool:
    try:
        _load()
        return True
    except OSError:
        return False


class AutoTune:
    """One stream's pitch-correction state. Not thread-safe; one caller at a time."""

    def __init__(self, rate: int, level: int = ON, key=None, live: bool = True,
                 version: int = VER1, level_hint: float | None = None, gate: bool = False,
                 gate_floor_hint: float | None = None):
        """level_hint: voiced RMS (dBFS) to start mode3's AutoLevel from (VER3 only).
        gate: the DLL's noise gate in front of the engine; gate_floor_hint (dBFS) starts its
        noise floor from the take's level instead of -50 dBFS."""
        self._lib = _load()
        # Live: ~11 ms look-ahead. Files: ~21 ms, slightly cleaner (delay is irrelevant).
        self._handle = self._lib.ta_create_ex(float(rate), 1 if live else 0)
        if not self._handle:
            raise OSError(f"하드튠을 {rate} Hz로 시작할 수 없습니다.")
        self._lib.ta_set_engine(self._handle, ENGINES[version])
        params = _classic(version, level)
        if params is not None:
            self._lib.ta_set_classic(self._handle, ctypes.byref(params))
        if version == VER3:
            self._lib.ta_set_level(self._handle, level)
        self._lib.ta_set_strength(self._handle, 1.0 if level == MAX else 0.0)
        if key is not None:
            self._lib.ta_set_key(self._handle, key[0], int(key[1]))
        # Last: selecting the engine (and ta_reset) clears the hint.
        if version == VER3 and level_hint is not None:
            self._lib.ta_set_level_hint(self._handle, level_hint)
        if gate:
            self._lib.ta_set_gate(self._handle, 1)
            if gate_floor_hint is not None:
                self._lib.ta_set_gate_floor_hint(self._handle, gate_floor_hint)
        self.rate = rate
        self.latency = int(self._lib.ta_latency(self._handle))

    def state(self):
        """(detected Hz, target Hz, confidence) of the latest analysis; 0 Hz = unvoiced."""
        values = [ctypes.c_float() for _ in range(3)]
        if self._handle:
            self._lib.ta_state(self._handle, *(ctypes.byref(v) for v in values))
        return tuple(v.value for v in values)

    def notes_in_use(self) -> int:
        """Major-scale tonic of the notes being snapped to; -1 = chromatic / no key yet."""
        return int(self._lib.ta_key(self._handle)) if self._handle else -1

    def process(self, pcm: bytes) -> bytes:
        """Mono int16 PCM in, same length out (delayed by ``latency`` frames)."""
        frames = len(pcm) // 2
        if not frames:
            return b""
        buffer = (ctypes.c_int16 * frames).from_buffer_copy(pcm[: frames * 2])
        self._lib.ta_process_i16(self._handle, buffer, buffer, frames)
        return bytes(buffer)

    def close(self) -> None:
        if self._handle:
            self._lib.ta_destroy(self._handle)
            self._handle = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def _highpass(rate: int, hz: float):
    """2nd-order Butterworth high-pass coefficients (b0, b1, b2, a1, a2), RBJ cookbook."""
    w = 2 * math.pi * hz / rate
    alpha, c = math.sin(w) / math.sqrt(2), math.cos(w)
    a0 = 1 + alpha
    return ((1 + c) / 2 / a0, -(1 + c) / a0, (1 + c) / 2 / a0, -2 * c / a0, (1 - alpha) / a0)


def voiced_rms_dbfs(reader, chunk: int = 1 << 16) -> float | None:
    """Voiced RMS (dBFS) of a whole mono 16-bit WAV for mode3's AutoLevel: high-passed at
    HINT_HIGHPASS_HZ, power mean of the 20 ms frames within HINT_RANGE_DB of the
    HINT_PERCENTILE frame and at HINT_FLOOR_DBFS or more. None when no frame is that loud.
    Rewinds the reader."""
    rate = reader.getframerate()
    size = max(1, rate // 50)
    b0, b1, b2, a1, a2 = _highpass(rate, HINT_HIGHPASS_HZ)
    z1 = z2 = acc = 0.0
    k = 0
    powers = []  # mean square per frame, full scale = 1
    norm = 1.0 / (size * 32768.0 ** 2)
    while True:
        data = reader.readframes(chunk)
        if not data:
            break
        for x in array("h", data):
            y = b0 * x + z1
            z1 = b1 * x - a1 * y + z2
            z2 = b2 * x - a2 * y
            acc += y * y
            k += 1
            if k == size:
                powers.append(acc * norm)
                acc, k = 0.0, 0
    reader.rewind()
    if not powers:
        return None
    top = sorted(powers)[int(HINT_PERCENTILE * (len(powers) - 1))]
    gate = max(top * 10 ** (-HINT_RANGE_DB / 10), 10 ** (HINT_FLOOR_DBFS / 10))
    voiced = [p for p in powers if p >= gate]
    if not voiced:
        return None
    return 10 * math.log10(sum(voiced) / len(voiced))


def gate_floor_dbfs(reader, chunk: int = 1 << 16) -> float:
    """Noise gate floor to start a file render from: the GATE_HINT_PERCENTILE frame of the
    take's GATE_FRAME_SECONDS RMS (dBFS), clamped to the gate's floor range. Rewinds."""
    rate = reader.getframerate()
    frame = max(1, int(rate * GATE_FRAME_SECONDS))
    levels, carry = [], array("h")
    while True:
        data = reader.readframes(chunk)
        if not data:
            break
        samples = array("h")
        samples.frombytes(data)
        carry.extend(samples)
        whole = len(carry) // frame * frame
        for start in range(0, whole, frame):
            power = sum(v * v for v in carry[start:start + frame]) / frame / 32768.0 ** 2
            levels.append(10 * math.log10(power) if power > 0 else GATE_FLOOR_MIN_DBFS)
        del carry[:whole]
    reader.rewind()
    if not levels:
        return GATE_FLOOR_MIN_DBFS
    levels.sort()
    value = levels[min(len(levels) - 1, int(GATE_HINT_PERCENTILE * len(levels)))]
    return min(GATE_FLOOR_MAX_DBFS, max(GATE_FLOOR_MIN_DBFS, value))


def _ring_out(tuner: AutoTune, rate: int) -> bytes:
    """mode3's reverb/delay tail after a take: the chain fed silence, cut after the last
    sample above TAIL_FLOOR_DBFS (at most TAIL_MAX_SECONDS), the end faded to zero. The
    chain is causal, so rendering the whole limit and trimming equals stopping there."""
    samples = array("h", tuner.process(bytes(int(TAIL_MAX_SECONDS * rate) * 2)))
    floor = 32768 * 10 ** (TAIL_FLOOR_DBFS / 20)
    end = next((i + 1 for i in range(len(samples) - 1, -1, -1) if abs(samples[i]) > floor), 0)
    del samples[end:]
    fade = min(end, int(TAIL_FADE_SECONDS * rate))
    for j in range(fade):
        i = end - fade + j
        samples[i] = int(samples[i] * (fade - 1 - j) / fade)
    return samples.tobytes()


def tune_file(source: Path, destination: Path, level: int = ON, key=None,
              chunk: int = 1 << 16, version: int = VER1, gate: bool = False) -> None:
    """Tune a mono 16-bit WAV; output is time-aligned with the input (latency removed).

    VER3 (mode3) starts its AutoLevel from the whole take's voiced level and keeps the
    reverb/delay tail, so its file can be up to TAIL_MAX_SECONDS longer than the input.
    gate: the noise gate in front of the engine, its floor started from the take
    (gate_floor_dbfs). level OFF with gate renders the gate alone (mode3 at level 0 is the
    input delayed, bit for bit), same length as the input."""
    if level == OFF:
        if not gate:
            raise ValueError("튠도 게이트도 없는 렌더는 할 수 없습니다.")
        version = VER3
    ring_out = version == VER3 and level != OFF
    with wave.open(str(source), "rb") as reader:
        if reader.getnchannels() != 1 or reader.getsampwidth() != 2:
            raise ValueError("모노 16-bit WAV만 하드튠할 수 있습니다.")
        rate = reader.getframerate()
        total = reader.getnframes()
        hint = voiced_rms_dbfs(reader) if ring_out else None
        floor = gate_floor_dbfs(reader) if gate else None
        tuner = AutoTune(rate, level, key, live=False, version=version, level_hint=hint,
                         gate=gate, gate_floor_hint=floor)
        try:
            with wave.open(str(destination), "wb") as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(rate)
                skip = tuner.latency * 2
                while True:
                    data = reader.readframes(chunk)
                    if not data:
                        break
                    out = tuner.process(data)
                    if skip:
                        cut = min(skip, len(out))
                        out, skip = out[cut:], skip - cut
                    writer.writeframes(out)
                # Flush the delay line so the last note is not cut off.
                tail = tuner.process(bytes(tuner.latency * 2))
                writer.writeframes(tail[skip:])
                if ring_out:
                    writer.writeframes(_ring_out(tuner, rate))
        finally:
            tuner.close()
    longest = total + (int(TAIL_MAX_SECONDS * rate) if ring_out else 0)
    with wave.open(str(destination), "rb") as check:
        if not total <= check.getnframes() <= longest:
            raise OSError("하드튠 결과 길이가 원본과 다릅니다.")


def apply_to_take(path: Path, level: int = ON, key=None, version: int = VER1,
                  gate: bool = False) -> Path:
    """Replace a take with its tuned and/or gated version; return where the raw original
    was kept. What was applied is recorded next to it (take_processing reads it)."""
    temp = path.with_name(path.name + ".tuning")
    raw_dir = path.parent / RAW_FOLDER
    raw = raw_dir / path.name
    try:
        tune_file(path, temp, level, key, version=version, gate=gate)
        raw_dir.mkdir(exist_ok=True)
        os.replace(path, raw)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    try:
        os.replace(temp, path)
    except OSError:
        os.replace(raw, path)  # put the original back rather than lose the take
        temp.unlink(missing_ok=True)
        raise
    try:
        _record_path(path).write_text(json.dumps({"tune": level != OFF, "gate": gate}),
                                      encoding="utf-8")
    except OSError:
        pass  # the badge then reads "tune", as for takes from before the record existed
    return raw


def _record_path(path: Path) -> Path:
    return path.parent / RAW_FOLDER / (path.stem + ".json")


def take_processing(path: Path) -> str | None:
    """"tune" (tuned, maybe also gated), "gate" (gated only) or None (untouched original).
    A kept original without a readable record is a take from before the record: "tune"."""
    if not (path.parent / RAW_FOLDER / path.name).exists():
        return None
    try:
        record = json.loads(_record_path(path).read_text(encoding="utf-8"))
        if not record.get("tune") and record.get("gate"):
            return "gate"
    except (OSError, ValueError, AttributeError):
        pass
    return "tune"


def is_tuned(path: Path) -> bool:
    """A processed take (original kept in .raw)."""
    return take_processing(path) is not None


class _Info(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int32) for name in (
        "input_exclusive", "output_exclusive", "input_period_frames", "output_period_frames",
        "fifo_frames", "tuner_latency_frames", "sample_rate")] + [("estimate_ms", ctypes.c_double)] + [
        (name, ctypes.c_uint64) for name in (
            "underruns", "input_glitches", "fifo_starved", "wait_timeouts", "tap_dropped")]


class NativeMonitor:
    """Low-latency WASAPI monitor in the DLL (exclusive mic, shared headphones).

    The tuner runs inside the C++ audio thread. Devices are matched by the endpoint
    name Windows shows, which is what PortAudio's WASAPI host reports too.
    """

    def __init__(self):
        self._lib = _load()
        self.running = False
        self.exclusive_input = False

    def start(self, input_name: str, output_name: str) -> None:
        self.stop()
        error = ctypes.create_string_buffer(1024)
        failures = []
        # Exclusive input gives 3 ms buffers; it fails if another app holds the mic.
        for exclusive in (1, 0):
            if self._lib.ta_monitor_start(input_name.encode(), output_name.encode(), exclusive, error, 1024):
                self.running = True
                self.exclusive_input = bool(self.info().input_exclusive)
                return
            failures.append(error.value.decode(errors="replace"))
        raise OSError("저지연 모니터를 시작할 수 없습니다.\n" + "\n".join(failures))

    def stop(self) -> None:
        if self.running:
            self._lib.ta_monitor_stop()
        self.running = False

    def set_gain(self, gain: float) -> None:
        self._lib.ta_monitor_set_gain(gain)

    def set_gate(self, on: bool) -> None:
        self._lib.ta_monitor_set_gate(1 if on else 0)

    def set_tune(self, level: int, key, version: int = VER1) -> None:
        # Engine, preset and tune go out together: the DLL re-snaps VER1 if they arrive alone.
        # mode3 (VER3) has no preset to send: the tune level picks its ON/MAX chain.
        self._lib.ta_monitor_set_engine(ENGINES[version])
        params = _classic(version, level)
        if params is not None:
            self._lib.ta_monitor_set_classic(ctypes.byref(params))
        tonic, minor = key if key is not None else (-1, False)
        self._lib.ta_monitor_set_tune(level, tonic, int(minor))

    def key(self) -> int:
        return int(self._lib.ta_monitor_key())

    def peak(self) -> float:
        return float(self._lib.ta_monitor_peak())

    def pitch(self):
        values = [ctypes.c_float() for _ in range(3)]
        self._lib.ta_monitor_pitch(*(ctypes.byref(v) for v in values))
        return tuple(v.value for v in values)

    def info(self) -> _Info:
        info = _Info()
        self._lib.ta_monitor_get_info(ctypes.byref(info))
        return info

    def alive(self) -> bool:
        return self.running and bool(self._lib.ta_monitor_running())

    def tap(self, on: bool) -> None:
        self._lib.ta_monitor_tap(1 if on else 0)

    def read(self, max_frames: int = 4096) -> bytes:
        buffer = (ctypes.c_int16 * max_frames)()
        frames = self._lib.ta_monitor_read(buffer, max_frames)
        return bytes(buffer)[: frames * 2]


class NativeCaptureAudio:
    """sounddevice-shaped input for Recorder that reads the monitor's microphone.

    With exclusive capture nothing else can open the mic, so the recording takes the
    exact samples the monitor captured (48 kHz mono int16).
    """

    RATE = 48000

    def __init__(self, base, monitor: NativeMonitor):
        self.base = base
        self.monitor = monitor

    def query_devices(self, device=None, kind=None):
        info = self.base.query_devices(device, kind)
        return dict(info, default_samplerate=self.RATE) if device is not None else info

    def check_input_settings(self, **kwargs):
        if kwargs.get("samplerate") != self.RATE or kwargs.get("channels") != 1 or kwargs.get("dtype") != "int16":
            raise ValueError("모니터 입력은 48 kHz 모노 16-bit만 제공합니다.")

    def RawInputStream(self, callback=None, **kwargs):
        return _TapStream(self.monitor, callback)


class _TapStream:
    def __init__(self, monitor: NativeMonitor, callback):
        self.monitor = monitor
        self.callback = callback
        self.active = False
        self._stop = threading.Event()
        self._thread = None

    def _deliver(self) -> int:
        data = self.monitor.read()
        if data:
            self.callback(data, len(data) // 2, None, False)
        return len(data)

    def _pump(self):
        while not self._stop.is_set():
            if not self.monitor.alive():
                self.active = False  # the recorder reports the interruption
                return
            if not self._deliver():
                time.sleep(0.004)

    def start(self):
        self.monitor.tap(True)
        self.active = True
        self._stop.clear()
        self._thread = threading.Thread(target=self._pump, name="Monitor tap", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
        while self._deliver():  # the last samples before stop still belong to the take
            pass
        self.monitor.tap(False)
        self.active = False

    def close(self):
        pass

