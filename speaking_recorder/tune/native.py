"""ctypes binding of ta_tune.dll (vocal-tune-engine, C ABI version 13).

The DLL holds every tune engine, the low-latency WASAPI monitor and the backing-track
capture. AutoTune tunes one stream (live fallback or a saved take); NativeMonitor runs the
whole live path in the DLL's audio thread; NativeCaptureAudio lets the recorder take the
monitor's samples; LoopbackCapture records what the other apps play (the MR).
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from pathlib import Path

# Levels shown in the app. MAX snaps to the key detected from the singing, so the
# voice jumps in bigger, more mechanical steps (the hard trap-vocal sound).
OFF, ON, MAX = 0, 1, 2
# Versions: VER1 = the original hard tune (engine 0); VER2 = gentle Classic tune (engine 1);
# VER3 = mode3, a mixed vocal chain (cleanup -> Classic tune -> mixing -> reverb/delay ->
# limiter, engine 2) whose ON/MAX presets are fixed inside the DLL.
VER1, VER2, VER3 = 1, 2, 3
ENGINES = {VER1: 0, VER2: 1, VER3: 2}
PRESETS = {
    (VER2, ON): dict(retune_ms=35.0, humanize=30.0, flex=30.0, hysteresis_cents=12.0, eps=0.10, ignore_vibrato=1),
    (VER2, MAX): dict(retune_ms=20.0, humanize=20.0, flex=20.0, hysteresis_cents=12.0, eps=0.10, ignore_vibrato=1),
}
DLL_VERSION = 13


_lib = None  # the loaded DLL, once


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
        return Path(sys._MEIPASS) / "tune" / "ta_tune.dll"
    return Path(__file__).resolve().parent / "ta_tune.dll"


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
        lib.ta_monitor_input_rms.restype = ctypes.c_float
        lib.ta_monitor_output_rms.restype = ctypes.c_float
        lib.ta_monitor_start_dual.argtypes = [ctypes.c_char_p, *lib.ta_monitor_start.argtypes]
        lib.ta_set_level.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        lib.ta_set_level_hint.argtypes = [ctypes.c_void_p, ctypes.c_float]
        lib.ta_loopback_start.argtypes = [ctypes.c_char_p, ctypes.c_int32]
        lib.ta_loopback_start_process.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_int32]
        lib.ta_loopback_start_time.restype = ctypes.c_double
        lib.ta_loopback_read.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        lib.ta_loopback_dropped.restype = ctypes.c_uint64
        lib.ta_set_out_of_key.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        lib.ta_monitor_set_out_of_key.argtypes = [ctypes.c_int32]
        lib.ta_monitor_tap_start_time.restype = ctypes.c_double
        lib.ta_monitor_tap_filled.restype = ctypes.c_uint64
        lib.ta_set_mix.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        lib.ta_monitor_set_mix.argtypes = [ctypes.c_int32]
        _lib = lib
    return _lib


def _bind(lib) -> None:
    """Declare the C signatures every version-6+ DLL has (the later additions are in
    _load). Tests also bind the version-6 and -7 baseline DLLs with it."""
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


def mix_level(level: int, mix: bool) -> int:
    """The DLL's mix level: the tune level's preset (MAX adds the delay), ON without tuning."""
    return (level or ON) if mix else 0


def available() -> bool:
    try:
        _load()
        return True
    except OSError:
        return False


class AutoTune:
    """One stream's pitch-correction state. Not thread-safe; one caller at a time."""

    def __init__(self, rate: int, level: int = ON, key=None, live: bool = True,
                 version: int = VER1, level_hint: float | None = None, out_of_key: bool = False,
                 mix: bool = False):
        """level_hint: voiced RMS (dBFS) to start mode3's AutoLevel from (VER3 only).
        out_of_key: with a key in use, a note outside it that is sung on pitch and held
        (about 60 ms) is kept instead of snapped into the key.
        mix: VER3's chain without its tuner after the tuned voice (VER1/VER2) or after the
        plain voice (VER3 at OFF); a tuning VER3 already is the mix."""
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
        if out_of_key:  # a new tuner starts strict
            self._lib.ta_set_out_of_key(self._handle, 1)
        if mix:
            self._lib.ta_set_mix(self._handle, mix_level(level, True))
        # Last: selecting the engine (and ta_reset) clears the hint.
        if (version == VER3 or mix) and level_hint is not None:
            self._lib.ta_set_level_hint(self._handle, level_hint)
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
        self._out_of_key = False  # what the running engine has; a new one starts strict
        self._mix = 0

    def start(self, input_name: str, output_name: str) -> None:
        self._start(self._lib.ta_monitor_start, input_name, output_name)

    def start_dual(self, input_name, output_name, mirror_name):
        self._start(self._lib.ta_monitor_start_dual, input_name, output_name, mirror_name)

    def _start(self, start, *names):
        self.stop()
        encoded = [name.encode() for name in names]
        error = ctypes.create_string_buffer(1024)
        failures = []
        # Exclusive input gives 3 ms buffers; it fails if another app holds the mic.
        for exclusive in (1, 0):
            if start(*encoded, exclusive, error, 1024):
                self.running = True
                self._out_of_key = self._mix = 0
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

    def set_tune(self, level: int, key, version: int = VER1, out_of_key: bool = False,
                 mix: bool = False) -> None:
        # Engine, preset and tune go out together: the DLL re-snaps VER1 if they arrive alone.
        # mode3 (VER3) has no preset to send: the tune level picks its ON/MAX chain.
        self._lib.ta_monitor_set_engine(ENGINES[version])
        params = _classic(version, level)
        if params is not None:
            self._lib.ta_monitor_set_classic(ctypes.byref(params))
        if out_of_key != self._out_of_key:
            self._lib.ta_monitor_set_out_of_key(int(out_of_key))
            self._out_of_key = out_of_key
        if mix_level(level, mix) != self._mix:
            self._mix = mix_level(level, mix)
            self._lib.ta_monitor_set_mix(self._mix)
        tonic, minor = key if key is not None else (-1, False)
        self._lib.ta_monitor_set_tune(level, tonic, int(minor))

    def key(self) -> int:
        return int(self._lib.ta_monitor_key())

    def input_rms(self):
        return float(self._lib.ta_monitor_input_rms())

    def output_rms(self):
        return float(self._lib.ta_monitor_output_rms())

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

    def tap_filled(self) -> int:
        """Silent frames the DLL put into the tap for frames the device lost."""
        return int(self._lib.ta_monitor_tap_filled())

    def tap_start_time(self) -> float | None:
        """time.perf_counter() at which the device captured the tap's first frame, or None."""
        value = float(self._lib.ta_monitor_tap_start_time())
        return value or None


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
        self.first_frame_time = None  # set by stop()
        self.filled_frames = 0  # set by stop(): silence put in for frames the device lost
        self._filled_at_start = 0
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
        self.first_frame_time = None
        self._filled_at_start = self.monitor.tap_filled()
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
        # The device's stamp of the take's first frame; lost frames came as silence, so the
        # whole take keeps this timeline.
        self.first_frame_time = self.monitor.tap_start_time()
        self.filled_frames = self.monitor.tap_filled() - self._filled_at_start
        self.monitor.tap(False)
        self.active = False

    def close(self):
        pass



