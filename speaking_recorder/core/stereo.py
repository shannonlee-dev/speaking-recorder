"""Forward a selected app to a shared stereo render endpoint."""

from .devices import LOW_LATENCY_HOST
from .levels import PcmLevel
from .pcm import audioop


def cable_output(audio):
    hosts = audio.query_hostapis()
    return next((i for i, d in enumerate(audio.query_devices())
                 if hosts[d["hostapi"]]["name"] == LOW_LATENCY_HOST
                 and d.get("max_output_channels", 0) >= 2
                 and d["name"].strip().casefold().startswith("cable input")), None)


class StereoSend:
    """The shared Windows mixer sums this stream and the independent voice stream."""

    def __init__(self, audio, capture):
        self.audio = audio
        self.capture = capture
        self.stream = None
        self.level = PcmLevel()
        self.gain = 0.35
        self.peak = 0.0
        self.failed = False

    @property
    def active(self):
        return self.stream is not None

    def healthy(self):
        return (not self.failed and self.capture.alive() and self.stream.active
                and not self.capture.dropped())

    def start(self, device):
        if self.active:
            return
        self.failed = False
        self.level = PcmLevel()
        self.capture.start()
        try:
            self.stream = self.audio.RawOutputStream(
                device=device, samplerate=48000, channels=2, dtype="int16",
                blocksize=960, latency="low", callback=self._render,
                extra_settings=self.audio.WasapiSettings(auto_convert=True),
            )
            self.stream.start()
        except Exception:
            self._release()
            raise

    def _render(self, out, frames, _time, _status):
        try:
            data = self.capture.read(frames)
            data = audioop.mul(data, 2, self.gain)
            self.peak = audioop.max(data, 2) / 32768
            out[:] = data.ljust(frames * 4, b"\0")
            self.level.push(out, frames, 48000)
        except Exception:
            out[:] = bytes(frames * 4)
            self.failed = True

    def _release(self):
        stream, self.stream = self.stream, None
        try:
            if stream is not None:
                stream.close()
        finally:
            self.capture.stop()
            self.peak = 0.0

    def stop(self):
        if self.active:
            self._release()



class CablePreview:
    """Unity-gain copy of the virtual mic capture stream to one physical output."""

    def __init__(self, audio):
        self.audio = audio
        self.stream = None
        self.target = ""

    @property
    def active(self):
        return self.stream is not None

    @staticmethod
    def _copy(indata, outdata, frames, time_info, status):
        outdata[:] = indata

    def start(self, target):
        if self.active:
            return
        hosts = self.audio.query_hostapis()
        source = output = None
        for index, device in enumerate(self.audio.query_devices()):
            if hosts[device["hostapi"]]["name"] != LOW_LATENCY_HOST:
                continue
            name = device["name"].strip()
            if name.lower().startswith("cable output") and device.get("max_input_channels", 0) >= 2:
                source = index
            if (name == target and not name.lower().startswith("cable ")
                    and device.get("max_output_channels", 0) >= 2):
                output = index
        if source is None or output is None:
            raise ValueError("CABLE Output과 실제 스테레오 출력 장치를 확인하세요.")
        shared = self.audio.WasapiSettings(auto_convert=True)
        stream = self.audio.RawStream(device=(source, output), channels=2, samplerate=48000,
                                      dtype="float32", latency="low", callback=self._copy,
                                      extra_settings=(shared, shared))
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self.stream, self.target = stream, target

    def stop(self):
        stream, self.stream = self.stream, None
        self.target = ""
        if stream is not None:
            stream.close()
