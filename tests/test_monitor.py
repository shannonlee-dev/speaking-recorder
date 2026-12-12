"""Live monitoring routing and mixing with a simulated PortAudio."""

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from speaking_recorder.core.devices import monitor_input, output_choices
from speaking_recorder.core.monitor import Monitor, mix


def device(name, host, inputs=0, outputs=0, rate=44100):
    return {"name": name, "hostapi": host, "max_input_channels": inputs,
            "max_output_channels": outputs, "default_samplerate": rate}


class DuplexAudio:
    """MME + WASAPI layout as seen on a PC with a USB headset."""

    def __init__(self, fail_rates=()):
        self.fail_rates = set(fail_rates)
        self.opened = []
        self.devices = [
            device("마이크(USB Advanced Audio Device", 0, inputs=2),          # 0 MME, truncated
            device("스피커(USB Advanced Audio Device", 0, outputs=2),        # 1
            device("Realtek Digital Output(Realtek(R) Audio)", 1, outputs=2, rate=48000),  # 2
            device("스피커(USB Advanced Audio Device)", 1, outputs=2, rate=48000),       # 3
            device("마이크(USB Advanced Audio Device)", 1, inputs=2, rate=48000),        # 4
        ]

    def query_devices(self, index=None, kind=None):
        return self.devices if index is None else self.devices[index]

    def query_hostapis(self):
        return [{"name": "MME", "default_output_device": 1},
                {"name": "Windows WASAPI", "default_output_device": 2}]

    def WasapiSettings(self, auto_convert=False):
        return ("wasapi", auto_convert)

    def RawStream(self, **kwargs):
        if kwargs["samplerate"] in self.fail_rates:
            raise OSError("Invalid sample rate")
        owner = self

        class Stream:
            active = False

            def start(self):
                self.active = True

            def stop(self):
                self.active = False

            def close(self):
                owner.closed = True

            def feed(self, pcm):
                out = bytearray(len(pcm) * kwargs["channels"][1])
                kwargs["callback"](pcm, out, len(pcm) // 2, None, None)
                return bytes(out)

        stream = Stream()
        self.opened.append((kwargs, stream))
        return stream


class MonitoringTests(unittest.TestCase):
    def test_mme_microphone_is_monitored_through_its_wasapi_twin(self):
        audio = DuplexAudio()
        self.assertEqual(monitor_input(audio, 0), 4)
        outputs, preferred = output_choices(audio, 0)
        self.assertEqual([i for i, _ in outputs], [2, 3])
        self.assertEqual(preferred, 3, "headset output should win over the default speaker")
        self.assertIn("마이크와 같은 장치", dict(outputs)[3])

    def test_mix_applies_gain_clips_and_duplicates_to_stereo(self):
        pcm = struct.pack("<hhh", 1000, -20000, 30000)
        data, peak = mix(pcm, 1.5, 2)
        self.assertEqual(peak, 30000)
        self.assertEqual(struct.unpack("<6h", data), (1500, 1500, -30000, -30000, 32767, 32767))
        mono, _ = mix(pcm, 0.0, 1)
        self.assertEqual(mono, bytes(6))

    def test_start_uses_low_latency_duplex_and_falls_back_on_rate(self):
        audio = DuplexAudio(fail_rates={48000})
        monitor = Monitor(audio)
        monitor.start(0, 3)
        kwargs, stream = audio.opened[-1]
        self.assertEqual(kwargs["device"], (4, 3))
        self.assertEqual(kwargs["latency"], "low")
        self.assertEqual(kwargs["channels"], (1, 2))
        self.assertEqual(kwargs["extra_settings"][0], ("wasapi", True))
        self.assertEqual(monitor.rate, 44100)
        self.assertTrue(monitor.active)
        monitor.gain = 0.5
        out = stream.feed(struct.pack("<h", 16384))
        self.assertEqual(struct.unpack("<2h", out), (8192, 8192))
        self.assertAlmostEqual(monitor.input_db(), -6.0206, places=3)
        self.assertAlmostEqual(monitor.output_db(), -12.0412, places=3)
        self.assertAlmostEqual(monitor.take_peak(), 0.5)
        self.assertAlmostEqual(monitor.peak_db(), -6.0206, places=3)
        self.assertEqual(monitor.take_peak(), 0.0)
        monitor.stop()
        self.assertFalse(monitor.active)

    def test_start_stops_the_stream_when_the_tuner_cannot_be_built(self):
        from unittest.mock import patch

        audio = DuplexAudio()
        monitor = Monitor(audio)
        monitor.autotune = 1
        with patch("speaking_recorder.tune.AutoTune", side_effect=OSError("rate rejected")):
            with self.assertRaises(OSError):
                monitor.start(0, 3)
        _, stream = audio.opened[-1]
        self.assertFalse(stream.active, "no untuned voice may keep playing")
        self.assertFalse(monitor.active)

    def test_failed_tune_change_keeps_the_previous_level(self):
        from unittest.mock import patch

        monitor = Monitor(DuplexAudio())
        monitor.start(0, 3)
        with patch("speaking_recorder.tune.AutoTune", side_effect=OSError("rate rejected")):
            with self.assertRaises(OSError):
                monitor.set_autotune(2, (9, True))
        self.assertEqual(monitor.autotune, 0)
        self.assertIsNone(monitor.key)
        monitor.stop()

    def test_clipping_peak_is_the_raw_input_before_the_tuner(self):
        """mode3's limiter keeps its output under -1 dBFS; the clipping warning must still
        see the input clip, so the peak is taken before the tuner and the gain."""
        from unittest.mock import MagicMock, patch

        quieter = MagicMock()
        quieter.process.side_effect = lambda data: struct.pack(
            f"<{len(data) // 2}h", *(v // 4 for v in struct.unpack(f"<{len(data) // 2}h", data)))
        audio = DuplexAudio()
        monitor = Monitor(audio)
        monitor.start(0, 3)
        _, stream = audio.opened[-1]
        with patch("speaking_recorder.tune.AutoTune", return_value=quieter):
            monitor.set_autotune(1, version=3)
        monitor.gain = 0.5
        out = stream.feed(struct.pack("<2h", 32000, -100))
        self.assertEqual(struct.unpack("<4h", out)[:2], (4000, 4000))  # tuned and scaled
        self.assertAlmostEqual(monitor.take_peak(), 32000 / 32768)
        monitor.stop()

    def test_monitor_reports_only_open_endpoints_and_closes_failed_streams(self):
        from unittest.mock import Mock

        audio = DuplexAudio()
        monitor = Monitor(audio)
        monitor.start(0, 3)
        self.assertEqual(monitor.open_outputs, (audio.devices[3]["name"],))
        audio.opened[-1][1].active = False
        self.assertEqual(monitor.open_outputs, ())
        monitor.stop()
        failed = Mock()
        failed.start.side_effect = OSError("busy")
        audio.RawStream = Mock(return_value=failed)
        with self.assertRaises(RuntimeError):
            monitor.start(0, 3)
        self.assertEqual(failed.close.call_count, audio.RawStream.call_count)
        self.assertEqual(monitor.open_outputs, ())

    def test_gain_preserves_signed_truncation_and_full_scale_peak(self):
        pcm = struct.pack("<7h", -32768, -101, -1, 0, 1, 101, 32767)
        for gain in (0, .35, 1, 1.5):
            for channels in (1, 2):
                expected = [max(-32768, min(32767, int(v * gain)))
                            for v in struct.unpack("<7h", pcm) for _ in range(channels)]
                out, peak = mix(pcm, gain, channels)
                self.assertEqual(out, struct.pack(f"<{len(expected)}h", *expected))
                self.assertEqual(peak, 32768)

    def test_start_reports_every_failed_rate(self):
        monitor = Monitor(DuplexAudio(fail_rates={48000, 44100}))
        with self.assertRaises(RuntimeError) as caught:
            monitor.start(0, 3)
        self.assertIn("48000Hz", str(caught.exception))
        self.assertFalse(monitor.active)


    @unittest.skipUnless(sys.platform == "win32", "native Windows DLL")
    def test_live_autotune_runs_inside_the_monitor_callback(self):
        audio = DuplexAudio()
        monitor = Monitor(audio)
        monitor.start(0, 3)
        _, stream = audio.opened[-1]
        monitor.set_autotune(2)
        self.assertIsNotNone(monitor.tuner)
        impulse = struct.pack("<h", 20000) + bytes(2 * 2047)
        out = stream.feed(impulse)  # stereo, so 4 bytes per frame
        left = struct.unpack(f"<{len(out) // 2}h", out)[0::2]
        self.assertEqual(left[0], 0, "tuned path is delayed by the tuner latency")
        monitor.set_autotune(0)  # level 0 is the dry voice, undelayed
        out = stream.feed(impulse)
        self.assertEqual(struct.unpack("<h", out[:2])[0], 20000)
        monitor.stop()
        self.assertIsNone(monitor.tuner)

    def test_portaudio_self_listening_is_dry(self):
        from unittest.mock import patch

        from speaking_recorder import tune

        made = []

        class FakeTune:
            def __init__(self, rate, level=1, key=None, live=True, version=1, level_hint=None,
                         out_of_key=False, mix=False):
                made.append(dict(level=level, version=version))

            def process(self, pcm):
                return pcm

        audio = DuplexAudio()
        monitor = Monitor(audio)
        with patch.object(tune, "AutoTune", FakeTune):
            monitor.start(0, 3)
            self.assertIsNone(monitor.tuner)  # level 0 (SELF): no processing at all
            monitor.set_autotune(tune.ON, None, tune.VER2)
            self.assertEqual(made[-1], dict(level=tune.ON, version=tune.VER2))
            monitor.set_autotune(tune.OFF)
            self.assertIsNone(monitor.tuner)
        self.assertEqual(len(made), 1)
        monitor.stop()


class FakeNative:
    """Stands in for tune.NativeMonitor (the C++ WASAPI engine)."""

    def __init__(self, fail=False, exclusive=True):
        self.fail, self.exclusive_input = fail, exclusive
        self.running = False
        self.calls = []
        self.captured = [struct.pack("<3h", 1, 2, 3), struct.pack("<2h", 4, 5)]
        self.timeouts = 0
        self.tap_start = 0.0  # the DLL's device stamp of the tap's first frame; 0 = none
        self.filled = 0

    def start(self, input_name, output_name):
        self.calls.append(("start", input_name, output_name))
        if self.fail:
            raise OSError("no exclusive")
        self.running = True

    def stop(self):
        self.running = False

    def set_gain(self, gain):
        self.calls.append(("gain", gain))

    def set_tune(self, level, key, version=1, out_of_key=False, mix=False):
        self.calls.append(("tune", level, key, version) + (("out of key",) if out_of_key else ())
                          + (("mix",) if mix else ()))

    def key(self):
        return 0

    def peak(self):
        return 0.5

    def pitch(self):
        return (196.0, 196.0, 0.95)

    def info(self):
        return type("Info", (), dict(wait_timeouts=self.timeouts, sample_rate=48000, estimate_ms=16.0,
                                     tuner_latency_frames=144))()

    def alive(self):
        return self.running

    def tap(self, on):
        self.calls.append(("tap", on))

    def read(self, max_frames=4096):
        return self.captured.pop(0) if self.captured else b""

    def tap_start_time(self):
        return self.tap_start or None

    def tap_filled(self):
        return self.filled


class _RecordingLib:
    """Stands in for the loaded DLL under tune.NativeMonitor; records every C call."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if not name.startswith("ta_"):
            raise AttributeError(name)

        def call(*args):
            self.calls.append((name,) + args)
            return 1 if name == "ta_monitor_start" else 0

        setattr(self, name, call)
        return call


class NativeMonitorPathTests(unittest.TestCase):
    def test_native_gate_is_never_switched_on(self):
        # The DLL's gate starts off with every engine; the app no longer touches it.
        native = FakeNative()
        monitor = Monitor(DuplexAudio(), native=native)
        monitor.start(0, 3)
        monitor.set_autotune(0, None, 3)  # SELF
        self.assertFalse(hasattr(monitor, "set_gate"))
        self.assertEqual([c for c in native.calls if c[0] == "gate"], [])
        monitor.stop()

    def test_out_of_key_mode_reaches_the_engine_and_survives_a_restart(self):
        native = FakeNative()
        monitor = Monitor(DuplexAudio(), native)
        monitor.start(0, 3)
        monitor.set_autotune(1, (4, True), 2, out_of_key=True)
        self.assertEqual(native.calls[-1], ("tune", 1, (4, True), 2, "out of key"))
        monitor.stop()
        monitor.start(0, 3)  # e.g. another output: the mode comes back with the engine
        self.assertEqual(native.calls[-1], ("tune", 1, (4, True), 2, "out of key"))
        monitor.set_autotune(1, (4, True), 2)
        self.assertEqual(native.calls[-1], ("tune", 1, (4, True), 2))
        monitor.stop()

    def test_native_engine_is_preferred_and_controlled(self):
        native = FakeNative()
        monitor = Monitor(DuplexAudio(), native)
        monitor.start(0, 3)
        self.assertTrue(monitor.using_native)
        self.assertEqual(native.calls[0], ("start", "마이크(USB Advanced Audio Device)",
                                           "스피커(USB Advanced Audio Device)"))
        self.assertEqual(DuplexAudio().opened, [])
        monitor.gain = 0.3
        monitor.set_autotune(2, (9, True))
        self.assertIn(("gain", 0.3), native.calls)
        self.assertIn(("tune", 2, (9, True), 1), native.calls)
        self.assertEqual(monitor.latency_ms, 19)  # 16 ms buffers + 3.0 ms tuner
        self.assertEqual(monitor.notes_in_use(), 0)
        self.assertEqual(monitor.pitch(), (196.0, 196.0, 0.95))
        self.assertTrue(monitor.active)
        native.timeouts = 1  # the engine stalled (device unplugged)
        self.assertFalse(monitor.active)
        monitor.stop()
        self.assertFalse(native.running)

    def test_classic_latency_counts_half_the_voice_period(self):
        """VER2/VER3 (Classic) delay the voice by m .. P + m frames, about P/2 + m on average:
        the estimate adds half the live voice's period, and is only a floor without one."""
        native = FakeNative()
        info = native.info
        native.info = lambda: type("Info", (), dict(vars(type(info())), tuner_latency_frames=8))()
        monitor = Monitor(DuplexAudio(), native)
        monitor.start(0, 3)
        native.pitch = lambda: (98.0, 98.0, 0.9)  # P = 489.8 frames at 48 kHz
        monitor.set_autotune(1, None, 2)
        self.assertEqual(monitor.latency_ms, 21)  # 16 + (8 + 244.9) / 48
        self.assertFalse(monitor.latency_is_minimum)
        native.pitch = lambda: (0.0, 0.0, 0.0)  # not singing: only the fixed part is known
        self.assertEqual(monitor.latency_ms, 16)  # 16 + 8 / 48
        self.assertTrue(monitor.latency_is_minimum)
        monitor.set_autotune(1, None, 1)  # VER1: fixed delay, unchanged figure
        native.info = info
        native.pitch = lambda: (98.0, 98.0, 0.9)
        self.assertEqual(monitor.latency_ms, 19)  # 16 + 144 / 48
        self.assertFalse(monitor.latency_is_minimum)
        monitor.set_autotune(0, None, 2)  # tuning off: no tuner delay
        self.assertEqual(monitor.latency_ms, 16)
        self.assertFalse(monitor.latency_is_minimum)
        monitor.stop()

    def test_version_reaches_native_and_portaudio(self):
        from unittest.mock import patch

        native = FakeNative()
        monitor = Monitor(DuplexAudio(), native)
        monitor.start(0, 3)
        monitor.set_autotune(2, None, 3)
        self.assertEqual(native.calls[-1], ("tune", 2, None, 3))
        self.assertEqual(monitor.version, 3)
        monitor.start(0, 3)  # restart re-sends level, key and version
        self.assertEqual(native.calls[-1], ("tune", 2, None, 3))
        monitor.stop()

        monitor = Monitor(DuplexAudio(), FakeNative(fail=True))
        monitor.start(0, 3)
        with patch("speaking_recorder.tune.AutoTune") as tuner:
            monitor.set_autotune(2, (9, True), 3)
            # A fresh mode3 tuner here restarts its AutoLevel: start it at the target level.
            tuner.assert_called_once_with(monitor.rate, 2, (9, True), version=3, level_hint=-18.0,
                                          out_of_key=False, mix=False)
            tuner.reset_mock()
            monitor.stop()
            monitor.start(0, 3)
            tuner.assert_called_once_with(monitor.rate, 2, (9, True), version=3, level_hint=-18.0,
                                          out_of_key=False, mix=False)
            tuner.reset_mock()
            monitor.set_autotune(1, None, 2)
            tuner.assert_called_once_with(monitor.rate, 1, None, version=2, level_hint=None,
                                          out_of_key=False, mix=False)
        monitor.stop()

    def test_ver3_selects_mode3_engine_without_classic_preset(self):
        """VER3 = mode3 (engine 2, presets inside the DLL); VER2 still sends its Classic preset."""
        from unittest.mock import patch

        from speaking_recorder import tune
        from speaking_recorder.tune import native as binding

        lib = _RecordingLib()
        with patch.object(binding, "_load", return_value=lib):
            native = tune.NativeMonitor()
        monitor = Monitor(DuplexAudio(), native)
        monitor.start(0, 3)
        self.assertTrue(monitor.using_native)
        del lib.calls[:]
        monitor.set_autotune(2, (9, True), 3)
        self.assertEqual(lib.calls, [("ta_monitor_set_engine", 2), ("ta_monitor_set_tune", 2, 9, 1)])
        del lib.calls[:]
        monitor.set_autotune(1, None, 2)
        self.assertEqual([c[0] for c in lib.calls],
                         ["ta_monitor_set_engine", "ta_monitor_set_classic", "ta_monitor_set_tune"])
        self.assertEqual(lib.calls[0], ("ta_monitor_set_engine", 1))
        monitor.stop()

    def test_falls_back_to_portaudio_when_native_fails(self):
        audio = DuplexAudio()
        monitor = Monitor(audio, FakeNative(fail=True))
        monitor.start(0, 3)
        self.assertFalse(monitor.using_native)
        self.assertTrue(monitor.active)
        self.assertEqual(len(audio.opened), 1)
        self.assertIsNone(monitor.capture_audio(audio))

    def test_recorder_reads_every_captured_sample_through_the_tap(self):
        native = FakeNative()
        monitor = Monitor(DuplexAudio(), native)
        monitor.start(0, 3)
        tap_audio = monitor.capture_audio(DuplexAudio())
        self.assertEqual(tap_audio.query_devices(0, "input")["default_samplerate"], 48000)
        with self.assertRaises(ValueError):
            tap_audio.check_input_settings(device=0, channels=1, dtype="int16", samplerate=44100)
        received = []
        stream = tap_audio.RawInputStream(callback=lambda data, frames, t, status: received.append(data))
        stream.start()
        stream.stop()  # stop drains whatever is left
        self.assertEqual(b"".join(received), struct.pack("<5h", 1, 2, 3, 4, 5))
        self.assertEqual([c for c in native.calls if c[0] == "tap"], [("tap", True), ("tap", False)])

if __name__ == "__main__":
    unittest.main()


class DualMonitorTests(unittest.TestCase):
    def test_one_native_start_for_both_and_no_silent_fallback(self):
        from unittest.mock import Mock
        audio = DuplexAudio()
        monitor = Monitor(audio)
        monitor.native = FakeNative()
        monitor.native.start_dual = Mock()
        monitor.start(4, 3, 2)
        monitor.native.start_dual.assert_called_once_with(*(audio.devices[i]["name"] for i in (4, 3, 2)))
        monitor.native.start_dual.side_effect = OSError("cable unavailable")
        with self.assertRaises(OSError):
            monitor.start(4, 3, 2)
        self.assertFalse(audio.opened)
