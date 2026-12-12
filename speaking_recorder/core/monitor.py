"""Live microphone monitoring on its own duplex stream, independent of recording.

Monitoring never touches the recorder: if it glitches or fails, the recording
stream and WAV file are unaffected. It prefers WASAPI (low latency) even when the
recorder uses MME, by finding the same microphone under the WASAPI host.
"""

from __future__ import annotations

import threading
import time
from array import array
from collections import deque

from .devices import LOW_LATENCY_HOST, monitor_input
from .levels import PcmLevel, dbfs
from .pcm import audioop, peak16

# Voiced level a PortAudio-fallback mode3 tuner assumes at start: the chain's AutoLevel target.
FALLBACK_LEVEL_HINT_DBFS = -18.0


def mix(data: bytes, gain: float, channels: int) -> tuple[bytes, int]:
    """Apply gain with clipping, copy mono to every output channel; return input peak."""
    return _output(data, gain, channels), peak16(data)


def _output(data, gain, channels):
    if gain == 0:
        return bytes(len(data) * channels)
    if gain != 1:
        # Keep truncation towards zero. audioop.mul rounds negative fractions down.
        scaled = (int(sample * gain) for sample in memoryview(data).cast("h"))
        if abs(gain) > 1:
            scaled = (max(-32768, min(32767, value)) for value in scaled)
        data = array("h", scaled).tobytes()
    if channels == 1:
        return data
    if channels == 2:
        return audioop.tostereo(data, 2, 1, 1)
    return array("h", (v for v in memoryview(data).cast("h") for _ in range(channels))).tobytes()