class LoopbackCapture:
    """What every other app plays (the MR in a browser), from the DLL's process loopback.

    This app's own sound is left out, so the live monitor never leaks into it. 48 kHz
    stereo int16; frame k is ``start_time + k / RATE`` on time.perf_counter's clock, and
    stretches in which nothing plays come as silence. One capture at a time.
    """

    RATE = 48000
    CHANNELS = 2

    def __init__(self):
        self._lib = _load()
        self.start_time = 0.0

    def start(self) -> None:
        error = ctypes.create_string_buffer(512)
        if not self._lib.ta_loopback_start(error, 512):
            raise OSError(error.value.decode(errors="replace") or "MR 녹음을 시작할 수 없습니다.")
        self.start_time = float(self._lib.ta_loopback_start_time())

    def start_process(self, pid: int) -> None:
        error = ctypes.create_string_buffer(512)
        if not self._lib.ta_loopback_start_process(pid, error, 512):
            raise OSError(error.value.decode(errors="replace") or "앱 소리를 열 수 없습니다.")
        self.start_time = float(self._lib.ta_loopback_start_time())

    def read(self, max_frames: int = 9600) -> bytes:
        """Captured frames not read yet (also after stop), interleaved stereo int16."""
        buffer = (ctypes.c_int16 * (max_frames * self.CHANNELS))()
        frames = self._lib.ta_loopback_read(buffer, max_frames)
        return bytes(buffer)[: frames * 2 * self.CHANNELS]

    def alive(self) -> bool:
        return bool(self._lib.ta_loopback_running())

    def dropped(self) -> int:
        """Frames lost because nobody read them for 10 s."""
        return int(self._lib.ta_loopback_dropped())

    def stop(self) -> None:
        self._lib.ta_loopback_stop()
