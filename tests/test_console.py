import gc
import struct
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from speaking_recorder.core.stereo import StereoSend, cable_output


class StereoTests(unittest.TestCase):
    def test_preview_copies_both_channels_without_gain_and_rejects_feedback(self):
        from speaking_recorder.core.stereo import CablePreview
        audio = Mock()
        audio.query_hostapis.return_value = [{"name": "Windows WASAPI"}]
        audio.query_devices.return_value = [
            dict(name="CABLE Output(VB-Audio)", hostapi=0, max_input_channels=2),
            dict(name="CABLE Input(VB-Audio)", hostapi=0, max_output_channels=2),
            dict(name="MiniFuse", hostapi=0, max_output_channels=2)]
        preview = CablePreview(audio)
        self.assertFalse(preview.active)
        for name in ("CABLE Input(VB-Audio)", "Missing"):
            with self.assertRaises(ValueError):
                preview.start(name)
        audio.RawStream.assert_not_called()
        preview.start("MiniFuse")
        opts = audio.RawStream.call_args.kwargs
        self.assertEqual(opts["device"], (0, 2))
        self.assertEqual(opts["dtype"], "float32")
        pcm = struct.pack("<4f", .123456, -.98765, 0, 1)
        result = bytearray(len(pcm))
        opts["callback"](pcm, result, 2, None, None)
        self.assertEqual(result, pcm)
        preview.stop()
        self.assertFalse(preview.active)
        audio.RawStream.return_value.close.assert_called_once()

    @unittest.skipUnless(sys.platform == "win32", "Windows Tk")
    def test_preview_restores_dual_without_turning_on_a_mic(self):
        from speaking_recorder.ui.console import Console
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

    def test_only_standard_wasapi_cable(self):
        audio = Mock()
        audio.query_hostapis.return_value = [{"name": "Windows WASAPI"}]
        audio.query_devices.return_value = [
            dict(name=n, hostapi=0, max_output_channels=2)
            for n in ("CABLE In 16ch", "Speakers", "CABLE Input(VB-Audio Virtual Cable)")
        ]
        self.assertEqual(cable_output(audio), 2)
        audio.query_devices.return_value.pop()
        self.assertIsNone(cable_output(audio))

    def test_stereo_is_off_then_scales_both_channels_and_pads_silence(self):
        capture, audio = Mock(), Mock()
        capture.read.return_value = struct.pack("<hh", 10000, -10000)
        capture.dropped.return_value = 0
        sender = StereoSend(audio, capture)
        self.assertFalse(sender.active)
        capture.start.assert_not_called()
        sender.gain = 0.5
        sender.start(4)
        self.assertTrue(sender.active)
        out = bytearray(8)
        audio.RawOutputStream.call_args.kwargs["callback"](out, 2, None, None)
        self.assertEqual(struct.unpack("<4h", out), (5000, -5000, 0, 0))
        self.assertAlmostEqual(sender.level.db, -19.34, places=1)
        sender.gain = 0
        for _ in range(150):
            sender._render(bytearray(3840), 960, None, None)
        self.assertEqual(sender.level.db, -100)
        sender.stop()
        sender.stop()
        capture.stop.assert_called_once()
        self.assertFalse(sender.active)

    def test_failed_start_releases_loopback(self):
        audio, capture = Mock(), Mock()
        audio.RawOutputStream.return_value.start.side_effect = OSError("busy")
        sender = StereoSend(audio, capture)
        with self.assertRaises(OSError):
            sender.start(1)
        capture.stop.assert_called_once()
        audio.RawOutputStream.return_value.close.assert_called_once()
        self.assertFalse(sender.active)


