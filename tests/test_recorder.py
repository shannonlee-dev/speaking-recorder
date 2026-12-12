"""Real WAV/filesystem tests; only the microphone hardware is simulated."""

import math
import struct
import sys
import time
import unittest
import wave
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from speaking_recorder.config import load_settings, save_settings
from speaking_recorder.core.devices import microphone_choices
from speaking_recorder.core.recorder import Recorder
from speaking_recorder.core.wav import WaveSink, reserve_recording


class FakeAudio:
    """PortAudio boundary: hardware unavailable in headless unit tests."""

    def __init__(
        self,
        rate=48000,
        disconnect=False,
        start_error=False,
        chunks=None,
        status=False,
        tail=b"\xde\x00",
    ):
        self.rate = rate
        self.disconnect = disconnect
        self.start_error = start_error
        self.chunks = chunks if chunks is not None else [struct.pack("<hhh", 1000, -1000, 0)]
        self.status = status
        self.tail = tail
        self.stream = None
        self.default = type("Default", (), {"device": (0, 1)})()

    def query_devices(self, device=None, kind=None):
        info = {
            "name": "Test microphone",
            "hostapi": 0,
            "max_input_channels": 1,
            "default_samplerate": self.rate,
        }
        return [info] if device is None else info

    def query_hostapis(self):
        return [{"name": "Test API"}]

    def check_input_settings(self, **kwargs):
        if kwargs["samplerate"] != self.rate:
            raise ValueError("Unsupported rate")

    def RawInputStream(self, **kwargs):
        if kwargs["dtype"] != "int16" or kwargs["channels"] != 1:
            raise AssertionError("PCM16 mono required")
        owner = self

        class Stream:
            active = False

            def start(self):
                if owner.start_error:
                    raise OSError("Microphone access denied")
                self.active = True
                for chunk in owner.chunks:
                    kwargs["callback"](chunk, len(chunk) // 2, None, owner.status)
                if owner.disconnect:
                    self.active = False

            def stop(self):
                if self.active:
                    # A callback can finish while stop waits for the stream.
                    kwargs["callback"](owner.tail, len(owner.tail) // 2, None, False)
                self.active = False

            def close(self):
                self.active = False

        self.stream = Stream()
        return self.stream


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def wait_event(self, recorder, kind):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            event = recorder.events.get(timeout=4)
            if event[0] == kind:
                return event[1]
        self.fail(f"Missing {kind} event")

    def finish(self, recorder):
        recorder.stop()
        result = self.wait_event(recorder, "finished")
        recorder.thread.join(3)
        self.assertFalse(recorder.thread.is_alive())
        return result

    def test_stop_wakes_waiting_writer_and_preserves_last_callback(self):
        import queue
        import threading
        from unittest.mock import patch

        waiting = threading.Event()

        class Blocks(queue.Queue):
            def get(self, block=True, timeout=None):
                if block and self.empty():
                    waiting.set()
                    return super().get(timeout=3)
                return super().get(block, timeout)

        recorder = Recorder(FakeAudio(chunks=[]))
        with patch("speaking_recorder.core.recorder.queue.Queue", Blocks):
            recorder.start(self.root, 0)
            self.wait_event(recorder, "started")
            self.assertTrue(waiting.wait(2))
            recorder.stop()
            recorder.thread.join(1)
            woke = not recorder.thread.is_alive()
            result = self.wait_event(recorder, "finished")
        self.assertTrue(woke, "stop must wake the writer without a queue timeout")
        self.assertTrue(result.playable)
        with wave.open(str(result.path), "rb") as audio:
            self.assertEqual(audio.readframes(2), b"\xde\x00")

    def test_unique_names_never_overwrite_and_use_start_date(self):
        stamp = datetime(2026, 11, 15, 23, 59, 59)
        paths = []
        for _ in range(3):
            path, file = reserve_recording(self.root, stamp)
            file.write(b"keep")
            file.close()
            paths.append(path)
        self.assertEqual(len(set(paths)), 3)
        self.assertEqual(paths[0].name, "23h59m_Speaking_20261115_235959.wav")
        self.assertEqual(paths[0].parent.name, "2026-11-15")
        self.assertTrue(all(p.read_bytes() == b"keep" for p in paths))

    def test_microphone_choices_hide_duplicate_drivers_and_mark_default(self):
        class DeviceList:
            default = type("Default", (), {"device": (0, 1)})()

            def query_hostapis(self):
                return [
                    {"name": "MME", "default_input_device": 0},
                    {"name": "Windows WASAPI", "default_input_device": 3},
                    {"name": "Windows WDM-KS", "default_input_device": 4},
                ]

            def query_devices(self):
                return [
                    {
                        "name": "마이크(USB Advanced Audio Device)",
                        "hostapi": 0,
                        "max_input_channels": 2,
                    },
                    {
                        "name": "머리에 거는 수화기(JBL Tour Pro 3)",
                        "hostapi": 0,
                        "max_input_channels": 1,
                    },
                    {
                        "name": "머리에 거는 수화기(JBL Tour Pro 3)",
                        "hostapi": 1,
                        "max_input_channels": 1,
                    },
                    {
                        "name": "마이크(USB Advanced Audio Device)",
                        "hostapi": 1,
                        "max_input_channels": 2,
                    },
                    {"name": "연결 안 된 마이크", "hostapi": 2, "max_input_channels": 2},
                ]

        choices, default = microphone_choices(DeviceList())
        self.assertEqual(default, 0)
        self.assertEqual(choices, [(0, "USB 마이크 (기본)"), (1, "JBL Tour Pro 3 마이크")])

    def test_settings_persist_and_corruption_is_reported(self):
        config = self.root / "settings.json"
        folder = self.root / "한글 녹음 폴더"
        save_settings(config, folder)
        self.assertEqual(load_settings(config), (folder, None))
        config.write_text("{broken", encoding="utf-8")
        path, warning = load_settings(config)
        self.assertIsNone(path)
        self.assertTrue(warning)

    def test_old_gate_key_is_ignored(self):
        config = self.root / "song-settings.json"
        config.write_text('{"noise_gate": false}', encoding="utf-8")  # from the removed switch
        self.assertEqual(load_settings(config), (None, None))  # default folder, no warning
        folder = self.root / "노래 폴더"
        save_settings(config, folder)
        self.assertEqual(load_settings(config), (folder, None))

    def test_recording_drains_final_callback_and_repeated_runs(self):
        rec = Recorder(FakeAudio())
        paths = []
        for _ in range(3):
            rec.start(self.root, 0)
            self.wait_event(rec, "started")
            with self.assertRaises(RuntimeError):
                rec.start(self.root, 0)
            result = self.finish(rec)
            self.assertFalse(result.error)
            paths.append(result.path)
            with wave.open(str(result.path), "rb") as audio:
                self.assertEqual(
                    (
                        audio.getnchannels(),
                        audio.getsampwidth(),
                        audio.getframerate(),
                        audio.getnframes(),
                    ),
                    (1, 2, 48000, 4),
                )
                self.assertEqual(audio.getcomptype(), "NONE")
                self.assertEqual(audio.readframes(4), struct.pack("<hhhh", 1000, -1000, 0, 222))
        self.assertEqual(len(set(paths)), 3)

    def test_unsupported_48khz_uses_native_rate(self):
        rec = Recorder(FakeAudio(rate=44100))
        rec.start(self.root, 0)
        info = self.wait_event(rec, "started")
        self.assertEqual(info["rate"], 44100)
        result = self.finish(rec)
        with wave.open(str(result.path), "rb") as audio:
            self.assertEqual(audio.getframerate(), 44100)

    def test_disconnect_preserves_already_received_pcm(self):
        rec = Recorder(FakeAudio(disconnect=True))
        rec.start(self.root, 0)
        result = self.wait_event(rec, "finished")
        rec.thread.join(3)
        self.assertTrue(result.error)
        with wave.open(str(result.path), "rb") as audio:
            self.assertEqual(audio.readframes(3), struct.pack("<hhh", 1000, -1000, 0))

    def test_permission_error_leaves_no_empty_recording(self):
        rec = Recorder(FakeAudio(start_error=True))
        rec.start(self.root, 0)
        result = self.wait_event(rec, "finished")
        rec.thread.join(3)
        self.assertTrue(result.error)
        self.assertIsNone(result.path)
        self.assertEqual(list(self.root.rglob("*.wav")), [])

    def test_disk_write_failure_preserves_complete_previous_frames(self):
        path, file = reserve_recording(self.root, datetime.now())
        sink = WaveSink(file, 48000)
        sink.write(struct.pack("<hh", 10, 20))
        original = sink.wav.writeframesraw

        def failed_write(data):
            original(data[:2])
            raise OSError("Disk full")

        sink.wav.writeframesraw = failed_write
        with self.assertRaises(OSError):
            sink.write(struct.pack("<hh", 30, 40))
        sink.close()
        with wave.open(str(path), "rb") as audio:
            self.assertEqual(audio.getnframes(), 2)
            self.assertEqual(audio.readframes(100), struct.pack("<hh", 10, 20))

    def test_30_seconds_pcm_roundtrip_has_no_missing_or_changed_samples(self):
        cycle = struct.pack(
            "<480h", *(int(16000 * math.sin(2 * math.pi * i / 480)) for i in range(480))
        )
        chunk = cycle * 30
        rec = Recorder(FakeAudio(chunks=[chunk] * 100, tail=b""))
        rec.start(self.root, 0)
        self.wait_event(rec, "started")
        result = self.finish(rec)
        self.assertFalse(result.error)
        with wave.open(str(result.path), "rb") as audio:
            self.assertEqual(audio.getnframes(), 1440000)
            self.assertEqual(audio.readframes(1440000), cycle * 3000)

    def test_buffer_overflow_stops_and_keeps_queued_audio(self):
        rec = Recorder(FakeAudio(chunks=[b"\x01\x00"] * 300, tail=b""))
        rec.start(self.root, 0)
        result = self.wait_event(rec, "finished")
        rec.thread.join(3)
        self.assertTrue(result.error)
        self.assertTrue(result.playable)
        with wave.open(str(result.path), "rb") as audio:
            self.assertEqual(audio.getnframes(), 256)

    def test_input_overflow_is_reported_and_received_audio_kept(self):
        rec = Recorder(FakeAudio(status="input overflow", tail=b""))
        rec.start(self.root, 0)
        result = self.wait_event(rec, "finished")
        rec.thread.join(3)
        self.assertIn("input overflow", result.error)
        self.assertTrue(result.playable)
        self.assertEqual(result.frames, 3)

    def test_take_peak_reports_and_resets(self):
        loud = struct.pack("<4h", 1000, -29491, 500, 0)  # 0.9 of full scale
        rec = Recorder(FakeAudio(chunks=[loud], tail=b""))
        self.assertEqual(rec.take_peak(), 0.0)  # nothing heard yet
        rec.start(self.root, 0)
        self.wait_event(rec, "started")
        self.assertGreaterEqual(rec.take_peak(), 0.89)
        self.assertEqual(rec.take_peak(), 0.0)  # reading resets it
        result = self.finish(rec)
        self.assertEqual(result.frames, 4)  # recording itself unchanged
        self.assertTrue(result.playable)

    def test_unwritable_destination_reports_error_and_stops_worker(self):
        blocked = self.root / "not-a-directory"
        blocked.write_bytes(b"do not overwrite")
        rec = Recorder(FakeAudio())
        rec.start(blocked, 0)
        result = self.wait_event(rec, "finished")
        rec.thread.join(3)
        self.assertTrue(result.error)
        self.assertIsNone(result.path)
        self.assertFalse(rec.thread.is_alive())
        self.assertEqual(blocked.read_bytes(), b"do not overwrite")



class FakeBacking:
    """tune.LoopbackCapture's shape: the MR other apps play, 48 kHz stereo int16."""

    RATE = 48000
    CHANNELS = 2

    def __init__(self, chunks=None, start_error=None, dies=False):
        self.chunks = list(chunks if chunks is not None else [struct.pack("<4h", 500, -500, 700, -700)] * 4)
        self.start_error = start_error
        self.dies = dies
        self.start_time = 0.0
        self.started = self.stopped = False

    def start(self):
        if self.start_error:
            raise OSError(self.start_error)
        self.started = True
        self.start_time = time.perf_counter() - 0.25  # its first frame is 250 ms old

    def read(self):
        return self.chunks.pop(0) if self.chunks else b""

    def alive(self):
        return not self.dies

    def stop(self):
        self.stopped = True


class BackingTrackTests(unittest.TestCase):
    wait_event = RecorderTests.wait_event
    finish = RecorderTests.finish

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def record(self, backing, audio=None, seconds=0.15):
        recorder = Recorder(audio or FakeAudio())
        recorder.start(self.root, 0, backing)
        started = self.wait_event(recorder, "started")
        time.sleep(seconds)  # the worker pulls the MR every 50 ms
        return started, self.finish(recorder)

    def test_mr_is_saved_beside_the_take_with_where_the_voice_starts(self):
        from speaking_recorder.core.takes import backing_track, read_mix_record

        backing = FakeBacking()
        started, result = self.record(backing)
        self.assertTrue(started["backing"])
        self.assertEqual(result.error, "")
        self.assertEqual(result.backing, backing_track(result.path))
        self.assertTrue(backing.stopped)
        with wave.open(str(result.backing), "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getframerate(), audio.getnframes()), (2, 48000, 8))
            self.assertEqual(audio.readframes(1), struct.pack("<2h", 500, -500))
        start = read_mix_record(result.path)["voice_start_ms"]
        self.assertGreater(start, 200)
        self.assertLess(start, 2000)

    def test_silent_mr_is_not_kept(self):
        _, result = self.record(FakeBacking(chunks=[b"\0" * 16] * 3))
        self.assertIsNone(result.backing)
        self.assertEqual(result.backing_error, "")
        self.assertFalse(any(self.root.rglob(".mr/*")))

    def test_mr_that_cannot_start_leaves_the_voice_recording_alone(self):
        started, result = self.record(FakeBacking(start_error="loopback unsupported"))
        self.assertFalse(started["backing"])
        self.assertEqual(result.error, "")
        self.assertTrue(result.playable)
        self.assertIsNone(result.backing)
        self.assertIn("loopback unsupported", result.backing_error)
        self.assertFalse(any(self.root.rglob(".mr/*")))

    def test_mr_that_stops_midway_keeps_what_it_had(self):
        backing = FakeBacking(dies=True)
        del backing.chunks[1:]
        _, result = self.record(backing, seconds=0.6)
        self.assertIsNotNone(result.backing)
        self.assertIn("멈췄", result.backing_error)

    def test_monitor_tap_uses_the_device_stamp_and_notes_lost_frames(self):
        """Recording through the DLL monitor: the device's stamp of the first frame places
        the voice; silence the DLL put in for lost frames is noted in the mix record."""
        from test_monitor import FakeNative

        from speaking_recorder.core.takes import read_mix_record
        from speaking_recorder.tune import NativeCaptureAudio

        native = FakeNative()
        native.running = True
        native.captured = [struct.pack("<480h", *([700] * 480))] * 3
        backing = FakeBacking()
        audio = NativeCaptureAudio(FakeAudio(), native)
        recorder = Recorder(audio)
        recorder.start(self.root, 0, backing)
        self.wait_event(recorder, "started")
        native.tap_start = backing.start_time + 0.1234  # set by the DLL's first packet
        native.filled = 96  # 2 ms of silence put in for frames the device lost
        time.sleep(0.15)
        result = self.finish(recorder)
        record = read_mix_record(result.path)
        self.assertAlmostEqual(record["voice_start_ms"], 123.4, delta=0.01)
        self.assertEqual(record["voice_gaps_ms"], 2.0)

    def test_lost_mr_frames_are_reported(self):
        backing = FakeBacking()
        backing.dropped = lambda: 4800
        _, result = self.record(backing)
        self.assertIsNotNone(result.backing)
        self.assertIn("싱크", result.backing_error)

    def test_take_without_voice_leaves_no_mr(self):
        _, result = self.record(FakeBacking(), FakeAudio(chunks=[], tail=b""))
        self.assertIsNone(result.path)
        self.assertIsNone(result.backing)
        self.assertFalse(any(self.root.rglob(".mr/*")))

    def test_stereo_sink_keeps_whole_frames(self):
        path = self.root / "stereo.wav"
        with path.open("x+b") as file:
            sink = WaveSink(file, 48000, channels=2)
            with self.assertRaises(ValueError):
                sink.write(b"\0\0")  # half a stereo frame
            sink.write(b"\1\0\2\0")
            self.assertEqual(sink.frames, 1)
            sink.close()
        with wave.open(str(path), "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getnframes()), (2, 1))


if __name__ == "__main__":
    unittest.main()
