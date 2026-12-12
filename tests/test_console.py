import struct
import sys
import unittest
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


@unittest.skipUnless(sys.platform == "win32", "Windows audio APIs")
class ConsoleTests(unittest.TestCase):
    def test_missing_playback_endpoint_stops_preview_and_share(self):
        from types import SimpleNamespace

        from speaking_recorder.qtui.console import Console

        desk = Mock(closed=False, refresh_at=float("inf"), cable=1)
        desk.preview.active = desk.preview.stream.active = True
        desk.preview.target = "Phones"
        desk.stereo.active = True
        desk.stereo.healthy.return_value = True
        desk.app.dual = False
        desk.endpoints.items = {
            "source": SimpleNamespace(name="CABLE Output", capture=True),
            "phones": SimpleNamespace(name="Phones", capture=False),
        }
        Console.tick(desk)
        desk.stop_preview.assert_called_once_with(restore=False)
        desk.stereo.stop.assert_called_once()
        desk.render.assert_called_once()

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


class HostPollingTests(unittest.TestCase):
    def test_idle_scan_wait_is_interruptible_by_audio_controls_and_close(self):
        from unittest.mock import patch

        from speaking_recorder.booster import AudioHost

        with patch("speaking_recorder.booster.threading.Thread"):
            host = AudioHost()
        host.set_active(False)
        self.assertGreater(host.interval, 1)
        for change in (lambda: host.controls.configure("output"),
                       lambda: host.controls.boost("app", 120),
                       lambda: host.controls.session("app", 55),
                       lambda: host.set_active(True), host.close):
            host.wake.clear()
            change()
            self.assertTrue(host.wake.is_set())
        self.assertLess(host.interval, .3)