@unittest.skipUnless(sys.platform == "win32", "Windows Tk")
class ConsoleTests(unittest.TestCase):
    def setUp(self):
        # Registered first, so it runs after each test's root.destroy cleanup: collect the
        # Tk cycles on the main thread before a later test's worker thread triggers GC
        # (Tcl_AsyncDelete aborts the run otherwise). Same reason as GuiTests.destroy.
        self.addCleanup(gc.collect)

    def test_map_starts_private_and_stops_both_routes(self):
        import tkinter as tk
        from unittest.mock import patch
        from test_recorder import FakeAudio
        from speaking_recorder.ui import controller

        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        with patch.object(controller, "desktop_folder"), patch.object(controller, "settings_file"):
            from pathlib import Path
            import tempfile
            with tempfile.TemporaryDirectory() as folder:
                controller.desktop_folder.return_value = Path(folder)
                controller.settings_file.return_value = Path(folder) / "prefs.json"
                app = controller.RecorderApp(root, FakeAudio())
                desk = app.console
                self.assertFalse(app.monitor_on)
                self.assertFalse(desk.stereo.active)
                self.assertTrue(desk.home.winfo_manager())
                self.assertFalse(app.view.body.winfo_manager())
                desk.show_video()
                self.assertFalse(desk.home.winfo_manager())
                self.assertTrue(desk.video.frame.winfo_manager())
                desk.video.mic.current(1)
                desk.video.update()
                self.assertFalse(app.monitor_on or desk.stereo.active)
                self.assertIn("CABLE Output", desk.video.guide["text"])
                desk.show_studio()
                self.assertFalse(desk.video.frame.winfo_manager())
                self.assertTrue(app.view.body.winfo_manager())
                desk.show_map()
                app.monitor_on = True
                app.toggle_monitor = Mock()
                desk.stereo = SimpleNamespace(active=True, stop=Mock())
                desk.stop_all()
                desk.stereo.stop.assert_called_once()
                app.toggle_monitor.assert_called_once()
                desk.close()
                root.after_cancel(app.poll_id)

    def test_map_includes_both_sides_of_interface_and_live_boost(self):
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram, MINT
        from speaking_recorder.core.routes import routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=694, height=240)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        local = "Main Left/Right(2- MiniFuse 1 Start)"
        state = {"Chrome": [dict(Output=local, Peak=.2, Muted=False)],
                 "Apps": [dict(Key="chrome", IsBoosting=True, EffectivePercent=155)]}
        def draw():
            diagram.draw("Mic/Line/Inst 1-2(2- MiniFuse 1 Start)", local, True, True,
                         False, .2, 0, .1, True, "하드튠", -25.4, -32.5,
                         .2, routes(state, local), True)
        draw()
        labels = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
        self.assertNotIn("input0", diagram.nodes)
        self.assertNotIn("step0", diagram.nodes)
        self.assertIn("마이크", labels)
        self.assertGreaterEqual(labels.count("MiniFuse 1"), 2)
        self.assertIn("Volume Booster 155%", labels)
        self.assertIn("이어폰", labels)
        def wires(color):
            return [i for i in canvas.find_all() if canvas.type(i) == "line"
                    and canvas.itemcget(i, "arrow") == "last"
                    and canvas.itemcget(i, "fill") == color]
        self.assertEqual(len(wires(MINT)), 5)
        self.assertIn("공유 꺼짐", labels)
        self.assertIn("목소리", labels)
        self.assertIn("-25.4 dBFS", labels)
        self.assertIn("-32.5 dBFS", labels)
        self.assertIn("확인 중", labels)
        state["Apps"][0]["IsBoosting"] = False
        draw()
        self.assertNotIn("boost", diagram.nodes)
        state["Receivers"] = ["Discord"]
        diagram.draw("MiniFuse 1", local, False, False, False, 0, 0, 0, True,
                     "", None, -100, 0, routes(state, local), local_muted=True)
        from speaking_recorder.ui.signal_map import BLUE
        self.assertEqual(len(wires(MINT)), 0)
        self.assertEqual(len(wires(BLUE)), 1)  # Chrome to Windows only
        labels = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
        self.assertIn("Discord", labels)
        self.assertIn("송출 꺼짐", labels)
        self.assertIn("음소거", labels)

    def test_preview_edge_connects_cable_to_windows_only_when_enabled(self):
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram
        from speaking_recorder.core.routes import routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=694, height=225)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        for name in ("MiniFuse 1", "Headphones"):
            for active in (False, True, False):
                diagram.draw("Mic", name, True, True, False, .1, 0, .1, True,
                             "", -22, -24, 0, routes({}, name), preview=active)
                edges = canvas.find_withtag("preview-edge")
                self.assertEqual(len(edges), int(active))
                if active:
                    x, start, _, end = canvas.coords(edges[0])
                    self.assertGreater(start, end)
                    for key in ("local", "virtual"):
                        left, _, width, _ = diagram.nodes[key]
                        self.assertTrue(left < x < left+width)
                    self.assertEqual(canvas.itemcget(edges[0], "arrow"), "last")

    def test_headphones_bypass_inactive_interface_and_reconnect(self):
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram, MINT
        from speaking_recorder.core.routes import routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=694, height=225)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        def draw(name, present):
            state = {"Chrome": [dict(Output=name, Peak=.3, Muted=False)]}
            diagram.draw("", name, False, False, False, 0, .3, 0, True, "",
                         None, None, .3, routes(state, name), interface_present=present)
            return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
        jack = "헤드폰(Realtek(R) Audio)"
        labels = draw(jack, False)
        self.assertIn("이어폰", labels)
        self.assertIn("MiniFuse 1 · 연결 끊김", labels)
        self.assertNotIn("interface", diagram.nodes)
        edges = [canvas.coords(i) for i in canvas.find_all() if canvas.type(i) == "line"
                 and canvas.itemcget(i, "fill") == MINT and canvas.itemcget(i, "arrow") == "last"]
        self.assertEqual(len(edges), 1)
        self.assertGreater(edges[0][-2]-edges[0][0], .15*canvas.winfo_width())
        self.assertIn("MiniFuse 1 · 미사용", draw(jack, True))
        self.assertIn("오인페 출력", draw("Main Left/Right(2- MiniFuse 1 Start)", True))
        self.assertIn("interface", diagram.nodes)
        self.assertNotIn("이어폰", draw("HDMI Monitor", False))

    def test_device_changes_only_on_apply_and_detached_device_is_rejected(self):
        from unittest.mock import patch
        from speaking_recorder.endpoints import Endpoint

        row = Endpoint("USB", False, None, 21)
        with patch("speaking_recorder.endpoints.call") as call:
            row.apply(43, True)
            self.assertEqual([args.args[1] for args in call.call_args_list], [7, 14])
            self.assertAlmostEqual(call.call_args_list[0].args[2].value, 0.43)
            row.volume = None
            with self.assertRaises(OSError):
                row.apply(80, False)
            self.assertEqual(call.call_count, 2)

    def test_no_browser_never_falls_back_to_system_capture(self):
        from unittest.mock import patch
        from speaking_recorder.chrome import ChromeCapture

        with patch("speaking_recorder.chrome.chrome_window", side_effect=OSError("closed")), \
                patch("speaking_recorder.tune.native._load") as lib:
            capture = ChromeCapture()
            with self.assertRaises(OSError):
                capture.start()
            lib.return_value.ta_loopback_start.assert_not_called()
            lib.return_value.ta_loopback_start_process.assert_not_called()


class BoosterControls(unittest.TestCase):
    def test_gain_is_separate_from_session_and_preserves_other_boosts(self):
        from speaking_recorder.booster import Controls, db_label

        controls = Controls()
        self.assertIsNone(controls.take()["Settings"])
        controls.session("chrome", percent=36)
        controls.session("chrome", muted=True)
        controls.boost("chrome", 175)
        controls.boost("music", 230)
        payload = controls.take()
        self.assertEqual(payload["Changes"], [{"Key": "chrome", "Percent": 36, "Mute": True}])
        self.assertEqual(payload["Settings"]["Apps"]["chrome"]["Percent"], 175)
        controls.boost("chrome", 100)
        self.assertEqual(list(controls.take()["Settings"]["Apps"]), ["music"])
        self.assertEqual(controls.take()["Changes"], [])
        self.assertEqual(db_label(None), "측정 대기")
        self.assertEqual(db_label(-100), "무음")
        self.assertEqual(db_label(-12.35), "-12.3 dBFS")
