"""Mixing a take with its MR: placement, mute/solo, sync, settings, export, playback."""

import struct
import sys
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from speaking_recorder.core import mix as mixing
from speaking_recorder.core.mix import LATENCY_MS, RATE, Mix, MixSettings, Player
from speaking_recorder.core.takes import backing_track, read_mix_record, write_mix_record


def write_wav(path, value, frames, channels=1, rate=RATE):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(struct.pack("<h", value) * frames * channels)


def make_take(folder, voice_value=1000, mr_value=2000, voice_frames=RATE // 2,
              mr_frames=RATE, voice_rate=RATE, start_ms=100.0):
    take = folder / "2026-12-09" / "take.wav"
    write_wav(take, voice_value, voice_frames, rate=voice_rate)
    write_wav(backing_track(take), mr_value, mr_frames, channels=2)
    write_mix_record(take, {"voice_start_ms": start_ms + LATENCY_MS})
    return take


def frame(pcm, index):
    """(left, right) of one stereo int16 frame."""
    return struct.unpack_from("=2h", pcm, index * 4)


class MixTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_voice_sits_where_it_started_on_the_mr(self):
        mix = Mix(make_take(self.folder))
        at = RATE // 10  # 100 ms, after the latency estimate
        self.assertEqual(mix.voice_at(), at)
        out = mix.render(0, mix.length())
        self.assertEqual(len(out), RATE * 4)
        self.assertEqual(frame(out, at - 1), (2000, 2000))
        self.assertEqual(frame(out, at), (3000, 3000))
        self.assertEqual(frame(out, at + RATE // 2), (2000, 2000))

    def test_volumes_mute_and_solo(self):
        mix = Mix(make_take(self.folder))
        at = mix.voice_at()
        mix.settings.voice, mix.settings.mr = 2.0, 0.5
        self.assertEqual(frame(mix.render(at, 1), 0), (3000, 3000))
        mix.settings.mr_mute = True
        self.assertEqual(mix.settings.gains(), (2.0, 0.0))
        mix.settings.mr_mute = False
        mix.settings.mr_solo = True  # any solo silences the tracks without one
        self.assertEqual(mix.settings.gains(), (0.0, 0.5))
        mix.settings.voice_solo = True
        self.assertEqual(mix.settings.gains(), (2.0, 0.5))

    def test_loud_playback_clips_instead_of_wrapping(self):
        mix = Mix(make_take(self.folder, voice_value=30000, mr_value=30000))
        mix.settings.voice = mix.settings.mr = 2.0
        self.assertEqual(frame(mix.render(mix.voice_at(), 1), 0), (32767, 32767))

    def test_sync_moves_the_voice(self):
        mix = Mix(make_take(self.folder))
        mix.settings.sync_ms = 50
        self.assertEqual(mix.voice_at(), RATE * 150 // 1000)
        mix.settings.sync_ms = -200  # before the MR: the timeline starts with the voice
        self.assertEqual(mix.voice_at(), -RATE // 10)
        self.assertEqual(mix.starts(), (RATE // 10, 0))
        self.assertEqual(mix.length(), RATE // 10 + RATE)
        self.assertEqual(frame(mix.render(0, 1), 0), (1000, 1000))
        self.assertEqual(frame(mix.render(RATE // 10, 1), 0), (3000, 3000))
        self.assertGreater(mix.peaks("voice", 10)[0], 0)

    def test_voice_longer_than_the_mr_extends_the_timeline(self):
        mix = Mix(make_take(self.folder, voice_frames=RATE * 2))
        self.assertEqual(mix.length(), RATE // 10 + RATE * 2)

    def test_settings_are_saved_without_solo_and_keep_the_recorded_start(self):
        take = make_take(self.folder)
        mix = Mix(take)
        mix.settings.voice, mix.settings.mr_mute, mix.settings.sync_ms = 1.5, True, -12.0
        mix.settings.voice_solo = True
        mix.save()
        record = read_mix_record(take)
        self.assertEqual(record["voice_start_ms"], 100.0 + LATENCY_MS)
        self.assertNotIn("voice_solo", record)
        again = Mix(take).settings
        self.assertEqual((again.voice, again.mr_mute, again.sync_ms, again.voice_solo),
                         (1.5, True, -12.0, False))

    def test_damaged_settings_fall_back_to_defaults(self):
        settings = MixSettings.from_record({"voice": "loud", "mr": 9, "sync_ms": -5000})
        self.assertEqual(settings.voice, 1.0)
        self.assertEqual(settings.mr, mixing.MAX_VOLUME)
        self.assertEqual(settings.sync_ms, -mixing.SYNC_RANGE_MS)

    def test_export_writes_stereo_and_turns_down_a_mix_that_would_clip(self):
        mix = Mix(make_take(self.folder, voice_value=30000, mr_value=30000))
        out = mix.export(self.folder / "mix.wav")
        with wave.open(str(out), "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getframerate()), (2, RATE))
            self.assertEqual(audio.getnframes(), mix.length())
            pcm = audio.readframes(audio.getnframes())
        peak = max(struct.unpack(f"<{len(pcm) // 2}h", pcm))
        self.assertAlmostEqual(peak / 32768, mixing.EXPORT_PEAK, places=3)
        self.assertFalse((self.folder / "mix.wav.part").exists())

    def test_export_is_sample_exact_across_chunk_boundaries(self):
        mix = Mix(make_take(self.folder, voice_frames=RATE + 1, mr_frames=2 * RATE + 5))
        path = mix.export(self.folder / "out.wav")
        with wave.open(str(path), "rb") as audio:
            self.assertEqual(audio.readframes(audio.getnframes()), mix.render(0, mix.length()))

    def test_quiet_mix_is_exported_as_is(self):
        mix = Mix(make_take(self.folder))
        with wave.open(str(mix.export(self.folder / "mix.wav")), "rb") as audio:
            pcm = audio.readframes(audio.getnframes())
        self.assertEqual(max(struct.unpack(f"<{len(pcm) // 2}h", pcm)), 3000)

    def test_voice_recorded_at_another_rate_is_resampled(self):
        mix = Mix(make_take(self.folder, voice_rate=24000, voice_frames=12000))
        self.assertAlmostEqual(mix.voice_frames, RATE // 2, delta=2)

    def test_waveform_peaks_follow_the_timeline(self):
        mix = Mix(make_take(self.folder))
        voice = mix.peaks("voice", 10)  # 100 ms per column
        self.assertEqual(voice[0], 0)
        self.assertAlmostEqual(voice[2], 1000 / 32768, places=5)
        self.assertEqual(voice[7], 0)
        self.assertTrue(all(peak > 0 for peak in mix.peaks("mr", 10)))

    def test_mr_missing_or_not_16_bit_is_refused(self):
        take = make_take(self.folder)
        with wave.open(str(backing_track(take)), "wb") as audio:
            audio.setnchannels(2)
            audio.setsampwidth(1)
            audio.setframerate(RATE)
            audio.writeframes(b"\0" * 100)
        with self.assertRaises(ValueError):
            Mix(take)
        backing_track(take).unlink()
        with self.assertRaises(OSError):
            Mix(take)


class FakeOutput:
    """sounddevice's RawOutputStream, run to completion synchronously on start()."""

    class CallbackStop(Exception):
        pass

    def __init__(self):
        self.blocks = []

    def RawOutputStream(self, samplerate, channels, dtype, callback):
        owner = self

        class Stream:
            active = False

            def start(self):
                self.active = True
                while self.active:
                    out = bytearray(1000 * channels * 2)
                    try:
                        callback(out, 1000, None, None)
                    except owner.CallbackStop:
                        self.active = False
                    owner.blocks.append(bytes(out))

            def stop(self):
                self.active = False

            def close(self):
                pass

        return Stream()


class PlayerTests(unittest.TestCase):
    def test_start_failure_releases_output_stream(self):
        from unittest.mock import Mock

        audio = Mock()
        stream = audio.RawOutputStream.return_value
        stream.start.side_effect = OSError("busy")
        player = Player(audio, Mock())
        player.mix.length.return_value = 48_000
        with self.assertRaises(OSError):
            player.play()
        stream.close.assert_called_once()
        self.assertFalse(player.playing)

    def test_plays_the_mix_to_the_end_then_rewinds(self):
        with TemporaryDirectory() as temp:
            mix = Mix(make_take(Path(temp)))
            audio = FakeOutput()
            player = Player(audio, mix)
            player.seek(RATE // 2)
            player.play()
            played = b"".join(audio.blocks)[: (mix.length() - RATE // 2) * 4]
            self.assertEqual(played, mix.render(RATE // 2, len(played) // 4))
            self.assertTrue(player.ended())
            self.assertEqual(player.position, 0)
            self.assertFalse(player.playing)


if __name__ == "__main__":
    unittest.main()
