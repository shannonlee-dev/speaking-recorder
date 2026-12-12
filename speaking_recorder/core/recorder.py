"""Record microphone audio on one worker and report lifecycle events.

A Song take may also record the backing track (MR) that other apps play: the same worker
writes it beside the take, on the same clock (see core/takes.py for where it goes).
"""

from __future__ import annotations

import queue
import threading
import time
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .pcm import peak16
from .takes import backing_track, write_mix_record
from .wav import WaveSink, reserve_recording

# An MR whose loudest sample is at most this is digital silence: nothing was playing.
SILENT_PEAK = 2


@dataclass(frozen=True)
class RecordingResult:
    path: Path | None
    frames: int
    rate: int
    error: str
    playable: bool
    backing: Path | None = None  # the MR recorded with the take, if any
    backing_error: str = ""  # why the MR was not recorded; the take itself is fine


class _Backing:
    """The MR side of one take. Its failures never stop the voice recording.

    ``source`` is shaped like tune.LoopbackCapture: start(), read() -> interleaved int16
    bytes, alive(), stop(), and RATE, CHANNELS, start_time (time.perf_counter seconds of its
    first frame).
    """

    def __init__(self, source, take: Path):
        self.source = source
        self.take = take
        self.path = backing_track(take)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("wb")
        self.sink = None
        self.peak = 0
        self.error = ""
        self.running = False
        self.checkpoint_at = time.monotonic()
        try:
            self.sink = WaveSink(self.file, source.RATE, source.CHANNELS)
            source.start()
        except Exception:
            try:
                if self.sink is not None:
                    self.sink.close()  # closes the file too
                else:
                    self.file.close()
            except Exception:
                pass
            self.path.unlink(missing_ok=True)
            raise
        self.running = True

    def _write(self, data: bytes) -> None:
        self.sink.write(data)
        self.peak = max(self.peak, peak16(data))

    def pull(self) -> None:
        if not self.running:
            return
        try:
            data = self.source.read()
            if data:
                self._write(data)
                if time.monotonic() - self.checkpoint_at >= 1:
                    self.sink.checkpoint()
                    self.checkpoint_at = time.monotonic()
            elif not self.source.alive():
                self.error = "MR 녹음이 중간에 멈췄습니다. 그때까지의 MR만 저장됩니다."
                self.running = False
        except Exception as exc:
            self.error = f"MR 저장 실패: {exc}"
            self.running = False
            self.stop()

    def stop(self) -> None:
        try:
            self.source.stop()
        except Exception as exc:
            self.error = self.error or f"MR 녹음 종료 오류: {exc}"

    def finish(self, take: Path | None, first_sample: float | None, gaps: float = 0.0) -> Path | None:
        """Write what is left and keep the MR only beside a saved take, when it has sound.
        gaps: seconds of silence the mic side put in for frames its device lost."""
        try:
            while self.running and (data := self.source.read()):
                self._write(data)
        except Exception as exc:
            self.error = f"MR 저장 실패: {exc}"
        if not self.error and getattr(self.source, "dropped", lambda: 0)():
            self.error = "MR 일부가 저장되지 못해 뒷부분의 싱크가 어긋날 수 있습니다."
        try:
            self.sink.close()
        except Exception as exc:
            self.error = self.error or f"MR 파일 마무리 실패: {exc}"
            self.peak = 0
        if take is not None and first_sample is not None and self.peak > SILENT_PEAK and self.sink.frames:
            try:
                start_ms = (first_sample - self.source.start_time) * 1000
                record = {"voice_start_ms": round(start_ms, 2)}
                if gaps:
                    record["voice_gaps_ms"] = round(gaps * 1000, 1)
                write_mix_record(take, record)
                return self.path
            except OSError as exc:
                self.error = f"MR 기록 저장 실패: {exc}"
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


