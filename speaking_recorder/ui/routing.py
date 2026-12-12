"""Read one set of engine and endpoint observations for all console pages."""

from dataclasses import dataclass

from ..core.routes import LiveRoutes, live_routes, outputs


def cable_pair(rows):
    source = next((d for d in rows if d.capture and d.name.lower().startswith("cable output")), None)
    sink = next((d for d in rows if not d.capture and d.name.lower().startswith("cable input")), None)
    return source, sink


def muted(row):
    return bool(row and (row.muted or row.percent == 0))


@dataclass(frozen=True)
class Routing:
    live: LiveRoutes
    devices: dict
    cable: object
    sink: object
    available: bool
    audible: bool
    music: bool

    @property
    def voice(self):
        return self.live.voice and self.audible

    @property
    def local(self):
        return bool(self.live.local and self.audible and not self.devices[self.live.local].muted)

    @property
    def cable_muted(self):
        return muted(self.cable) or muted(self.sink)


def routing(desk):
    app = desk.app
    rows = desk.endpoints.items.values() if desk.endpoints else ()
    devices = outputs(rows)
    cable, sink = cable_pair(rows)
    available = desk.cable is not None and cable is not None and sink is not None
    targets = app.monitor.open_outputs if app.monitor_on else ()
    preview = desk.preview.target if desk.preview.active and desk.preview.stream.active else ""
    live = live_routes(targets, desk.stereo.active and desk.stereo.healthy(),
                       preview, devices, available)
    return Routing(live, devices, cable, sink, available,
                   bool(live.local or live.voice) and desk.view.monitor_volume.get() > 0,
                   live.chrome and desk.stereo.gain > 0)
