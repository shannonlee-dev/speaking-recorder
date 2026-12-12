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

    def test_send_target_is_about_minus_20_dbfs(self):
        from speaking_recorder.booster import SEND_TARGET, send_target
        self.assertEqual(SEND_TARGET, -20)
        self.assertEqual(send_target(None), ("최종 입력 목표 약 -20 dBFS", ""))
        self.assertEqual(send_target(-100), ("최종 입력 목표 약 -20 dBFS", ""))  # silence: no verdict
        self.assertEqual(send_target(-30), ("최종 입력 목표 약 -20 dBFS · 작음", "low"))
        self.assertEqual(send_target(-26), ("최종 입력 목표 약 -20 dBFS · 적당", "ok"))
        self.assertEqual(send_target(-20), ("최종 입력 목표 약 -20 dBFS · 적당", "ok"))
        self.assertEqual(send_target(-14), ("최종 입력 목표 약 -20 dBFS · 적당", "ok"))
        self.assertEqual(send_target(-10), ("최종 입력 목표 약 -20 dBFS · 큼", "high"))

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
        plain = ("Chrome", "Windows", device)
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
        # Mic off and nothing playing: the earphones picked for my voice, waiting.
        self.assertEqual(map_output({}, jack, [usb, jack], usb, False), jack)
        # Mic off but Chrome playing on the Windows default: show that live path.
        on_default = {"Chrome": [dict(Output=usb, Muted=False, Peak=.2)]}
        self.assertEqual(map_output(on_default, jack, [usb, jack], usb, False), usb)
        self.assertEqual(map_output({}, "CABLE Input", [usb, jack], usb, False), usb)
        self.assertEqual(map_output({}, usb, ["CABLE Input"], "CABLE Input", False), "")

    def test_titles_and_listeners_come_from_windows_properties(self):
        from types import SimpleNamespace as Row

        from speaking_recorder.core.routes import device_title, outputs

        def row(name, description, hardware, form, container="", capture=False, **kw):
            return Row(name=name, description=description, hardware=hardware, form=form,
                       container=container, capture=capture, level=kw.get("level", 0.0),
                       muted=kw.get("muted", False), default=kw.get("default", False))

        rows = [row("헤드폰(JBL Tour Pro 3)", "헤드폰", "JBL Tour Pro 3", 3, "c377"),
                row("Main Left/Right(2- MiniFuse 1 Start)", "Main Left/Right", "2- MiniFuse 1 Start", 2, "9e60"),
                row("LG ULTRAGEAR(NVIDIA High Definition Audio)", "LG ULTRAGEAR",
                    "NVIDIA High Definition Audio", 9),
                row("Realtek Digital Output(Realtek(R) Audio)", "Realtek Digital Output", "Realtek(R) Audio", 8),
                row("스피커(Realtek(R) Audio)", "스피커", "Realtek(R) Audio", 1),
                row("CABLE Input(VB-Audio Virtual Cable)", "CABLE Input", "VB-Audio Virtual Cable", 1),
                row("Mic(JBL Tour Pro 3)", "머리에 거는 수화기", "JBL Tour Pro 3", 5, "c377", True)]
        found = {o.title: o.listener for o in outputs(rows).values()}
        self.assertEqual(found, {"JBL Tour Pro 3": "이어폰", "MiniFuse 1 Start": "라인 출력",
                                 "LG ULTRAGEAR": "모니터", "Realtek Digital Output": "디지털",
                                 "Realtek(R) Audio": "스피커"})  # no CABLE, no mic
        self.assertEqual(device_title(rows[-1]), "JBL Tour Pro 3")
        self.assertEqual(device_title(Row(name="Speakers")), "Speakers")  # nothing known

    def test_mic_finds_its_own_output_by_container(self):
        from types import SimpleNamespace as Row

        from speaking_recorder.core.routes import Output, companion
        devices = {n: Output(n, n, "", container=c) for n, c in
                   (("JBL", "C377C227-0000"), ("Fuse", "9e608cc4-0000"), ("Digital", ""))}
        self.assertEqual(companion(Row(container="c377c227-0000"), devices), "JBL")
        self.assertEqual(companion(Row(container="9e608cc4-0000"), devices), "Fuse")
        self.assertEqual(companion(Row(container="00000000-0000-0000-ffff-ffffffffffff"), devices), "")
        self.assertEqual(companion(None, devices), "")

    def test_second_lane_shows_whatever_else_makes_sound(self):
        from speaking_recorder.core.routes import Output, second_lane
        fuse, jbl, lg, cable = "MiniFuse", "JBL", "LG", "CABLE Input"

        def devices(sounding=(), default=jbl):
            return {n: Output(n, n, "", .2 if n in sounding else 0, default=n == default)
                    for n in (fuse, jbl, lg)}

        self.assertEqual(second_lane(fuse, (), devices(), jbl), jbl)  # the Windows default
        self.assertEqual(second_lane(fuse, (), devices((lg,)), jbl), lg)  # sounding beats silent
        self.assertEqual(second_lane(fuse, (), devices((lg, jbl)), jbl), jbl)  # default first
        self.assertEqual(second_lane(fuse, (lg,), devices((jbl,)), jbl), lg)  # live Chrome first
        self.assertEqual(second_lane(jbl, (), devices(), jbl), "")  # one device for both
        self.assertEqual(second_lane(jbl, (), devices(), jbl, fuse), fuse)  # the mic's device
        self.assertEqual(second_lane(fuse, (), {}, cable), "")
        self.assertEqual(second_lane("", (), {}, ""), "")


class LiveRouteTests(unittest.TestCase):
    def test_open_outputs_are_never_replaced_with_a_default(self):
        from speaking_recorder.core.routes import live_routes

        live = live_routes(("USB", "CABLE Input"), True, "USB", {"JBL"}, False)
        self.assertFalse(live.local or live.voice or live.chrome or live.preview)
        live = live_routes(("USB", "CABLE Input"), True, "JBL", {"JBL"}, True)
        self.assertFalse(live.local)
        self.assertTrue(live.voice and live.chrome)
        self.assertEqual(live.preview, "JBL")
        self.assertEqual(live_routes(("USB",), False, "", {"USB"}, False).local, "USB")

    def test_stale_windows_sessions_do_not_revive_detached_devices(self):
        from speaking_recorder.core.routes import second_lane

        state = {"Chrome": [dict(Output="Removed", Muted=False, Peak=.2)],
                 "Apps": [dict(Key="chrome", IsBoosting=True)]}
        current = routes(state, "USB", available={"USB"})
        self.assertFalse(current.playback or current.booster or current.peak)
        self.assertEqual(second_lane("USB", ("Removed",), {}), "")


if __name__ == "__main__":
    unittest.main()
