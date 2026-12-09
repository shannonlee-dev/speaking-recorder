"""Tune a saved take offline with the same DSP the singer heard live.

Saving never risks the original: the raw recording moves to the hidden ``.raw`` folder
next to the tuned take (see core.takes).
"""

from __future__ import annotations

import json
import math
import os
import wave
from array import array
from pathlib import Path

from ..core.takes import raw_original, record_path
from .native import OFF, ON, VER1, VER3, AutoTune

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
              chunk: int = 1 << 16, version: int = VER1, out_of_key: bool = False,
              mix: bool = False) -> None:
    """Tune a mono 16-bit WAV; output is time-aligned with the input (latency removed).

    VER3 (mode3) starts its AutoLevel from the whole take's voiced level and keeps the
    reverb/delay tail, so its file can be up to TAIL_MAX_SECONDS longer than the input."""
    if level == OFF and not mix:
        raise ValueError("튠 없는 렌더는 할 수 없습니다.")
    ring_out = version == VER3 or mix
    with wave.open(str(source), "rb") as reader:
        if reader.getnchannels() != 1 or reader.getsampwidth() != 2:
            raise ValueError("모노 16-bit WAV만 하드튠할 수 있습니다.")
        rate = reader.getframerate()
        total = reader.getnframes()
        hint = voiced_rms_dbfs(reader) if ring_out else None
        tuner = AutoTune(rate, level, key, live=False, version=version, level_hint=hint,
                         out_of_key=out_of_key, mix=mix)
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
                  out_of_key: bool = False, mix: bool = False) -> Path:
    """Replace a take with its tuned version; return where the raw original
    was kept. What was applied is recorded next to it (take_processing reads it)."""
    temp = path.with_name(path.name + ".tuning")
    raw = raw_original(path)
    try:
        tune_file(path, temp, level, key, version=version, out_of_key=out_of_key, mix=mix)
        raw.parent.mkdir(exist_ok=True)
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
        record = {"tune": True} if level != OFF else {"mix": True}
        record_path(path).write_text(json.dumps(record), encoding="utf-8")
    except OSError:
        pass  # the badge then reads "tune", as for takes from before the record existed
    return raw
