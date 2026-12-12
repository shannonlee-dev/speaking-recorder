"""The 소리 지도 metro map and the console's map actions (Qt, offscreen)."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - Qt is only installed in the Windows venv
    QApplication = None

from speaking_recorder.core.routes import Output, routes


def qt():
    app = QApplication.instance() or QApplication([])
    from speaking_recorder.qtui import theme
    theme.apply(app)
    return app


@unittest.skipIf(QApplication is None, "PySide6 required")
class MetroTests(unittest.TestCase):
    def setUp(self):
        qt()
        from speaking_recorder.qtui.metro import Metro
        from speaking_recorder.qtui.theme import CHROME, VOICE
        self.VOICE, self.CHROME = VOICE, CHROME
        self.map = Metro()
        self.map.resize(1400, 640)
        self.addCleanup(self.map.deleteLater)

    def test_map_includes_both_sides_of_interface_and_live_boost(self):
        m = self.map
        local = "Main Left/Right(2- MiniFuse 1 Start)"
        devices = {local: Output(local, "MiniFuse 1 Start", "라인 출력", .2, default=True)}
        state = {"Chrome": [dict(Output=local, Peak=.2, Muted=False)],
                 "Apps": [dict(Key="chrome", IsBoosting=True, EffectivePercent=155)]}

        def draw():
            m.draw("MiniFuse 1 Start", local, True, True, False, .2, 0, .1, True, "하드튠",
                   -25.4, -32.5, .2, routes(state, local), True, devices=devices,
                   default_output=local)
        draw()
        labels = m.texts()
        self.assertIn("마이크", labels)
        self.assertEqual(sum(n.startswith("MiniFuse 1") for n in labels), 2)  # input and output
        self.assertIn("Volume Booster 155%", labels)
        self.assertIn("boost", m.nodes)
        self.assertIn("라인 출력", labels)
        self.assertIn("내 목소리 · 재생 중", labels)
        running = {seg.key for seg in m.running(self.VOICE)}
        self.assertTrue({"mic", "tune", "local", "virtual"} <= running)
        self.assertIn("목소리", labels)
        self.assertIn("-25.4 dBFS", labels)
        self.assertIn("-32.5 dBFS", labels)
        self.assertIn("최종 입력 목표 약 -20 dBFS · 작음", labels)  # -32.5 is under the target
        self.assertIn("확인 중", labels)
        self.assertFalse(m.segment("share").on)
        state["Apps"][0]["IsBoosting"] = False
        draw()
        self.assertNotIn("boost", m.nodes)
        state["Receivers"] = ["Discord"]
        m.draw("MiniFuse 1", local, False, False, False, 0, 0, 0, True,
               "", None, -100, 0, routes(state, local), local_muted=True)
        self.assertIn("earphones", m.nodes)
        self.assertNotIn("earphones", m.active)  # muted in Windows
        self.assertEqual(m.running(self.VOICE), [])
        # Chrome reaches Windows only.
        self.assertEqual([seg.key for seg in m.running(self.CHROME)], [None])
        labels = m.texts()
        self.assertIn("Discord", labels)
        self.assertIn("송출 꺼짐", labels)
        self.assertIn("Chrome · 음소거", labels)  # the device station says why it is dark

    def test_tune_station_sits_between_input_and_outputs_and_is_passed_when_off(self):
        m = self.map
        mic = "Mic/Line/Inst 1-2(2- MiniFuse 1 Start)"

        def draw(tuned, effect):
            m.draw(mic, "Headphones", True, True, False, .2, 0, .1, True, effect,
                   -25.0, -30.0, .2, routes({}, "Headphones"), True, tuned=tuned)
            return m.texts()

        labels = draw(True, "하드튠 MAX")
        self.assertIn("오토튠", labels)
        self.assertIn("하드튠 MAX", labels)
        self.assertIn("tune", m.active)
        stations = {st.key: st for st in m.stations}
        self.assertLess(stations["input"].x, stations["tune"].x)  # input -> tune, left to right
        self.assertLess(stations["tune"].x, stations["earphones"].x)
        self.assertTrue(stations["tune"].transfer)

        labels = draw(False, "보정 없음")
        self.assertIn("꺼짐 · 통과", labels)
        self.assertNotIn("tune", m.active)
        self.assertTrue(m.segment("tune").on)  # the voice runs on past the tuner

    def test_every_sounding_output_is_a_lit_station(self):
        # Mic off, my voice set to MiniFuse, Edge playing on the Windows default JBL: Windows
        # and the JBL must be lit, never a map with sound but no running station.
        m = self.map
        fuse, jbl = "Main Left/Right(2- MiniFuse 1 Start)", "헤드폰(JBL Tour Pro 3)"

        def draw(local, default, levels, partner=""):
            devices = {fuse: Output(fuse, "MiniFuse 1 Start", "라인 출력",
                                    *levels.get(fuse, (0.0, False)), default=default == fuse),
                       jbl: Output(jbl, "JBL Tour Pro 3", "이어폰",
                                   *levels.get(jbl, (0.0, False)), default=default == jbl)}
            m.draw("Mic", local, False, False, False, 0, 0, 0, True, "", None, None, 0,
                   routes({}, local), default_output=default, devices=devices, partner=partner)
            return m.texts()

        labels = draw(fuse, jbl, {jbl: (.2, False)})
        self.assertEqual(m.lanes, [fuse, jbl])
        self.assertIn("local", m.active)  # the Windows hub
        self.assertIn("second", m.active)  # the JBL
        self.assertNotIn("earphones", m.active)  # my voice's MiniFuse waits
        self.assertIn("JBL Tour Pro 3", labels)
        self.assertIn("MiniFuse 1 Start", labels)
        self.assertIn("기본 출력 · 재생 중", labels)
        self.assertIn("내 목소리 · 대기", labels)
        self.assertTrue(m.segment("win1").on)  # Windows -> JBL runs
        self.assertFalse(m.segment("win0").on)
        stations = {st.key: st for st in m.stations}
        self.assertLess(stations["earphones"].y, stations["second"].y)  # stacked
        self.assertLess(stations["second"].y, stations["receivers"].y)
        self.assertFalse(m.nodes["earphones"].intersects(m.nodes["second"]))

        draw(fuse, jbl, {})  # silent
        self.assertNotIn("local", m.active)
        self.assertNotIn("second", m.active)
        self.assertIn("기본 출력 · 대기", m.texts())

        labels = draw(jbl, jbl, {jbl: (.2, False)})  # one device for both
        self.assertEqual(m.lanes, [jbl])
        self.assertIn("earphones", m.active)
        self.assertIn("기본 출력 · 재생 중", labels)
        self.assertIn("이어폰", labels)

        labels = draw(jbl, jbl, {}, partner=fuse)  # the mic's own device, unused
        self.assertEqual(m.lanes, [jbl, fuse])
        self.assertIn("마이크 장치 · 대기", labels)

        draw(fuse, jbl, {jbl: (.2, True)})  # muted in Windows: not sounding
        self.assertNotIn("second", m.active)

        draw(fuse, jbl, {fuse: (.2, False)})  # another app on my voice's device
        self.assertIn("earphones", m.active)
        self.assertIn("local", m.active)

    def test_segments_are_clickable_and_resume_by_drawing_in(self):
        m = self.map
        m.draw("Mic", "Phones", True, True, False, .2, 0, .1, True, "하드튠",
               -25.0, -30.0, .2, routes({}, "Phones"), True)
        keys = {seg.key for seg in m.segments if seg.key}
        self.assertTrue({"mic", "tune", "local", "virtual", "share", "win0"} <= keys)
        for key in ("mic", "local", "virtual", "share"):
            (ax, ay), (bx, by) = m.segment(key).points[-2:]
            x, y = (ax + bx) / 2, (ay + by) / 2  # a point on the line, away from stations
            self.assertEqual(m.edge_at(x, y), key)
        self.assertIsNone(m.edge_at(2, m.height() - 2))
        # Resuming draws the segment in; nothing animates when nothing changed.
        m.draw("Mic", "Phones", False, False, False, 0, 0, 0, True, "", None, None, 0,
               routes({}, "Phones"))
        self.assertFalse(m.segment("mic").on)
        self.assertIn("운행 중지", m.texts())  # where the service breaks
        m.draw("Mic", "Phones", True, False, False, .2, 0, 0, True, "", -20.0, None, .2,
               routes({}, "Phones"))
        self.assertIn("mic", m.started)

    def test_windows_to_cable_exists_only_for_direct_playback(self):
        m = self.map
        for direct, sharing in ((False, False), (False, True), (True, False), (True, True)):
            sessions = [dict(Output="CABLE Input", Peak=.2, Muted=False)] if direct else []
            m.draw("Mic", "USB", False, False, sharing, 0, 0, 0, True, "", None, None, 0,
                   routes({"Chrome": sessions}, "USB"))
            nodes = {st.key: (st.x, st.y) for st in m.stations}
            lines = [seg for seg in m.segments if seg.points[0] == nodes["local"]
                     and seg.points[-1] == nodes["virtual"]]
            self.assertEqual(len(lines), int(direct))
            self.assertEqual(m.segment("share").on, sharing)
            if direct:
                self.assertIn("직접 재생", m.texts())
                self.assertIn("local", m.active)

    def test_disconnected_cable_clears_sends_preview_and_clicks(self):
        m = self.map
        for width, height in ((1400, 640), (640, 380)):
            m.resize(width, height)
            for available in (True, False, True):
                m.draw("Mic", "USB", True, True, True, .1, .1, .1, available,
                       "", -22, -24, 0, routes({"Receivers": ["Discord"]}, "USB"),
                       preview=True)
                self.assertEqual("virtual" in m.active, available)
                self.assertEqual("receivers" in m.active, available)
                self.assertEqual(m.segment("preview") is not None, available)
                for key in ("virtual", "share", "preview"):
                    self.assertEqual(key in dict(m.edges), available)

    def test_preview_meter_is_not_evidence_for_a_second_windows_route(self):
        m = self.map
        m.draw("Mic", "USB", False, False, False, 0, 0, 0, True, "", None, None, .3,
               routes({}, "USB"), preview=True, devices={"USB": Output("USB", "USB", "", .3)})
        self.assertTrue(m.segment("preview").on)
        self.assertFalse(m.segment("win0").on)
        self.assertNotIn("local", m.active)

    def test_idle_readings_skip_rebuild_but_meter_and_resize_still_update(self):
        m = self.map
        def draw(level):
            m.draw("Mic", "USB", True, False, False, level, 0, 0, True,
                   "", -22, None, 0, routes({}, "USB"))
        draw(.1)
        with patch.object(m, "_build", wraps=m._build) as build:
            draw(.1)
            build.assert_not_called()
            draw(.3)
            self.assertEqual(next(s.peak for s in m.stations if s.key == "mic"), .3)
            m.show()
            QApplication.processEvents()
            before = m.nodes["earphones"].x()
            m.resize(640, 380)
            QApplication.processEvents()
            self.assertLess(m.nodes["earphones"].x(), before)
            m.hide()

    def test_final_listen_line_runs_only_while_previewing(self):
        m = self.map
        for name in ("MiniFuse 1", "Headphones"):
            for active in (False, True, False):
                m.draw("Mic", name, True, True, False, .1, 0, .1, True,
                       "", -22, -24, 0, routes({}, name), preview=active)
                line = m.segment("preview")
                self.assertEqual(line is not None, active)  # drawn only while it runs
                if not active:
                    continue
                self.assertTrue(line.on)
                stations = {st.key: st for st in m.stations}
                start, end = line.points[0], line.points[-1]
                self.assertEqual(start, (stations["virtual"].x, stations["virtual"].y))
                self.assertAlmostEqual(end[0], stations["earphones"].x)  # into my device

    def test_chrome_on_a_jack_lights_its_own_device(self):
        m = self.map
        jack, fuse = "헤드폰(Realtek(R) Audio)", "Main Left/Right(2- MiniFuse 1 Start)"
        devices = {jack: Output(jack, "Realtek(R) Audio", "이어폰", .3),
                   fuse: Output(fuse, "MiniFuse 1 Start", "라인 출력", default=True),
                   "HDMI": Output("HDMI", "LG ULTRAGEAR", "모니터")}

        def draw(local, chrome):
            state = {"Chrome": [dict(Output=chrome, Peak=.3, Muted=False)]}
            m.draw("", local, False, False, False, 0, .3, 0, True, "",
                   None, None, .3 if local == chrome else 0, routes(state, local),
                   devices=devices, default_output=fuse)
            return m.texts()

        labels = draw(jack, jack)
        self.assertIn("Realtek(R) Audio", labels)
        self.assertIn("Chrome · 재생 중", labels)
        self.assertIn("이어폰", labels)
        self.assertIn("earphones", m.active)
        self.assertTrue(m.segment("win0").on)  # Windows -> the jack
        self.assertEqual(m.lanes, [jack, fuse])  # and where every other app goes
        self.assertIn("기본 출력 · 대기", labels)

        labels = draw(fuse, "HDMI")  # Chrome on another device: through Windows to that lane
        self.assertEqual(m.lanes, [fuse, "HDMI"])
        self.assertIn("second", m.active)
        self.assertIn("LG ULTRAGEAR", labels)
        self.assertIn("모니터", labels)
        self.assertTrue(m.segment("win1").on)
        self.assertIn("기본 출력 · 대기", labels)  # MiniFuse: my voice's and the default


@unittest.skipIf(QApplication is None, "PySide6 required")
class TypeTests(unittest.TestCase):
    def test_all_four_pretendard_weights_are_bundled_and_distinct(self):
        from PySide6.QtGui import QFontDatabase, QFontInfo

        from speaking_recorder.qtui import theme

        qt()
        self.assertEqual(theme.load_fonts(), "Pretendard")
        self.assertEqual(set(QFontDatabase.styles("Pretendard")),
                         {"Regular", "Medium", "SemiBold", "Bold"})
        weights = [QFontInfo(theme.font(13, w)).weight()
                   for w in ("regular", "medium", "semibold", "bold")]
        self.assertEqual(weights, [400, 500, 600, 700])


@unittest.skipIf(QApplication is None, "PySide6 required")
class MapActionTests(unittest.TestCase):
    def setUp(self):
        qt()

    def test_edges_switch_their_own_connection(self):
        from speaking_recorder.qtui.console import Console
        from speaking_recorder.qtui.metro import Metro

        diagram = Metro()
        self.addCleanup(diagram.deleteLater)
        app = Mock(monitor_on=True, autotune_level=1, autotune_version=3, state="idle")
        desk = SimpleNamespace(app=app, view=Mock(local_index=0, cable_index=1), tune_back=None,
                               toggle_voice=Mock(), toggle_share=Mock(), toggle_preview=Mock(),
                               render=Mock(), endpoints=None, diagram=diagram, root=None)
        Console.toggle_edge(desk, "virtual")
        app.toggle_destination.assert_called_once_with(True)
        Console.toggle_edge(desk, "share")
        desk.toggle_share.assert_called_once()
        Console.toggle_edge(desk, "preview")
        desk.toggle_preview.assert_called_once()
        Console.toggle_edge(desk, "tune")  # tuned -> past the tuner, mic stays on
        app.toggle_listen.assert_called_with(0)
        app.autotune_level, app.autotune_version = 0, 0
        Console.toggle_edge(desk, "tune")  # and back to the version it had
        app.toggle_listen.assert_called_with(3)
        app.monitor_on = False
        Console.toggle_edge(desk, "local")  # mic off: start it towards my earphones only
        desk.view.monitor_output.current.assert_called_once_with(0)
        self.assertFalse(app.dual)
        desk.toggle_voice.assert_called_once()

        # Windows -> a device: other apps' sound moves there by the Windows default.
        phones = SimpleNamespace(name="Phones", capture=False, muted=False, percent=40,
                                 default=False, key="{phones}", apply=Mock())
        jbl = SimpleNamespace(name="JBL", capture=False, muted=False, percent=75, default=True,
                              key="{jbl}", apply=Mock(), hardware="JBL Tour Pro 3", form=3)
        desk.endpoints = SimpleNamespace(items={"a": phones, "b": jbl})
        desk.set_mute = lambda row, muted: Console.set_mute(desk, row, muted)
        desk.route_windows = lambda index: Console.route_windows(desk, index)
        desk.refresh_at = 9
        diagram.lanes = ["Phones", "JBL"]
        desk.toggle_voice.reset_mock()
        with patch("speaking_recorder.qtui.console.set_default") as make:
            Console.toggle_edge(desk, "win0")
            make.assert_called_once_with("{phones}")  # radio: the old default goes dark
            self.assertEqual(desk.refresh_at, 0)
            desk.toggle_voice.assert_not_called()  # never the mic or the tuner
            app.toggle_listen.reset_mock()
            Console.toggle_edge(desk, "win1")  # the lit default: Windows cannot send nowhere
            make.assert_called_once()
            app.show_warning.assert_called_once()
            self.assertIn("Windows에서 지원하지 않습니다", app.show_warning.call_args.args[1])
            jbl.muted = True
            Console.toggle_edge(desk, "win1")  # muted: the click unmutes it
            jbl.apply.assert_called_once_with(75, False)
            make.assert_called_once()
        app.toggle_listen.assert_not_called()

    def test_preview_restores_dual_without_turning_on_a_mic(self):
        from speaking_recorder.qtui.console import Console
        desk = Console.__new__(Console)
        desk.app = Mock(state="idle", monitor_on=True, dual=True)
        desk.view = Mock()
        desk.app.is_cable.return_value = True
        desk.preview = Mock(active=False)
        desk.app.toggle_destination.side_effect = lambda cable: setattr(desk.app, "dual", False)
        desk.preview.start.side_effect = lambda name: setattr(desk.preview, "active", True)
        desk.preview.stop.side_effect = lambda: setattr(desk.preview, "active", False)
        desk.node_devices = {"local": SimpleNamespace(name="MiniFuse")}
        desk.toggle_preview()
        desk.app.toggle_destination.assert_called_once_with(False)
        desk.app.dual = False
        desk.toggle_preview()
        desk.app.both_outputs.assert_called_once()
        desk.app.monitor_on = False
        desk.toggle_preview()
        desk.app.toggle_monitor.assert_not_called()
        desk.app.both_outputs.assert_called_once()

    def test_device_dialog_applies_live_and_cancel_restores(self):
        from speaking_recorder.qtui.console import Console
        from speaking_recorder.qtui.kit import Root

        root = Root()
        self.addCleanup(root.destroy)
        row = SimpleNamespace(name="Main Left/Right(2- MiniFuse 1 Start)", percent=26,
                              muted=False, apply=Mock())
        desk = SimpleNamespace(host=None, app=Mock(), root=root)
        sheet = Console.device_dialog(desk, row)
        QApplication.processEvents()
        row.apply.assert_not_called()  # opening changes nothing
        sheet.volume.setValue(60)
        row.apply.assert_called_with(60, False)  # while dragging, no 적용 button
        sheet.mute.setChecked(True)
        row.apply.assert_called_with(60, True)
        sheet.cancel()
        row.apply.assert_called_with(26, False)  # back to what it was
        self.assertFalse(sheet.isVisible())


@unittest.skipIf(QApplication is None or sys.platform != "win32", "PySide6 on Windows required")
class AppShellTests(unittest.TestCase):
    def setUp(self):
        qt()

    def test_map_starts_private_and_stops_both_routes(self):
        import tempfile
        from pathlib import Path

        sys.path.insert(0, str(Path(__file__).parent))
        from test_recorder import FakeAudio

        from speaking_recorder.qtui import kit
        from speaking_recorder.ui import controller

        root = kit.Root()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(controller, "desktop_folder", return_value=Path(folder)), \
                patch.object(controller, "settings_file", return_value=Path(folder) / "prefs.json"), \
                patch("speaking_recorder.qtui.dialogs.notice"):
            app = controller.RecorderApp(root, FakeAudio())
            desk = app.console
            QApplication.processEvents()
            self.assertIs(root.centralWidget().parent(), root)  # the shell, not the studio
            self.assertFalse(app.monitor_on)
            self.assertFalse(desk.stereo.active)
            self.assertTrue(desk.on_page(desk.home))
            self.assertFalse(desk.on_page(app.view.body))
            self.assertEqual(desk.tabs["map"].property("on"), "true")
            desk.show_video()
            self.assertFalse(desk.on_page(desk.home))
            self.assertTrue(desk.on_page(desk.video.frame))
            self.assertFalse(app.monitor_on or desk.stereo.active)
            desk.show_studio()
            self.assertTrue(desk.on_page(app.view.body))
            self.assertEqual(desk.tabs["studio"].property("on"), "true")
            desk.show_map()
            desk.render()  # the map draws from the controller's state without errors
            self.assertTrue(desk.diagram.stations)
            app.monitor_on = True
            app.toggle_monitor = Mock()
            desk.stereo = SimpleNamespace(active=True, stop=Mock())
            desk.stop_all()
            desk.stereo.stop.assert_called_once()
            app.toggle_monitor.assert_called_once()
            desk.close()
            root.after_cancel(app.poll_id)


if __name__ == "__main__":
    unittest.main()
