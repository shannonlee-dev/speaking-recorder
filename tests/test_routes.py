import unittest

from speaking_recorder.core.routes import routes


class RouteTests(unittest.TestCase):
    def test_send_level_distinguishes_missing_silence_and_mix(self):
        from speaking_recorder.booster import send_level
        self.assertEqual(send_level(None, True, False), ("CABLE Output", "측정 대기"))
        self.assertEqual(send_level(-100, True, False), ("CABLE Output", "무음"))
        self.assertEqual(send_level(-32, True, False), ("목소리", "-32.0 dBFS"))
        self.assertEqual(send_level(-21, True, False), ("목소리", "-21.0 dBFS"))
        self.assertEqual(send_level(-10, True, True), ("목소리 + Chrome", "-10.0 dBFS"))
        self.assertEqual(send_level(-21, False, True), ("Chrome", "-21.0 dBFS"))

    def test_chrome_playback_exists_without_sharing_and_receivers_are_real(self):
        state = {"Chrome": [{"Output": "MiniFuse", "Peak": .42, "Muted": False}],
                 "Receivers": ["Discord", "Speaking_Recorder", "AudioTower", "GameBar"]}
        view = routes(state, "MiniFuse")
        self.assertTrue(view.local)
        self.assertEqual(view.peak, .42)
        self.assertEqual(view.receivers, ("Discord", "GameBar"))

    def test_other_device_and_silent_session(self):
        view = routes({"Chrome": [{"Output": "JBL", "Peak": .14, "Muted": False}],
                       "Receivers": []}, "MiniFuse")
        self.assertFalse(view.local)
        self.assertEqual(view.other, ("JBL",))
        self.assertEqual(view.receivers, ())
        self.assertIsNone(routes({}, "MiniFuse").receivers)

    def test_booster_output_and_muted_session(self):
        state = {"Apps": [{"Key": "chrome", "IsBoosting": True}], "Output": {"Name": "JBL"},
                 "Chrome": [{"Output": "Digital", "Peak": .42, "Muted": False}]}
        self.assertTrue(routes(state, "JBL").local)
        state["Chrome"][0]["Muted"] = True
        self.assertFalse(routes(state, "JBL").local)

    def test_direct_cable_is_not_local_playback(self):
        state = {"Chrome": [{"Output": "CABLE Input (VB-Audio)", "Peak": .12, "Muted": False}]}
        self.assertTrue(routes(state, "JBL").direct)

    def test_interface_and_boost_follow_actual_route(self):
        device = "Main Left/Right(2- MiniFuse 1 Start)"
        app = {"Key": "chrome", "IsBoosting": False, "EffectivePercent": 160}
        state = {"Chrome": [{"Output": device, "Muted": False, "Peak": .1}],
                 "Apps": [app], "Output": {"Name": device}}
        plain = ("Chrome", "Windows", "MiniFuse 1", "이어폰")
        self.assertEqual(routes(state, device).playback, (plain,))
        app["IsBoosting"] = True
        state["Chrome"][0]["Output"] = "HDMI"
        self.assertEqual(routes(state, device).playback,
                         (("Chrome", "Volume Booster 160%", *plain[1:]),))
        state["Output"]["Name"] = "헤드폰(JBL Tour Pro 3)"
        self.assertEqual(routes(state, device).playback,
                         (("Chrome", "Volume Booster 160%", "Windows", "헤드폰(JBL Tour Pro 3)"),))
        state["Chrome"].clear()
        self.assertEqual(routes(state, device).playback, ())

    def test_parallel_outputs_keep_distinct_paths(self):
        state = {"Chrome": [dict(Output=n, Muted=False, Peak=.2)
                            for n in ("이어폰", "이어폰", "CABLE Input", "스피커")]}
        self.assertCountEqual(routes(state, "이어폰").playback, [
            ("Chrome", "Windows", "이어폰"), ("Chrome", "Windows", "스피커"),
            ("Chrome", "Windows", "CABLE Input", "가상 마이크")])

    def test_map_uses_live_playback_or_windows_default_after_unplug(self):
        from speaking_recorder.core.routes import map_output
        usb = "Main Left/Right(2- MiniFuse 1 Start)"
        jack = "헤드폰(Realtek(R) Audio)"
        state = {"Chrome": [dict(Output=jack, Muted=False, Peak=.2)]}
        self.assertEqual(map_output(state, usb, [usb, jack], usb, False), jack)
        self.assertEqual(map_output(state, usb, [usb, jack], usb, True), usb)
        self.assertEqual(map_output({}, usb, [jack], jack, True), jack)
        self.assertEqual(map_output({}, usb, [], "", False), "")
        self.assertEqual(map_output({}, jack, [usb, jack], usb, False), usb)
        self.assertEqual(map_output({}, usb, ["CABLE Input"], "CABLE Input", False), "")