class Recorder:
    """Own the audio stream and file on one worker; publish events to callers."""

    def __init__(self, audio):
        self.audio = audio
        self.events: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.stop_requested = threading.Event()
        self._blocks: queue.Queue[bytes | None] | None = None
        self._peak = 0  # highest |sample| since take_peak(); written by the audio callback
        self._peak_lock = threading.Lock()

    def take_peak(self) -> float:
        """Highest input level (0.0–1.0) since the last call, then reset to 0."""
        with self._peak_lock:
            peak, self._peak = self._peak, 0
        return peak / 32768

    def start(self, folder: Path, device: int, backing=None) -> None:
        """Start asynchronously; report opened stream and completion via events.

        backing: a source of the MR to record with the take (see _Backing), or None."""
        if self.thread is not None and self.thread.is_alive():
            raise RuntimeError("이미 녹음 또는 저장 중입니다.")
        self.stop_requested.clear()
        self.take_peak()  # a new take starts with no peak left from the last one
        self.thread = threading.Thread(
            target=self._run, args=(folder, device, backing), name="Speaking recording", daemon=False
        )
        self.thread.start()

    def stop(self) -> None:
        """Request stop; wait for the finished event before consuming the file."""
        self.stop_requested.set()
        # Wake a waiting writer. A nonempty queue already wakes it.
        blocks = self._blocks
        if blocks is not None and blocks.empty():
            try:
                blocks.put_nowait(None)
            except queue.Full:
                pass

    def _run(self, folder: Path, device: int, backing_source=None) -> None:
        blocks = self._blocks = queue.Queue(maxsize=256)
        callback_fault = threading.Event()
        fault_message = ""
        last_callback = time.monotonic()
        stream = None
        sink = None
        file = None
        path = None
        rate = 48000
        errors: list[str] = []
        disk_failed = False
        backing = None
        backing_error = ""
        first_sample = None  # time.perf_counter() of the take's first sample

        def callback(indata, _frames, _time, status):
            nonlocal last_callback, fault_message, first_sample
            last_callback = time.monotonic()
            data = b""
            try:
                data = bytes(indata)
                if first_sample is None and data:
                    first_sample = time.perf_counter() - len(data) // 2 / rate
                blocks.put_nowait(data)
            except queue.Full:
                fault_message = "저장 버퍼가 가득 찼습니다. 일부 음성이 누락될 수 있습니다."
                callback_fault.set()
            except Exception:
                fault_message = "오디오 버퍼 처리에 실패했습니다."
                callback_fault.set()
            if status:
                fault_message = f"오디오 입력 오류 ({status}). 일부 음성이 누락될 수 있습니다."
                callback_fault.set()
            try:  # input level for the clipping warning; never affects the recording
                peak = peak16(data)
                with self._peak_lock:
                    self._peak = max(self._peak, peak)
            except Exception:
                pass

        try:
            info = self.audio.query_devices(device, "input")
            native = int(round(info["default_samplerate"]))
            candidates = list(
                dict.fromkeys([48000, native, 44100, 32000, 24000, 16000, 8000, 96000])
            )
            failures = []
            for candidate in candidates:
                if candidate <= 0:
                    continue
                if self.stop_requested.is_set():
                    break
                try:
                    self.audio.check_input_settings(
                        device=device, channels=1, dtype="int16", samplerate=candidate
                    )
                    stream = self.audio.RawInputStream(
                        device=device,
                        samplerate=candidate,
                        channels=1,
                        dtype="int16",
                        blocksize=0,
                        latency="high",
                        callback=callback,
                        clip_off=True,
                        dither_off=True,
                    )
                    rate = candidate
                    break
                except Exception as exc:
                    failures.append(f"{candidate}Hz: {exc}")
            if stream is None and not self.stop_requested.is_set():
                raise RuntimeError(
                    "마이크를 열 수 없습니다. 연결, Windows 마이크 권한 및 "
                    "다른 앱의 사용 여부를 확인하세요.\n" + "\n".join(failures)
                )
            if stream is not None and not self.stop_requested.is_set():
                path, file = reserve_recording(folder, datetime.now())
                sink = WaveSink(file, rate)
                if backing_source is not None:
                    try:
                        backing = _Backing(backing_source, path)
                    except Exception as exc:
                        backing_error = f"MR을 녹음할 수 없습니다: {exc}"
                started = time.monotonic()
                last_callback = started
                stream.start()
                self.events.put(("started", {"rate": rate, "started": started,
                                             "backing": backing is not None}))
                checkpoint_at = started
                pulled_at = started
                while not self.stop_requested.is_set():
                    if backing is not None and time.monotonic() - pulled_at >= 0.05:
                        backing.pull()
                        pulled_at = time.monotonic()
                    if callback_fault.is_set():
                        raise RuntimeError(fault_message)
                    if not stream.active:
                        raise RuntimeError("마이크 입력이 중단되었습니다. 장치 연결을 확인하세요.")
                    if time.monotonic() - last_callback > 3:
                        raise RuntimeError(
                            "3초 동안 오디오 입력이 없습니다. 마이크 연결을 확인하세요."
                        )
                    try:
                        data = blocks.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    if data is None:
                        break
                    try:
                        sink.write(data)
                        if time.monotonic() - checkpoint_at >= 1:
                            sink.checkpoint()
                            checkpoint_at = time.monotonic()
                    except Exception:
                        disk_failed = True
                        raise
        except Exception as exc:
            errors.append(str(exc))
        finally:
            self._blocks = None
            # 콜백을 먼저 정지한 뒤 큐를 비워 종료 직전 음성까지 저장한다.
            if stream is not None:
                for action in (stream.stop, stream.close):
                    try:
                        action()
                    except Exception as exc:
                        errors.append(f"마이크 종료 오류: {exc}")
            if backing is not None:
                backing.stop()  # the MR ends with the voice
                # A device-stamped start (the DLL monitor's tap) beats the callback's estimate.
                stamped = getattr(stream, "first_frame_time", None)
                if isinstance(stamped, float) and stamped and first_sample is not None:
                    first_sample = stamped
                gaps = getattr(stream, "filled_frames", 0)
                gaps = gaps if isinstance(gaps, int) else 0
            if callback_fault.is_set() and fault_message not in errors:
                errors.append(fault_message)
            if sink is not None:
                if not disk_failed:
                    try:
                        while True:
                            try:
                                data = blocks.get_nowait()
                            except queue.Empty:
                                break
                            if data is not None:
                                sink.write(data)
                    except Exception as exc:
                        errors.append(f"버퍼 저장 실패: {exc}")
                try:
                    sink.close()
                except Exception as exc:
                    errors.append(f"WAV 파일 마무리 실패: {exc}")
            elif file is not None:
                try:
                    file.close()
                except OSError as exc:
                    errors.append(f"파일 종료 실패: {exc}")
            frames = sink.frames if sink is not None else 0
            playable = False
            if path is not None:
                if frames == 0:
                    try:
                        path.unlink()
                        path = None
                    except OSError as exc:
                        errors.append(f"빈 파일 정리 실패: {exc}")
                else:
                    try:
                        with wave.open(str(path), "rb") as check:
                            playable = (
                                check.getnchannels() == 1
                                and check.getsampwidth() == 2
                                and check.getnframes() == frames
                                and path.stat().st_size >= 44 + frames * 2
                            )
                        if not playable:
                            errors.append(
                                "WAV 검증에 실패했습니다. 파일 복구가 필요할 수 있습니다."
                            )
                    except (OSError, EOFError, wave.Error) as exc:
                        errors.append(f"WAV 검증 실패: {exc}")
            backing_path = None
            if backing is not None:
                backing_path = backing.finish(path, first_sample, gaps / rate)
                backing_error = backing.error
            self.events.put(
                ("finished", RecordingResult(path, frames, rate, "\n".join(errors), playable,
                                             backing_path, backing_error))
            )
