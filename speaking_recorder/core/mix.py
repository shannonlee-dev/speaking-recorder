"""Mix a take's voice with the MR recorded beside it: settings, playback, waveforms, export.

The voice is placed where it started on the MR (the recorder's timestamp), moved earlier by
LATENCY_MS and by the singer's own sync nudge. The timeline (48 kHz) starts with whichever
track starts first.

Sample math runs in audioop's C loops on 16-bit PCM, mixed in 32-bit with 12 dB of
headroom. Export uses a single gain across all chunks.
"""

from __future__ import annotations

import sys
import threading
import wave
from dataclasses import dataclass, fields
from pathlib import Path

from .pcm import audioop
from .takes import backing_track, read_mix_record, write_mix_record

RATE = 48000
# The voice is recorded this much later than the MR it went with: the MR reaches the
# headphones a little after the loopback hears it. Measured with clicks from another app
# heard by the mic through the headphones (MiniFuse, both capture paths, 10 takes): -4 to 26 ms, fixed
# within a take but different at each start; this is the middle. The sync slider fixes
# what is left.
LATENCY_MS = 11.0
SYNC_RANGE_MS = 300
MAX_VOLUME = 2.0
EXPORT_PEAK = 0.98  # an export that would clip is turned down to this peak
_BIN = 256  # frames per waveform bin
_HEADROOM = 4  # 32-bit mixing scale: tracks enter at 1/4, so two at 200% cannot wrap
_FULL = 2**31
_CHUNK = RATE  # bound export scratch buffers to one second


@dataclass
class MixSettings:
    voice: float = 1.0  # volume, 0..MAX_VOLUME
    mr: float = 1.0
    voice_mute: bool = False
    mr_mute: bool = False
    voice_solo: bool = False  # solo is for listening; it is not saved
    mr_solo: bool = False
    sync_ms: float = 0.0  # the singer's nudge: + moves the voice later

    SAVED = ("voice", "mr", "voice_mute", "mr_mute", "sync_ms")

    @classmethod
    def from_record(cls, record: dict) -> MixSettings:
        settings = cls()
        for field in fields(cls):
            value = record.get(field.name)
            if field.name not in cls.SAVED or value is None:
                continue
            try:
                if isinstance(field.default, bool):
                    setattr(settings, field.name, bool(value))
                else:
                    setattr(settings, field.name, float(value))
            except (TypeError, ValueError):
                pass
        settings.voice = min(max(settings.voice, 0.0), MAX_VOLUME)
        settings.mr = min(max(settings.mr, 0.0), MAX_VOLUME)
        settings.sync_ms = min(max(settings.sync_ms, -SYNC_RANGE_MS), SYNC_RANGE_MS)
        return settings

    def gains(self) -> tuple[float, float]:
        """(voice, MR) gains after mute and solo: any solo silences the tracks without it."""
        solo = self.voice_solo or self.mr_solo
        voice = 0.0 if self.voice_mute or (solo and not self.voice_solo) else self.voice
        mr = 0.0 if self.mr_mute or (solo and not self.mr_solo) else self.mr
        return voice, mr


