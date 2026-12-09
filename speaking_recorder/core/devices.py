"""Pick microphones and monitoring outputs from the audio driver's device list."""

from __future__ import annotations

LOW_LATENCY_HOST = "Windows WASAPI"


def microphone_choices(audio) -> tuple[list[tuple[int, str]], int]:
    """One endpoint list, without exposing the same hardware through every driver."""
    hosts = audio.query_hostapis()
    inputs = [
        (i, item) for i, item in enumerate(audio.query_devices()) if item["max_input_channels"] > 0
    ]
    if not inputs:
        return [], -1
    priority = {"Windows WASAPI": 1, "MME": 0, "Windows DirectSound": 2, "Windows WDM-KS": 3}
    host = min(
        (item["hostapi"] for _, item in inputs), key=lambda i: priority.get(hosts[i]["name"], 4)
    )
    selected = [(i, item) for i, item in inputs if item["hostapi"] == host]
    # 기본 장치의 별칭을 제거하여 동일한 마이크가 중복 표시되지 않게 한다.
    selected = [
        (i, item)
        for i, item in selected
        if not item["name"].startswith(
            (
                "Microsoft 사운드 매퍼",
                "Microsoft Sound Mapper",
                "주 사운드 캡처",
                "Primary Sound Capture",
            )
        )
    ]
    default = hosts[host].get("default_input_device", audio.default.device[0])
    if selected and default not in [i for i, _ in selected]:
        default = selected[0][0]
    choices = []
    counts = {}
    for index, item in sorted(selected, key=lambda pair: pair[0] != default):
        name = item["name"].strip()
        if "USB Advanced Audio Device" in name:
            name = "USB 마이크"
        elif name.startswith(
            ("머리에 거는 수화기(", "머리에 거는 수화기 (", "Headset (")
        ) and name.endswith(")"):
            name = name[name.index("(") + 1 : -1] + " 마이크"
        counts[name] = counts.get(name, 0) + 1
        label = name if counts[name] == 1 else f"{name} {counts[name]}"
        if index == default:
            label += " (기본)"
        choices.append((index, label))
    return choices, default


def _hardware(name: str) -> str:
    """'스피커(USB Audio Device)' -> 'USB Audio Device' (the physical device part)."""
    name = name.strip()
    if "(" not in name:
        return name
    return name[name.index("(") + 1 :].rstrip(")").strip()


def monitor_input(audio, device: int) -> int:
    """The same microphone under the low-latency host when available."""
    devices = audio.query_devices()
    hosts = audio.query_hostapis()
    name = devices[device]["name"].strip()
    fast = next((i for i, h in enumerate(hosts) if h["name"] == LOW_LATENCY_HOST), None)
    if fast is None or devices[device]["hostapi"] == fast:
        return device
    # MME truncates names to 31 characters, so compare by prefix.
    twin = next(
        (
            i
            for i, item in enumerate(devices)
            if item["hostapi"] == fast
            and item["max_input_channels"] > 0
            and item["name"].strip().startswith(name)
        ),
        None,
    )
    return device if twin is None else twin


def output_choices(audio, device: int) -> tuple[list[tuple[int, str]], int]:
    """Outputs usable with the monitor input; prefer the mic's own hardware (headset)."""
    devices = audio.query_devices()
    hosts = audio.query_hostapis()
    source = monitor_input(audio, device)
    host = devices[source]["hostapi"]
    outputs = [
        (i, item["name"].strip())
        for i, item in enumerate(devices)
        if item["hostapi"] == host and item["max_output_channels"] > 0
    ]
    if not outputs:
        return [], -1
    hardware = _hardware(devices[source]["name"])
    same = next((i for i, name in outputs if _hardware(name) == hardware), None)
    default = hosts[host].get("default_output_device", -1)
    indices = [i for i, _ in outputs]
    preferred = same if same is not None else (default if default in indices else indices[0])
    labels = [
        (i, name + (" (마이크와 같은 장치)" if i == same else " (기본)" if i == default else ""))
        for i, name in outputs
    ]
    return labels, preferred
