"""Separate Windows playback sessions from explicit sends to VB-CABLE."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Routes:
    local: bool
    direct: bool
    other: tuple[str, ...]
    peak: float
    receivers: tuple[str, ...] | None
    playback: tuple[tuple[str, ...], ...]
    booster: str


def is_cable(name):
    # VB-CABLE's playback side: the virtual mic's input, never a place to listen.
    return name.lower().startswith(("cable input", "cable in 16"))


# EndpointFormFactor (mmdeviceapi.h): what Windows knows is plugged into an output.
SPEAKERS, LINE_LEVEL, HEADPHONES, HEADSET, HANDSET, SPDIF, DISPLAY = 1, 2, 3, 5, 6, 8, 9
LISTENERS = {SPEAKERS: "스피커", HEADPHONES: "이어폰", HEADSET: "헤드셋", HANDSET: "수화기",
             DISPLAY: "모니터", SPDIF: "디지털", LINE_LEVEL: "라인 출력"}
# Built-in and virtual devices have no container of their own.
NO_CONTAINER = ("", "00000000-0000-0000-0000-000000000000", "00000000-0000-0000-ffff-ffffffffffff")
AUDIBLE_PEAK = 1e-3  # -60 dBFS on the endpoint meter


def device_title(row):
    """A node title from Windows' properties, not from parsing the endpoint name: the hardware
    ("JBL Tour Pro 3"), except for one cable of a shared chip (HDMI, S/PDIF) where only the
    endpoint description tells the outputs apart ("LG ULTRAGEAR")."""
    # Windows numbers a second device of one model: "2- MiniFuse 1 Start".
    hardware = re.sub(r"^\d+-\s*", "", getattr(row, "hardware", "") or "")
    if hardware and getattr(row, "form", None) not in (SPDIF, DISPLAY):
        return hardware
    return getattr(row, "description", "") or row.name


@dataclass(frozen=True)
class Output:
    """One output endpoint as the map draws it."""
    name: str  # Windows friendly name: the key everywhere else
    title: str
    listener: str  # what is listened through: 이어폰, 스피커, ...
    level: float = 0
    muted: bool = False
    default: bool = False
    container: str = ""

    @property
    def sounding(self):
        return self.level > AUDIBLE_PEAK and not self.muted


def outputs(rows):
    """Every real output from the endpoint rows, keyed by name."""
    return {r.name: Output(r.name, device_title(r),
                           LISTENERS.get(getattr(r, "form", None), "출력"),
                           r.level, r.muted or getattr(r, "percent", None) == 0, r.default, getattr(r, "container", "") or "")
            for r in rows if not r.capture and not is_cable(r.name)}


def companion(mic, devices):
    """The output of the mic's own physical device (an interface, a headset), by ContainerId."""
    container = (getattr(mic, "container", "") or "").lower()
    if container in NO_CONTAINER:
        return ""
    return next((o.name for o in devices.values() if o.container.lower() == container), "")


def second_lane(local, other, devices, default="", partner=""):
    """The one more output drawn after Windows besides my voice's: Chrome playing elsewhere,
    else any output that is sounding (the Windows default first), else the Windows default,
    else the mic's own device. So whatever makes sound has a node."""
    sounding = sorted((o for o in devices.values() if o.sounding), key=lambda o: not o.default)
    for name in (*other, *(o.name for o in sounding), default, partner):
        if name in devices and name != local and not is_cable(name):
            return name
    return ""


def map_output(state, selected, available, default, monitoring):
    """The output drawn on the map: my voice's earphones while monitoring, otherwise live Chrome
    playback, otherwise the earphones picked for my voice (waiting), else the Windows default."""
    physical = [n for n in available if not is_cable(n)]
    if monitoring and selected in physical:
        return selected
    playback = routes(state, default)
    if playback.local and default in physical:
        return default
    for name in playback.other:
        if name in physical:
            return name
    if selected in physical:
        return selected
    return default if default in physical else ""


def routes(state, local_name, *, available=None):
    boosted = next((a for a in state.get("Apps") or []
                    if a["Key"] == "chrome" and a["IsBoosting"]), None)
    booster = ""
    if boosted:
        booster = "Volume Booster"
        if percent := boosted.get("EffectivePercent"):
            booster += f" {percent}%"
    peak = 0.0
    outputs = set()
    for row in state.get("Chrome") or []:
        if row["Muted"]:
            continue
        name = row["Output"]
        if boosted and state.get("Output"):
            name = state["Output"]["Name"]
        if available is not None and name not in available:
            continue
        outputs.add(name)
        peak = max(peak, row["Peak"])
    if not outputs:
        booster = ""
    direct = {n for n in outputs if is_cable(n)}
    receivers = state.get("Receivers")
    if receivers is not None:
        # The local preview is drawn separately from external capture clients.
        receivers = [n for n in receivers if n.casefold() not in ("audiotower", "speaking_recorder")]
    prefix = ("Chrome", booster, "Windows") if booster else ("Chrome", "Windows")
    playback = tuple(prefix + ((n, "가상 마이크") if is_cable(n) else (n,)) for n in sorted(outputs, key=lambda n: (n != local_name, n)))
    return Routes(local_name in outputs, bool(direct), tuple(sorted(outputs - direct - {local_name})),
                  peak, None if receivers is None else tuple(receivers),
                  playback, booster)



@dataclass(frozen=True)
class LiveRoutes:
    """Open destinations confirmed against the current Windows endpoint list."""
    local: str
    voice: bool
    chrome: bool
    preview: str


def live_routes(open_outputs, sharing, preview, physical, cable_available):
    local = next((n for n in open_outputs if n in physical and not is_cable(n)), "")
    return LiveRoutes(
        local,
        cable_available and any(is_cable(n) for n in open_outputs),
        cable_available and sharing,
        preview if cable_available and preview in physical else "",
    )


@dataclass(frozen=True)
class Lane:
    on: bool
    windows: bool
    muted: bool


def output_lane(out, *, voice, preview, chrome, muted=False):
    """A meter cannot identify the source of a local monitor or preview."""
    muted = muted or out.muted
    active = voice or preview or chrome or out.sounding
    windows = out.default or chrome or (out.sounding and not (voice or preview))
    return Lane(active and not muted, windows and not muted, muted)
