"""Control the local Volume Booster host. Only levels and control data cross the pipe."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path


def db_label(value):
    if value is None:
        return "측정 대기"
    return "무음" if value <= -100 else f"{value:.1f} dBFS"


def send_level(value, voice, chrome):
    label = db_label(value)
    if value is None or value <= -100:
        return "CABLE Output", label
    source = "목소리 + Chrome" if voice and chrome else "목소리" if voice else "Chrome"
    return source, label


# Voice chat sounds even with other people at about -20 dBFS (3 s average) on CABLE Output.
SEND_TARGET = -20
SEND_MARGIN = 6


def send_target(value):
    """Guide text for the final input level, and "low" / "ok" / "high" ("" when silent)."""
    text = f"최종 입력 목표 약 {SEND_TARGET} dBFS"
    if value is None or value <= -100:
        return text, ""
    tone = ("low" if value < SEND_TARGET - SEND_MARGIN else
            "high" if value > SEND_TARGET + SEND_MARGIN else "ok")
    return text + " · " + {"low": "작음", "ok": "적당", "high": "큼"}[tone], tone


class Controls:
    def __init__(self, on_change=lambda: None):
        self._on_change = on_change
        self.apps = {}
        self.sink = None
        self._dirty = False
        self._changes = {}
        self._lock = threading.Lock()

    def session(self, key, percent=None, muted=None):
        with self._lock:
            change = self._changes.setdefault(key, {"Key": key})
            if percent is not None:
                change["Percent"] = percent
            if muted is not None:
                change["Mute"] = muted
        self._on_change()

    def boost(self, key, percent):
        with self._lock:
            if percent == 100:
                self.apps.pop(key, None)
            else:
                self.apps[key] = {"Enabled": True, "Percent": percent}
            self._dirty = True
        self._on_change()

    def configure(self, sink=None, reset=False):
        with self._lock:
            self.sink = sink
            if reset:
                self.apps.clear()
            self._dirty = True
        self._on_change()

    def take(self):
        with self._lock:
            settings = None
            if self._dirty:
                settings = {"Apps": self.apps.copy(), "SinkDeviceId": self.sink}
            result = {"Settings": settings, "Changes": list(self._changes.values())}
            self._changes.clear()
            self._dirty = False
            return result


class AudioHost:
    def __init__(self):
        self.wake = threading.Event()
        self.controls = Controls(self.wake.set)
        self.interval = .22
        self.targets = (None, None)
        self.mixer = False
        self.state = {}
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._run, name="Audio controls", daemon=True)
        self.worker.start()

    def set_active(self, active):
        # Windows session enumeration is expensive even when there is no sound.
        interval = .22 if active else 2.0
        if interval != self.interval:
            self.interval = interval
            if active:
                self.wake.set()

    def _run(self):
        if getattr(sys, "frozen", False):
            binary = Path(sys._MEIPASS) / "audio"
        else:
            binary = Path(os.environ.get("VOLUME_BOOSTER_ROOT",
                                         Path.home() / "__dev" / "volume-booster")) / "publish/console"
        try:
            with subprocess.Popen(
                [str(binary / "VolumeBooster.ConsoleHost.exe")],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
            ) as proc:
                while True:
                    self.wake.clear()
                    if self.stop.is_set():
                        break
                    local, cable = self.targets
                    pending = self.controls.take()
                    request = dict(pending, Local=local, Cable=cable,
                                   HostKey=Path(sys.executable).stem.lower(),
                                   Mixer=self.mixer or bool(pending["Changes"]))
                    proc.stdin.write(json.dumps(request) + "\n")
                    proc.stdin.flush()
                    state = json.loads(proc.stdout.readline())
                    state["targets"] = (local, cable)
                    self.state = state
                    self.wake.wait(self.interval)
                proc.stdin.close()
                proc.wait()
        except (ValueError, OSError):
            self.state = {"Error": "볼륨 엔진 연결 실패 · .NET 10 설치와 앱 파일을 확인하세요."}

    def request_stop(self):
        self.stop.set()
        self.wake.set()

    def close(self):
        self.request_stop()
        self.worker.join(6)