def _read(path: Path, channels: int) -> bytes:
    """A 16-bit PCM WAV as 48 kHz int16 PCM with ``channels`` (1 or 2) channels."""
    with wave.open(str(path), "rb") as audio:
        if audio.getsampwidth() != 2:
            raise ValueError(f"16-bit WAV만 믹스할 수 있습니다: {path.name}")
        have, rate = audio.getnchannels(), audio.getframerate()
        pcm = audio.readframes(audio.getnframes())
    if have > 2:
        raise ValueError(f"모노나 스테레오 WAV만 믹스할 수 있습니다: {path.name}")
    if sys.byteorder == "big":  # WAV is little-endian; audioop works in native order
        pcm = audioop.byteswap(pcm, 2)
    pcm = pcm[: len(pcm) // (2 * have) * 2 * have]
    if have == 2 and channels == 1:
        pcm, have = audioop.tomono(pcm, 2, 0.5, 0.5), 1
    if rate != RATE and pcm:
        pcm = audioop.ratecv(pcm, 2, have, rate, RATE, None)[0]
    if have == 1 and channels == 2:
        pcm = audioop.tostereo(pcm, 2, 1, 1)
    return pcm


def _bins(pcm: bytes, frame_bytes: int) -> list[int]:
    """Peak |sample| of each _BIN frames."""
    step = _BIN * frame_bytes
    return [audioop.max(pcm[i : i + step], 2) for i in range(0, len(pcm), step)]


class Mix:
    """One take and its MR, loaded for mixing. Settings may change while it plays."""

    def __init__(self, take: Path):
        self.take = take
        self.voice = _read(take, 1)  # mono int16
        self.mr = _read(backing_track(take), 2)  # stereo int16
        record = read_mix_record(take)
        try:
            recorded = float(record.get("voice_start_ms", 0.0))
        except (TypeError, ValueError):
            recorded = 0.0
        self.recorded_start_ms = recorded - LATENCY_MS
        self.settings = MixSettings.from_record(record)
        self._voice_bins = _bins(self.voice, 2)
        self._mr_bins = _bins(self.mr, 4)

    @property
    def voice_frames(self) -> int:
        return len(self.voice) // 2

    @property
    def mr_frames(self) -> int:
        return len(self.mr) // 4

    def voice_at(self) -> int:
        """Where the voice's first sample falls on the MR, in frames (negative = before it)."""
        return round((self.recorded_start_ms + self.settings.sync_ms) * RATE / 1000)

    def starts(self) -> tuple[int, int]:
        """Timeline frames of the (MR, voice) starts: the earlier one is frame 0."""
        voice = self.voice_at()
        origin = min(0, voice)
        return -origin, voice - origin

    def length(self) -> int:
        mr, voice = self.starts()
        return max(mr + self.mr_frames, voice + self.voice_frames)

    def _mix32(self, start: int, frames: int) -> bytes:
        """Stereo 32-bit mix at 1/_HEADROOM scale for timeline frames [start, start+frames)."""
        out = bytearray(frames * 8)
        has_audio = False
        voice_gain, mr_gain = self.settings.gains()
        mr_at, voice_at = self.starts()
        for gain, pcm, frame_bytes, at in ((mr_gain, self.mr, 4, mr_at),
                                           (voice_gain, self.voice, 2, voice_at)):
            low = max(start, at)
            high = min(start + frames, at + len(pcm) // frame_bytes)
            if high <= low or not gain:
                continue
            piece = pcm[(low - at) * frame_bytes : (high - at) * frame_bytes]
            if frame_bytes == 2:
                piece = audioop.tostereo(piece, 2, 1, 1)
            piece = audioop.mul(audioop.lin2lin(piece, 2, 4), 4, gain / _HEADROOM)
            offset, end = (low - start) * 8, (high - start) * 8
            if has_audio:
                piece = audioop.add(memoryview(out)[offset:end], piece, 4)
            out[offset:end] = piece
            has_audio = True
        return bytes(out)

    def render(self, start: int, frames: int) -> bytes:
        """Stereo int16 (native order) of the mix from timeline frame ``start`` (silence
        past the end); what would clip is clipped."""
        return audioop.lin2lin(audioop.mul(self._mix32(start, frames), 4, _HEADROOM), 4, 2)

    def peaks(self, track: str, columns: int) -> list[float]:
        """Waveform of "voice" or "mr": the peak (0..1) in each of ``columns`` equal slices
        of the timeline, 0 where the track has no audio."""
        bins = self._voice_bins if track == "voice" else self._mr_bins
        at = self.starts()[1 if track == "voice" else 0]
        out = [0.0] * columns
        length = self.length()
        if not columns or not length or not bins:
            return out
        end = at + len(bins) * _BIN
        for column in range(columns):
            low = max(column * length / columns, at)
            high = min((column + 1) * length / columns, end)
            if high > low:
                first = int((low - at) // _BIN)
                last = max(-int(-(high - at) // _BIN), first + 1)
                out[column] = max(bins[first:last]) / 32768
        return out

    def save(self) -> None:
        """Keep the settings in the take's mix record (the recorded start stays)."""
        record = read_mix_record(self.take)
        record.update({name: getattr(self.settings, name) for name in MixSettings.SAVED})
        write_mix_record(self.take, record)

    def export(self, destination: Path) -> Path:
        """Write the whole mix as a 48 kHz stereo 16-bit WAV; turn it down if it would clip."""
        length = self.length()
        pieces = [(start, min(_CHUNK, length - start)) for start in range(0, length, _CHUNK)]
        peak = max((audioop.max(self._mix32(*piece), 4) for piece in pieces), default=0)
        level = peak * _HEADROOM / _FULL
        factor = _HEADROOM * (EXPORT_PEAK / level if level > 0.999 else 1.0)
        temporary = destination.with_name(destination.name + ".part")
        try:
            with wave.open(str(temporary), "wb") as out:
                out.setnchannels(2)
                out.setsampwidth(2)
                out.setframerate(RATE)
                for piece in pieces:
                    pcm = audioop.lin2lin(audioop.mul(self._mix32(*piece), 4, factor), 4, 2)
                    if sys.byteorder == "big":
                        pcm = audioop.byteswap(pcm, 2)
                    out.writeframesraw(pcm)
            temporary.replace(destination)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        return destination


class Player:
    """Plays a Mix on the default output. Volume, mute, solo and sync apply within a block."""

    def __init__(self, audio, mix: Mix):
        self.audio = audio
        self.mix = mix
        self._position = 0  # timeline frame; advanced by the audio callback while playing
        self._lock = threading.Lock()  # a seek from the UI never lands between read and write
        self.stream = None

    @property
    def position(self) -> int:
        return self._position

    @property
    def playing(self) -> bool:
        return self.stream is not None and bool(self.stream.active)

    def _callback(self, outdata, frames, _time, _status):
        with self._lock:
            start = self._position
            self._position = start + frames
        outdata[:] = self.mix.render(start, frames)
        if start + frames >= self.mix.length():
            raise self.audio.CallbackStop

    def play(self) -> None:
        self.pause()
        if self._position >= self.mix.length():
            self.seek(0)
        stream = self.audio.RawOutputStream(samplerate=RATE, channels=2, dtype="int16",
                                            callback=self._callback)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self.stream = stream

    def pause(self) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()

    def seek(self, frame: int) -> None:
        with self._lock:
            self._position = min(max(int(frame), 0), self.mix.length())

    def ended(self) -> bool:
        """True once after playback ran to the end (the stream stopped by itself)."""
        if self.stream is not None and not self.stream.active:
            self.pause()
            self.seek(0)
            return True
        return False