class Monitor:
    """Route the microphone to an output with low latency; safe to toggle any time."""

    def __init__(self, audio, native=None):
        self.audio = audio
        # Optional tune.NativeMonitor: C++ WASAPI path (~27 ms instead of ~75 ms).
        # PortAudio below stays as the fallback when it cannot start.
        self.native = native
        self.using_native = False
        self._outputs = ()
        self._timeouts = 0
        self.stream = None
        self.input_level = PcmLevel()
        self.recent_peaks = deque()
        self.output_level = PcmLevel()
        self._gain = 1.0
        self.rate = 0
        self.autotune = 0  # tune.OFF / ON / MAX
        self.version = 1   # tune.VER1 / VER2 / VER3 (VER3 = mode3 vocal chain)
        self.key = None    # (tonic, minor) from the beat, or None = automatic
        self.out_of_key = False  # with a key: held notes outside it pass (tune.AutoTune)
        self.mix = False  # VER3's mixing/reverb after VER1/VER2 or the dry voice
        self.tuner = None  # replaced atomically; the callback reads it once per block
        self._peak = 0
        self._lock = threading.Lock()

    @property
    def gain(self) -> float:
        return self._gain

    @gain.setter
    def gain(self, value: float) -> None:
        self._gain = value
        if self.using_native:
            self.native.set_gain(value)

    @property
    def active(self) -> bool:
        if self.using_native:
            return self.native.alive() and self.native.info().wait_timeouts == self._timeouts
        return self.stream is not None and bool(self.stream.active)

    @property
    def open_outputs(self) -> tuple[str, ...]:
        """Only successfully started streams own a route, independent of UI selection."""
        return self._outputs if self.active else ()

    @property
    def latency_ms(self) -> int:
        """Estimated software latency (excludes USB/ADC/DAC hardware), incl. the tuner.
        VER1's tuner delay is fixed. VER2/VER3 (Classic) delay the voice by m .. P + m
        frames (P = the voice's period), about P/2 + m on average: half the live period is
        added; while no pitch is detected only m is known (see latency_is_minimum)."""
        if self.using_native:
            info = self.native.info()
            frames, _ = self._tuner_frames(info)
            return round(info.estimate_ms + 1000 * frames / info.sample_rate)
        try:
            return round(sum(self.stream.latency) * 1000)
        except Exception:
            return 0

    @property
    def latency_is_minimum(self) -> bool:
        """True when latency_ms is only a floor (VER2/VER3 with no voice detected yet)."""
        return self.using_native and self._tuner_frames(self.native.info())[1]

    def _tuner_frames(self, info):
        """(average tuner delay in frames, whether the voice period was unknown)."""
        if not self.autotune:
            return 0, False
        frames = info.tuner_latency_frames
        if self.version == 1:
            return frames, False
        detected = self.native.pitch()[0]
        if detected > 0:
            return frames + info.sample_rate / detected / 2, False
        return frames, True

    def notes_in_use(self):
        """Key the tuner snaps to (major tonic), -1 = chromatic, None = tuner off."""
        if not self.autotune:
            return None
        if self.using_native:
            return self.native.key()
        tuner = self.tuner
        return tuner.notes_in_use() if tuner is not None else None

    def pitch(self):
        """(detected Hz, target Hz, confidence) of the live voice, or None if not analysed."""
        if self.using_native:
            return self.native.pitch()
        tuner = self.tuner  # the PortAudio fallback only analyses while tuning
        return tuner.state() if tuner is not None else None

    def capture_audio(self, base):
        """Recorder input while the native monitor owns the mic, else None."""
        if self.using_native and self.native.exclusive_input:
            from ..tune import NativeCaptureAudio

            return NativeCaptureAudio(base, self.native)
        return None

    def input_db(self):
        if self.using_native:
            return dbfs(self.native.input_rms())
        return self.input_level.db

    def peak_db(self):
        return dbfs(max((p for _, p in self.recent_peaks), default=0))

    def output_db(self):
        if self.using_native:
            return dbfs(self.native.output_rms())
        return self.output_level.db

    def take_peak(self) -> float:
        """Highest input level (0.0–1.0) since the last call."""
        if self.using_native:
            peak = self.native.peak()
        else:
            with self._lock:
                peak, self._peak = self._peak / 32768, 0
        now = time.monotonic()
        self.recent_peaks.append((now, peak))
        while self.recent_peaks[0][0] < now - 3:
            self.recent_peaks.popleft()
        return peak

    def start(self, device: int, output: int, mirror: int | None = None) -> None:
        self.stop()
        self.input_level = PcmLevel()
        self.recent_peaks = deque()
        self.output_level = PcmLevel()
        source = monitor_input(self.audio, device)
        devices = self.audio.query_devices()
        targets = tuple(devices[i]["name"].strip() for i in (output, mirror) if i is not None)
        if mirror is not None and self.native is None:
            raise OSError("동시 출력에는 Windows 튠 엔진이 필요합니다.")
        if self.native is not None:
            try:
                names = (devices[source]["name"].strip(), *targets)
                if mirror is None:
                    self.native.start(*names)
                else:
                    self.native.start_dual(*names)
            except OSError:
                if mirror is not None:
                    raise
                pass  # fall back to PortAudio below
            else:
                self.using_native = True
                try:
                    info = self.native.info()
                    self._timeouts, self.rate = info.wait_timeouts, info.sample_rate
                    if mirror is None:
                        self.native.set_gain(self._gain)
                    self.set_autotune(self.autotune, self.key, self.version, self.out_of_key, self.mix)
                    if mirror is not None:
                        self.native.set_gain(self._gain)
                except Exception:
                    self.stop()
                    raise
                self._outputs = targets
                return
        hosts = self.audio.query_hostapis()
        out_info = devices[output]
        channels = max(1, min(2, out_info["max_output_channels"]))
        extra = None
        if hosts[out_info["hostapi"]]["name"] == LOW_LATENCY_HOST and hasattr(
            self.audio, "WasapiSettings"
        ):
            # Shared-mode WASAPI only accepts the mixer rate unless converting.
            settings = self.audio.WasapiSettings(auto_convert=True)
            extra = (settings, settings)
        rates = [
            int(round(out_info["default_samplerate"])),
            int(round(devices[source]["default_samplerate"])),
            48000,
            44100,
        ]

        def callback(indata, outdata, _frames, _time, _status):
            try:
                data = bytes(indata)
                self.input_level.push(data, _frames, rate)
                tuner = self.tuner
                if tuner is None:
                    data, peak = mix(data, self._gain, channels)
                else:
                    # Judge clipping before the tuner and its limiter.
                    peak = peak16(data)
                    data = _output(tuner.process(data), self._gain, channels)
                outdata[:] = data
                self.output_level.push(data, _frames, rate)
                with self._lock:
                    self._peak = max(self._peak, peak)
            except Exception:
                outdata[:] = bytes(len(outdata))

        failures = []
        for rate in dict.fromkeys(r for r in rates if r > 0):
            try:
                stream = self.audio.RawStream(
                    device=(source, output),
                    samplerate=rate,
                    channels=(1, channels),
                    dtype="int16",
                    latency="low",
                    callback=callback,
                    extra_settings=extra,
                )
                try:
                    stream.start()
                except Exception:
                    stream.close()
                    raise
            except Exception as exc:
                failures.append(f"{rate}Hz: {exc}")
                continue
            self.stream, self.rate = stream, rate
            try:
                self.set_autotune(self.autotune, self.key, self.version, self.out_of_key, self.mix)
            except Exception:
                self.stop()  # never leave the untuned voice playing behind a failed start
                raise
            self._outputs = targets
            return
        raise RuntimeError(
            "모니터링을 시작할 수 없습니다. 출력 장치를 바꾸거나 다른 앱의 사용 여부를 "
            "확인하세요.\n" + "\n".join(failures)
        )

    def set_autotune(self, level: int, key=None, version: int = 1, out_of_key: bool = False,
                     mix: bool = False) -> None:
        """Set live pitch correction level and key; adds the tuner's fixed delay while on.
        mix also processes level OFF (SELF: VER3 at OFF). On failure the previous settings
        stay in effect."""
        if self.using_native:
            self.native.set_tune(level, key, version, out_of_key, mix)
        elif self.stream is not None and (level or mix):
            from .. import tune

            # Each change builds a fresh tuner here, restarting mode3's AutoLevel; start it at
            # its target level (0 dB gain, like a fresh native monitor). Other versions ignore it.
            hint = FALLBACK_LEVEL_HINT_DBFS if version == tune.VER3 or mix else None
            self.tuner = tune.AutoTune(self.rate, level, key, version=version, level_hint=hint,
                                       out_of_key=out_of_key, mix=mix)
        else:
            self.tuner = None
        self.autotune, self.key, self.version, self.out_of_key, self.mix = level, key, version, out_of_key, mix

    def stop(self) -> None:
        self._outputs = ()
        if self.using_native:
            self.native.stop()
            self.using_native = False
        stream, self.stream = self.stream, None
        self.tuner = None
        if stream is None:
            return
        for action in (stream.stop, stream.close):
            try:
                action()
            except Exception:
                pass
