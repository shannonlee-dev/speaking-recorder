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
    interface: str


def interface_name(device):
    # The user has earphones plugged into this interface. Windows sees only its output.
    match = re.search(r"\bMiniFuse\s*1\b", device, re.I)
    return "MiniFuse 1" if match else ""


def output_steps(device):
    if interface := interface_name(device):
        return (interface, "이어폰")
    if device.lower().startswith("cable input"):
        return (device, "가상 마이크")
    return (device,)


def map_output(state, selected, available, default, monitoring):
    """Resolve the diagram independently of the monitor's saved output preference."""
    physical = [n for n in available if not n.lower().startswith(("cable input", "cable in 16"))]
    if monitoring and selected in physical:
        return selected
    playback = routes(state, default)
    if not playback.local:
        for name in playback.other:
            if name in physical:
                return name
    if default in physical:
        return default
    return selected if selected in physical else ""


def headphone_label(name):
    folded = name.casefold()
    if any(part in folded for part in ("이어폰", "헤드폰", "헤드셋", "headphone", "headset", "earphone")):
        return "이어폰"
    if "realtek" in folded and folded.startswith(("스피커", "speakers")):
        return "이어폰 / 스피커"
    return ""


def routes(state, local_name):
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
        outputs.add(name)
        peak = max(peak, row["Peak"])
    direct = {n for n in outputs if n.lower().startswith(("cable input", "cable in 16"))}
    receivers = state.get("Receivers")
    if receivers is not None:
        # The local preview is drawn separately from external capture clients.
        receivers = [n for n in receivers if n.casefold() not in ("audiotower", "speaking_recorder")]
    prefix = ("Chrome", booster, "Windows") if booster else ("Chrome", "Windows")
    playback = tuple(prefix + output_steps(n) for n in sorted(outputs, key=lambda n: (n != local_name, n)))
    return Routes(local_name in outputs, bool(direct), tuple(sorted(outputs - direct - {local_name})),
                  peak, None if receivers is None else tuple(receivers),
                  playback, booster, interface_name(local_name))

