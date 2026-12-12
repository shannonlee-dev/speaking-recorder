import unittest

from speaking_recorder.core.gamebar import preview


class GameBarTests(unittest.TestCase):
    def test_game_does_not_import_live_voice_without_game_bar_mic(self):
        rows = preview(False, "off", True, True, "unknown")
        self.assertEqual([s for s, _ in rows], ["포함", "확인 필요", "제외", "제외", "제외"])

    def test_virtual_mic_takes_both_signals_and_not_separate_chat(self):
        rows = preview(False, "cable", True, True, "separate")
        self.assertEqual([s for s, _ in rows], ["포함", "제외", "포함", "포함", "제외"])

    def test_embedded_chat_cannot_be_removed_and_missing_voice_is_clear(self):
        rows = preview(False, "cable", False, True, "same")
        self.assertEqual(rows[1][0], "포함")
        self.assertEqual(rows[2][0], "제외")

    def test_all_can_duplicate_browser_and_record_other_apps(self):
        rows = preview(True, "cable", True, True, "separate")
        self.assertEqual(rows[3][0], "중복 주의")
        self.assertEqual(rows[4][0], "포함 가능")

    def test_raw_mic_and_local_monitor_are_independent(self):
        rows = preview(False, "raw", False, True, "unknown")
        self.assertIn("원본", rows[2][1])
        self.assertEqual(rows[3][0], "제외")
        self.assertEqual(preview(True, "raw", False, False, "unknown", True)[2][0], "중복 주의")

    def test_browser_call_is_included_when_sharing_chrome(self):
        rows = preview(False, "cable", False, True, "browser")
        self.assertEqual(rows[1][0], "포함")

    def test_silent_video_excludes_every_source(self):
        rows = preview(False, "off", True, True, "same", silent=True)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(state == "제외" for state, _ in rows))


try:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - the Windows venv has PySide6
    QApplication = None


class QtPage(unittest.TestCase):
    """Builds pages in a QApplication of its own and shuts it down afterwards: a live
    QApplication sends ui.dialogs to Qt, which the Tk tests that run later must not see."""

    @classmethod
    def setUpClass(cls):
        cls.owned = QApplication.instance() is None
        cls.qt = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        if cls.owned:
            cls.qt.processEvents()
            cls.qt.shutdown()


def _desk(calls, live=True):
    from types import SimpleNamespace

    class Level:
        def get(self):
            return 80

    view = SimpleNamespace(monitor_output=SimpleNamespace(current=lambda: 1), cable_index=1,
                           monitor_volume=Level(),
                           cable_button=SimpleNamespace(invoke=lambda: calls.append("cable")))
    app = SimpleNamespace(monitor_on=live, dual=False, state="idle", native_audio=True,
                          monitor=SimpleNamespace(using_native=False, open_outputs=("CABLE Input",)),
                          toggle_destination=lambda _: calls.append("dest"),
                          show_warning=lambda *a: calls.append("warn"))
    cable = SimpleNamespace(capture=True, name="CABLE Output", muted=False, percent=80)
    return SimpleNamespace(app=app, view=view, root=None, cable=object(),
                           preview=SimpleNamespace(active=False),
                           stereo=SimpleNamespace(active=False, gain=1.0),
                           endpoints=SimpleNamespace(items={"c": cable, "out": SimpleNamespace(
                               capture=False, name="CABLE Input", muted=False, percent=100)}),
                           toggle_share=lambda: calls.append("share"),
                           show_map=lambda: calls.append("map"),
                           stop_voice=lambda: calls.append("stop"),
                           toggle_voice=lambda: calls.append("voice"))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class QtGameBarPage(QtPage):
    def test_selected_virtual_output_is_not_a_live_send(self):
        from speaking_recorder.qtui.gamebar import GameBar

        desk = _desk([])
        desk.app.monitor.open_outputs = ()
        bar = GameBar(desk)
        self.addCleanup(bar.frame.deleteLater)
        bar.mic.current(1)
        bar.update()
        self.assertEqual(bar.voice.property("on"), "false")
        self.assertEqual(bar.rows[2][0].text(), "제외")
        desk.app.monitor.open_outputs = ("CABLE Input",)
        bar.update()
        self.assertEqual(bar.rows[2][0].text(), "포함")
        desk.endpoints.items["c"].muted = True
        bar.update()
        self.assertEqual(bar.rows[2][0].text(), "제외")
        desk.endpoints.items.clear()
        bar.update()
        self.assertEqual(bar.voice.property("on"), "false")

    def test_page_predicts_and_switches_the_voice(self):
        from speaking_recorder.qtui.gamebar import GameBar, saved_settings

        calls = []
        bar = GameBar(_desk(calls))
        bar.mic.current(1)
        bar.update()
        self.assertEqual(bar.voice.text(), "내 목소리 보내기 중지")
        self.assertEqual(bar.voice.property("on"), "true")
        self.assertEqual([s.text() for s, _ in bar.rows], ["포함", "확인 필요", "포함", "제외", "제외"])
        bar.saved.configure(text="Windows 저장값")
        self.assertEqual(bar.saved.text(), "Windows 저장값")
        bar.voice.click()
        bar.chrome.click()
        self.assertEqual(calls, ["stop", "share"])
        bar.mode.current(2)
        bar.update()
        self.assertFalse(bar.mic.isEnabled())
        self.assertEqual(len(saved_settings()), 2)
        bar.frame.deleteLater()


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class QtAppMixerPage(QtPage):
    def test_rows_follow_host_state_and_send_changes(self):
        from types import SimpleNamespace

        from speaking_recorder.booster import Controls
        from speaking_recorder.qtui.app_mixer import AppMixer

        controls = Controls()
        controls.boost("chrome", 150)
        session = {"Key": "chrome", "Name": "Chrome", "Output": "헤드폰", "Percent": 40,
                   "Muted": False, "Playing": True}
        host = SimpleNamespace(controls=controls, mixer=True, state={
            "Output": {"Name": "헤드폰"}, "Sink": {"Name": "스피커"},
            "SinkCandidates": [{"Id": "spk", "Name": "스피커"}],
            "Apps": [{"Key": "chrome", "IsBoosting": True}], "Sessions": [session]})
        mixer = AppMixer(None, host)
        mixer.update()
        row = mixer.rows["chrome"]
        self.assertEqual(row["volume_text"].text(), "40%")
        self.assertEqual(row["boost_text"].text(), "150%")
        self.assertTrue(row["boost"].isEnabled())
        self.assertEqual(mixer.sink["values"], ("자동  ·  디지털 출력만", "스피커"))
        mixer.sink.setCurrentIndex(1)
        mixer.sink.event_generate("<<ComboboxSelected>>")
        self.assertEqual(controls.sink, "spk")
        row["volume"].setValue(55)  # a key or a click on the track
        row["mute"].click()
        self.assertEqual(controls.take()["Changes"],
                         [{"Key": "chrome", "Percent": 55, "Mute": True}])
        mixer.reset()
        self.assertEqual(controls.apps, {})
        self.assertEqual(row["boost_text"].text(), "100%")
        host.state = dict(host.state, Sessions=[], Apps=[])
        mixer.update()
        self.assertNotIn("chrome", mixer.rows)
        self.assertFalse(mixer.empty.isHidden())
        mixer.frame.deleteLater()
