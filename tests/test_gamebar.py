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
