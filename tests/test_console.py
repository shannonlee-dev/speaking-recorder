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
        from speaking_recorder.core.routes import Output
        local = "Main Left/Right(2- MiniFuse 1 Start)"
        devices = {local: Output(local, "MiniFuse 1 Start", "라인 출력", .2, default=True)}
        state = {"Chrome": [dict(Output=local, Peak=.2, Muted=False)],
                 "Apps": [dict(Key="chrome", IsBoosting=True, EffectivePercent=155)]}
        def draw():
            diagram.draw("MiniFuse 1 Start", local, True, True,
                         False, .2, 0, .1, True, "하드튠", -25.4, -32.5,
                         .2, routes(state, local), True, devices=devices, default_output=local)
        draw()
        labels = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
        self.assertNotIn("input0", diagram.nodes)
        self.assertNotIn("step0", diagram.nodes)
        self.assertIn("마이크", labels)
        self.assertEqual(sum(n.startswith("MiniFuse 1") for n in labels), 2)  # its input and output
        self.assertIn("Volume Booster 155%", labels)
        self.assertIn("라인 출력", labels)
        self.assertIn("내 목소리 · 재생 중", labels)
        def wires(color):
            return [i for i in canvas.find_all() if canvas.type(i) == "line"
                    and canvas.itemcget(i, "arrow") == "last"
                    and canvas.itemcget(i, "fill") == color]
        self.assertEqual(len(wires(MINT)), 6)  # mic, tune, 2 splits, device, listener
        self.assertIn("공유 꺼짐", labels)
        self.assertIn("목소리", labels)
        self.assertIn("-25.4 dBFS", labels)
        self.assertIn("-32.5 dBFS", labels)
        self.assertIn("최종 입력 목표 약 -20 dBFS · 작음", labels)  # -32.5 is below the target
        self.assertIn("확인 중", labels)
        state["Apps"][0]["IsBoosting"] = False
        draw()
        self.assertNotIn("boost", diagram.nodes)
        state["Receivers"] = ["Discord"]
        diagram.draw("MiniFuse 1", local, False, False, False, 0, 0, 0, True,
                     "", None, -100, 0, routes(state, local), local_muted=True)
        self.assertIn("earphones", diagram.nodes)
        self.assertNotIn("earphones", diagram.active)  # muted in Windows
        from speaking_recorder.ui.signal_map import BLUE
        self.assertEqual(len(wires(MINT)), 0)
        self.assertEqual(len(wires(BLUE)), 1)  # Chrome to Windows only
        labels = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]
        self.assertIn("Discord", labels)
        self.assertIn("송출 꺼짐", labels)
        self.assertIn("Chrome · 음소거", labels)  # the device node says why it is dark

    def test_tune_node_sits_between_input_and_outputs_and_is_bypassed_when_off(self):
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram
        from speaking_recorder.core.routes import routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=694, height=225)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        mic = "Mic/Line/Inst 1-2(2- MiniFuse 1 Start)"

        def draw(tuned, effect):
            diagram.draw(mic, "Headphones", True, True, False, .2, 0, .1, True, effect,
                         -25.0, -30.0, .2, routes({}, "Headphones"), True, tuned=tuned)
            return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]

        labels = draw(True, "하드튠 MAX")
        self.assertIn("오토튠", labels)
        self.assertIn("하드튠 MAX", labels)
        a, _, width, _ = diagram.nodes["input"]
        t, _, tune_width, _ = diagram.nodes["tune"]
        self.assertLess(a + width, t)  # input -> tune, left to right
        self.assertLess(t + tune_width, diagram.nodes["local"][0])
        self.assertFalse(canvas.find_withtag("tune-bypass"))

        labels = draw(False, "보정 없음")
        self.assertIn("꺼짐 · 우회", labels)
        bypass = canvas.find_withtag("tune-bypass")
        self.assertEqual(len(bypass), 1)
        xs = canvas.coords(bypass[0])[0::2]
        self.assertLessEqual(min(xs), t)  # starts before the tuner
        self.assertGreaterEqual(max(xs), t + tune_width)  # and rejoins after it
        self.assertLess(min(canvas.coords(bypass[0])[1::2]), diagram.nodes["tune"][1] - 25)  # above it

    def test_every_sounding_output_is_a_green_node(self):
        # Mic off, my voice set to MiniFuse, Edge playing on the Windows default JBL: Windows and
        # the JBL must be lit, never a map with sound but no active node.
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram, MINT
        from speaking_recorder.core.routes import Output, routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=694, height=225)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        fuse, jbl = "Main Left/Right(2- MiniFuse 1 Start)", "헤드폰(JBL Tour Pro 3)"

        def draw(local, default, levels, partner=""):
            devices = {fuse: Output(fuse, "MiniFuse 1 Start", "라인 출력",
                                    *levels.get(fuse, (0.0, False)), default=default == fuse),
                       jbl: Output(jbl, "JBL Tour Pro 3", "이어폰",
                                   *levels.get(jbl, (0.0, False)), default=default == jbl)}
            diagram.draw("Mic", local, False, False, False, 0, 0, 0, True, "", None, None, 0,
                         routes({}, local), default_output=default, devices=devices, partner=partner)
            return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]

        labels = draw(fuse, jbl, {jbl: (.2, False)})
        self.assertEqual(diagram.lanes, [fuse, jbl])
        self.assertIn("local", diagram.active)  # the Windows node
        self.assertIn("second", diagram.active)  # the JBL node
        self.assertNotIn("earphones", diagram.active)  # my voice's MiniFuse waits
        self.assertIn("JBL Tour Pro 3", labels)
        self.assertIn("MiniFuse 1 Start", labels)
        self.assertIn("기본 출력 · 재생 중", labels)
        self.assertIn("내 목소리 · 대기", labels)
        self.assertNotIn("기본 출력 · JBL Tour Pro 3", labels)  # a lane already shows it
        lit = [canvas.coords(i) for i in canvas.find_all() if canvas.type(i) == "line"
               and canvas.itemcget(i, "fill") == MINT and canvas.itemcget(i, "arrow") == "last"]
        left, y, _, _ = diagram.nodes["second"]
        self.assertTrue(any(abs(c[-2] + 2 - left) < 3 and abs(c[-1] - y) < 3 for c in lit))
        a, _, _, half = diagram.nodes["earphones"]
        _, y2, _, half2 = diagram.nodes["second"]
        self.assertLess(diagram.nodes["earphones"][1] + half, y2 - half2)  # stacked, no overlap
        _, y3, _, half3 = diagram.nodes["virtual"]
        _, y4, _, half4 = diagram.nodes["receivers"]
        self.assertLess(y2 + half2, y4 - half4)

        labels = draw(fuse, jbl, {})  # silent
        self.assertNotIn("local", diagram.active)
        self.assertNotIn("second", diagram.active)
        self.assertIn("기본 출력 · 대기", labels)

        labels = draw(jbl, jbl, {jbl: (.2, False)})  # one device for both
        self.assertEqual(diagram.lanes, [jbl])
        self.assertIn("earphones", diagram.active)
        self.assertIn("기본 출력 · 재생 중", labels)
        self.assertIn("이어폰", labels)

        labels = draw(jbl, jbl, {}, partner=fuse)  # the mic's own device, unused
        self.assertEqual(diagram.lanes, [jbl, fuse])
        self.assertIn("마이크 장치 · 대기", labels)

        draw(fuse, jbl, {jbl: (.2, True)})  # muted in Windows: not sounding
        self.assertNotIn("second", diagram.active)

        labels = draw(fuse, jbl, {fuse: (.2, False)})  # another app on my voice's device
        self.assertIn("earphones", diagram.active)
        self.assertIn("local", diagram.active)

    def test_edges_are_clickable_and_switch_their_connection(self):
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram
        from speaking_recorder.ui.console import Console
        from speaking_recorder.core.routes import routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=694, height=225)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        diagram.draw("Mic", "Phones", True, True, False, .2, 0, .1, True, "하드튠",
                     -25.0, -30.0, .2, routes({}, "Phones"), True)
        keys = {tag[5:] for i in canvas.find_withtag("edge") for tag in canvas.gettags(i)
                if tag.startswith("edge=")}
        self.assertTrue({"mic", "tune", "local", "virtual", "share", "win0"} <= keys)
        # My voice reaches its device over Windows, on an edge of its own.
        voice = canvas.coords(canvas.find_withtag("edge=local")[0])
        left, y, width, half = diagram.nodes["local"]
        self.assertLess(min(voice[1::2]), y - half)  # above the Windows node
        self.assertAlmostEqual(voice[-2] + 2, diagram.nodes["earphones"][0], delta=1)
        for key in ("mic", "virtual", "share"):
            item = canvas.find_withtag(f"edge={key}")[0]
            x1, y1, x2, y2 = canvas.bbox(item)
            # A point on the line itself, away from the nodes.
            coords = canvas.coords(item)
            x, y = (coords[2] + coords[4]) / 2, (coords[3] + coords[5]) / 2
            self.assertEqual(diagram.edge_at(x, y), key)
        self.assertIsNone(diagram.edge_at(2, canvas.winfo_height() - 2))

        app = Mock(monitor_on=True, autotune_level=1, autotune_version=3, state="idle")
        desk = SimpleNamespace(app=app, view=Mock(local_index=0, cable_index=1), tune_back=None,
                               toggle_voice=Mock(), toggle_share=Mock(), toggle_preview=Mock(),
                               render=Mock(), endpoints=None, diagram=diagram)
        Console.toggle_edge(desk, "virtual")
        app.toggle_destination.assert_called_once_with(True)
        Console.toggle_edge(desk, "share")
        desk.toggle_share.assert_called_once()
        Console.toggle_edge(desk, "tune")  # tuned -> around the tuner, mic stays on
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
        from unittest.mock import patch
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
        with patch("speaking_recorder.ui.console.set_default") as make:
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

    def test_a_bigger_map_draws_bigger(self):
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram
        from speaking_recorder.core.routes import routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=1400, height=560)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        diagram.draw("Mic", "Phones", False, False, False, 0, 0, 0, True, "", None, None, 0,
                     routes({}, "Phones"))
        self.assertAlmostEqual(diagram.zoom, 1.6)
        self.assertEqual(diagram.small.cget("size"), 14)
        self.assertEqual(diagram.list_small.cget("size"), 9)  # the device list stays as it was
        self.assertGreater(diagram.nodes["local"][3], 36)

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

    def test_chrome_on_a_jack_lights_its_own_device_node(self):
        import tkinter as tk
        from speaking_recorder.ui.signal_map import Diagram, BLUE, MINT
        from speaking_recorder.core.routes import Output, routes
        root = tk.Tk()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, width=694, height=225)
        canvas.pack()
        root.update()
        diagram = Diagram(canvas, None, 1)
        jack, fuse = "헤드폰(Realtek(R) Audio)", "Main Left/Right(2- MiniFuse 1 Start)"
        devices = {jack: Output(jack, "Realtek(R) Audio", "이어폰", .3),
                   fuse: Output(fuse, "MiniFuse 1 Start", "라인 출력", default=True),
                   "HDMI": Output("HDMI", "LG ULTRAGEAR", "모니터")}

        def draw(local, chrome):
            state = {"Chrome": [dict(Output=chrome, Peak=.3, Muted=False)]}
            diagram.draw("", local, False, False, False, 0, .3, 0, True, "",
                         None, None, .3 if local == chrome else 0, routes(state, local),
                         devices=devices, default_output=fuse)
            return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]

        def edges(color):
            return [i for i in canvas.find_all() if canvas.type(i) == "line"
                    and canvas.itemcget(i, "fill") == color and canvas.itemcget(i, "arrow") == "last"]

        labels = draw(jack, jack)
        self.assertIn("Realtek(R) Audio", labels)
        self.assertIn("Chrome · 재생 중", labels)
        self.assertIn("이어폰", labels)
        self.assertIn("earphones", diagram.active)
        self.assertEqual(len(edges(MINT)), 2)  # Windows -> device -> earphones
        self.assertEqual(diagram.lanes, [jack, fuse])  # and where every other app goes
        self.assertIn("기본 출력 · 대기", labels)

        labels = draw(fuse, "HDMI")  # Chrome on another device: through Windows to that lane
        self.assertEqual(diagram.lanes, [fuse, "HDMI"])
        self.assertIn("second", diagram.active)
        self.assertIn("LG ULTRAGEAR", labels)
        self.assertIn("모니터", labels)
        self.assertNotIn("steps", diagram.nodes)
        self.assertEqual(len(edges(BLUE)), 2)  # Chrome -> Windows -> LG
        self.assertIn("기본 출력 · 대기", labels)  # MiniFuse: my voice's and the default

    def test_device_dialog_applies_live_and_cancel_restores(self):
        import tkinter as tk
        from speaking_recorder.ui.console import Console

        root = tk.Tk()  # shown: a Tk Scale runs its command only while it is mapped
        self.addCleanup(root.destroy)
        row = SimpleNamespace(name="Main Left/Right(2- MiniFuse 1 Start)", percent=26,
                              muted=False, apply=Mock())
        desk = SimpleNamespace(host=None, app=Mock(), root=root)
        Console.device_dialog(desk, row)
        dialog = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        widgets = dialog.winfo_children()
        scale = next(w for w in widgets if isinstance(w, tk.Scale))
        mute = next(w for w in widgets if isinstance(w, tk.Checkbutton))
        root.update()
        row.apply.assert_not_called()  # opening changes nothing
        scale.set(60)
        root.update()
        row.apply.assert_called_with(60, False)  # while dragging, no 적용 button
        mute.invoke()
        row.apply.assert_called_with(60, True)
        texts = {w.cget("text"): w for w in widgets if isinstance(w, tk.Button)}
        self.assertNotIn("적용", texts)
        texts["취소"].invoke()
        row.apply.assert_called_with(26, False)  # back to what it was
        self.assertFalse(dialog.winfo_exists())

    def test_device_changes_only_on_apply_and_detached_device_is_rejected(self):
        from unittest.mock import patch
        from speaking_recorder.endpoints import Endpoint

        row = Endpoint("USB", False, None, 21)
        with patch("speaking_recorder.endpoints.call") as call:
            row.apply(43, True)
            self.assertEqual([args.args[1] for args in call.call_args_list], [7, 14])
            self.assertAlmostEqual(call.call_args_list[0].args[2].value, 0.43)
            row.apply(21, False)  # dragged back before the next sample: still sent
            self.assertEqual([args.args[1] for args in call.call_args_list], [7, 14, 7, 14])
            row.volume = None
            with self.assertRaises(OSError):
                row.apply(80, False)
            self.assertEqual(call.call_count, 4)

    def test_default_endpoint_uses_policy_config_for_console_and_multimedia(self):
        from unittest.mock import patch
        from speaking_recorder import endpoints

        with patch.object(endpoints.ole, "CoCreateInstance", return_value=0) as create, \
                patch.object(endpoints, "call") as call, patch.object(endpoints, "release"):
            endpoints.set_default("{0.0.0.00000000}.{abc}")
        clsid, iid = create.call_args.args[0], create.call_args.args[3]
        self.assertEqual(bytes(clsid), bytes(endpoints.guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")))
        self.assertEqual(bytes(iid), bytes(endpoints.guid("F8679F50-850A-41CF-9C72-430F290290C8")))
        self.assertEqual([(a.args[1], a.args[2].value, a.args[3].value) for a in call.call_args_list],
                         [(13, "{0.0.0.00000000}.{abc}", 0), (13, "{0.0.0.00000000}.{abc}", 1)])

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
