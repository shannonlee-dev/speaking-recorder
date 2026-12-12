"""Windows-only lifecycle tests: the legacy English view on Tk, the studio on Qt.
Microphone input is simulated."""

import gc
import os
import struct
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_recorder import FakeAudio

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # before Qt loads: no windows on screen
try:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel
except ImportError:  # pragma: no cover - the Windows venv has PySide6
    QApplication = None

from speaking_recorder.ui import controller as ui_app  # noqa: E402


class ClippingStatusTests(unittest.TestCase):
    """check_clipping puts back the status that was showing before the warning (no Tk)."""

    class Status:
        def __init__(self, text):
            self.text = text

        def get(self):
            return self.text

        def set(self, text):
            self.text = text

    def app(self, state, status):
        from types import SimpleNamespace

        return SimpleNamespace(state=state, clip_until=0.0, clip_restore="",
                               recorder=SimpleNamespace(take_peak=lambda: 0.0),
                               view=SimpleNamespace(status=self.Status(status)))

    def check(self, app, peak, at):
        with patch.object(ui_app.time, "monotonic", return_value=at):
            ui_app.RecorderApp.check_clipping(app, peak)

    def test_warning_restores_the_status_it_covered(self):
        for state, status in (("tuning", "VER3 적용 중…"), ("idle", "VER3 적용 완료"),
                              ("idle", "저장 완료"), ("idle", "대기")):
            with self.subTest(status=status):
                app = self.app(state, status)
                self.check(app, 0.95, 100.0)
                self.assertEqual(app.view.status.get(), ui_app.CLIP_WARNING)
                self.check(app, 0.95, 101.0)  # still clipping: the hold extends, text kept
                self.check(app, 0.0, 103.5)
                self.assertEqual(app.view.status.get(), ui_app.CLIP_WARNING)
                self.check(app, 0.0, 104.5)
                self.assertEqual(app.view.status.get(), status)

    def test_newer_status_is_left_alone(self):
        app = self.app("tuning", "VER3 적용 중…")
        self.check(app, 0.95, 100.0)
        app.view.status.set("VER3 적용 완료")  # tuning finished while the warning showed
        app.state = "idle"
        self.check(app, 0.0, 104.0)
        self.assertEqual(app.view.status.get(), "VER3 적용 완료")
        self.assertEqual(app.clip_until, 0.0)


@unittest.skipUnless(sys.platform == "win32", "Windows Tk / winsound required")
class GuiTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.destroy)
        self.errors = []
        self.patches = [
            patch.object(ui_app, "microphone_access_issue", return_value=None, create=True),
            patch.object(ui_app, "settings_file", return_value=folder / "settings.json"),
            patch.object(ui_app, "desktop_folder", return_value=folder),
            patch(
                "tkinter.messagebox.showerror", side_effect=lambda *a, **k: self.errors.append(a)
            ),
            patch("tkinter.messagebox.showwarning"),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        from legacy import ENGLISH
        from legacy.english import RecorderView
        self.app = ui_app.RecorderApp(self.root, FakeAudio(), ENGLISH, RecorderView)
        self.wait_for(lambda: self.app.state == "idle")

    def destroy(self):
        if hasattr(self, "app"):
            self.app.recorder.stop()
            if self.app.recorder.thread:
                self.app.recorder.thread.join(4)
        try:
            self.app.shutdown()
        except Exception:
            pass
        # Collect Tk cycles on the owning thread before another worker starts.
        del self.app
        del self.root
        gc.collect()

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.root.update()
            if condition():
                return
            time.sleep(0.01)
        self.fail("GUI did not reach expected state")

    def test_clipping_warning_shows_and_clears(self):
        warning = "입력이 너무 커요 · 오인페 GAIN을 낮춰 주세요"
        self.app.start()
        self.wait_for(lambda: self.app.state == "recording")
        with patch.object(self.app.recorder, "take_peak", return_value=0.5):
            for _ in range(5):
                self.root.update()
                time.sleep(0.06)
        self.assertEqual(self.app.view.status.get(), "녹음 중")
        with patch.object(self.app.recorder, "take_peak", return_value=0.95):
            self.wait_for(lambda: self.app.view.status.get() == warning)
        with patch.object(self.app.recorder, "take_peak", return_value=0.0):
            with patch.object(ui_app.time, "monotonic", return_value=time.monotonic() + 3.5):
                self.wait_for(lambda: self.app.view.status.get() == "녹음 중")
        self.app.stop()
        self.wait_for(lambda: self.app.state == "idle")

    def test_library_refresh_search_select_and_recording_guard(self):
        self.app.start()
        self.wait_for(lambda: self.app.state == "recording")
        self.app.stop()
        self.wait_for(lambda: self.app.state == "idle")
        library = self.app.view.library
        self.wait_for(lambda: len(library.records) == 1)
        path = library.records[0].path
        library.select(path)
        with patch("legacy.library.play_file") as play:
            library.play()
            play.assert_called_once_with(path)
            play.reset_mock()
            self.app.start()
            library.play()
            play.assert_not_called()
        self.app.stop()
        self.wait_for(lambda: self.app.state == "idle")
        library.query.set("no matching recording")
        self.assertEqual(library.filtered(), [])
        library.query.set("")
        self.assertTrue(library.filtered())

    def test_library_cards_leave_player_visible_and_filter_by_date(self):
        from speaking_recorder.core.takes import Recording

        library = self.app.view.library
        library.records = [Recording(Path(f'track-{i}.wav'), f'2026-11-{16-i:02}', 60, 1024)
                           for i in range(7)]
        library.render()
        self.root.deiconify()
        self.root.update()
        button_bottom = library.play_button.winfo_rooty() + library.play_button.winfo_height()
        self.assertLessEqual(button_bottom, self.root.winfo_rooty() + self.root.winfo_height())
        library.turn(1)
        self.assertEqual(library.page, 1)
        library.date.set('2026-11-16')
        self.assertEqual(len(library.filtered()), 1)
        self.assertEqual(library.page, 0)
        self.root.update()
        card = library.cards.winfo_children()[0]
        with patch('legacy.library.play_file') as play:
            with patch.object(Path, 'is_file', return_value=True):
                card.event_generate('<Button-1>')
                card.event_generate('<ButtonRelease-1>')
                card.event_generate('<Button-1>')
                self.root.update()
            play.assert_called_once_with(Path('track-0.wav'))

    def test_volume_slider_sets_live_playback_volume(self):
        from speaking_recorder.windows import set_playback_volume

        library = self.app.view.library
        self.root.deiconify()
        self.root.update()
        with patch("legacy.library.set_playback_volume") as volume:
            library.volume_scale.set(35)
            self.root.update()
            volume.assert_called_with(0.35)
        self.assertEqual(library.volume_text.cget("text"), "35%")
        set_playback_volume(0.35)  # The real Windows call must succeed.
        set_playback_volume(1.0)

    def test_delete_confirmation_cancel_success_and_failure(self):
        self.app.start()
        self.wait_for(lambda: self.app.state == 'recording')
        self.app.stop()
        self.wait_for(lambda: self.app.state == 'idle')
        library = self.app.view.library
        self.wait_for(lambda: len(library.records) == 1)
        path = library.records[0].path
        library.select(path)
        with patch('tkinter.messagebox.askyesno', return_value=False) as confirm:
            with patch('legacy.library.recycle_file') as recycle:
                library.delete_buttons[0].invoke()
                confirm.assert_called_once()
                recycle.assert_not_called()
                self.assertTrue(path.exists())
        with patch('tkinter.messagebox.askyesno', return_value=True):
            with patch('legacy.library.recycle_file', side_effect=OSError('locked')):
                library.delete(path)
                self.assertEqual(library.selected, path)
                self.assertTrue(path.exists())
                self.assertTrue(self.errors)
            with patch('legacy.library.recycle_file', side_effect=lambda p: p.unlink()):
                library.delete(path)
        self.assertIsNone(library.selected)
        self.assertIsNone(self.app.last_file)
        self.assertFalse(library.records)
        self.assertTrue(self.app.view.play_button.instate(['disabled']))
        with patch('tkinter.messagebox.askyesno') as confirm:
            library.set_idle(False)
            library.delete(path)
            confirm.assert_not_called()

    def test_blocked_desktop_permission_prevents_recording_and_explains_setting(self):
        with patch.object(
            ui_app, "microphone_access_issue", return_value="데스크톱 앱 마이크 접근 차단"
        ):
            self.app.start()
        self.assertEqual(self.app.state, "idle")
        self.assertIsNone(self.app.recorder.thread)
        self.assertTrue(self.errors)
        self.assertIn("데스크톱", self.errors[0][1])

    def test_resizing_window_expands_controls_in_both_directions(self):
        self.root.deiconify()
        self.root.update()
        before = (
            self.app.view.start_button.winfo_width(),
            self.app.view.start_button.winfo_height(),
        )
        self.root.geometry(f"{self.root.winfo_width() + 240}x{self.root.winfo_height() + 180}")
        self.root.update()
        self.assertGreater(self.app.view.start_button.winfo_width(), before[0])
        self.assertEqual(self.app.view.start_button.winfo_height(), before[1])
        self.assertTrue(all(self.root.resizable()))

    def test_start_stop_buttons_and_playback_enable_after_save(self):
        self.assertTrue(self.app.view.stop_button.instate(["disabled"]))
        self.app.view.start_button.invoke()
        self.assertTrue(self.app.view.start_button.instate(["disabled"]))
        self.wait_for(lambda: self.app.state == "recording")
        self.assertEqual(self.app.view.rec_text.get(), "● REC")
        self.app.view.stop_button.invoke()
        self.wait_for(lambda: self.app.state == "idle")
        self.assertEqual(self.app.view.status.get(), "저장 완료")
        self.assertTrue(self.app.last_file.exists())
        self.assertTrue(self.app.view.play_button.instate(["!disabled"]))
        self.assertFalse(self.errors)

    def test_keyboard_record_save_and_repeated_start(self):
        self.root.deiconify()
        self.root.update()
        self.root.focus_force()
        self.root.event_generate("<Control-KeyPress-r>")
        self.wait_for(lambda: self.app.state == "recording")
        worker = self.app.recorder.thread
        self.root.event_generate("<Control-KeyPress-r>")
        self.root.update()
        self.assertIs(self.app.recorder.thread, worker)
        self.root.event_generate("<Control-KeyPress-s>")
        self.wait_for(lambda: self.app.state == "idle")
        self.assertTrue(self.app.last_file.exists())
        self.assertFalse(self.errors)

    def test_keyboard_record_save_with_numlock(self):
        self.root.deiconify()
        self.root.update()
        self.root.focus_force()
        # Windows Tk reports NumLock as Mod1 (0x8), not Alt.
        self.root.event_generate("<Control-KeyPress-r>", state=0xC)
        self.wait_for(lambda: self.app.state == "recording")
        self.root.event_generate("<Control-KeyPress-s>", state=0xC)
        self.wait_for(lambda: self.app.state == "idle")
        self.assertTrue(self.app.last_file.exists())
        self.assertFalse(self.errors)

    def test_shortcuts_respect_disabled_controls_and_modal_dialogs(self):
        import tkinter as tk

        self.root.deiconify()
        self.root.update()
        self.root.focus_force()
        with patch("winsound.PlaySound") as playback:
            self.root.event_generate("<Control-KeyPress-p>")
            self.root.update()
            playback.assert_not_called()
        self.app.start()
        self.wait_for(lambda: self.app.state == "recording")
        with patch.object(self.app, "refresh_devices") as refresh:
            self.app.view.refresh_button.configure(command=refresh)
            self.root.event_generate("<F5>")
            self.root.update()
            refresh.assert_not_called()
        dialog = tk.Toplevel(self.root)
        dialog.grab_set()
        try:
            self.root.event_generate("<Control-KeyPress-s>")
            self.root.update()
            self.assertEqual(self.app.state, "recording")
        finally:
            dialog.grab_release()
            dialog.destroy()
        self.app.stop()
        self.wait_for(lambda: self.app.state == "idle")

    def test_keyboard_help_and_playback_stop(self):
        self.root.deiconify()
        self.root.update()
        self.root.focus_force()
        with patch("tkinter.messagebox.showinfo") as help_dialog:
            self.root.event_generate("<F1>")
            self.root.update()
            help_dialog.assert_called_once()
            self.assertIn("Ctrl+R", help_dialog.call_args.args[1])
        with patch("winsound.PlaySound") as playback:
            self.root.event_generate("<Escape>")
            self.root.update()
            playback.assert_called_once_with(None, 0)

    def test_folder_refresh_playback_and_text_entry_keys(self):
        import tkinter as tk

        self.root.deiconify()
        self.root.update()
        self.root.focus_force()
        for key, button in (
            ("<Control-KeyPress-o>", self.app.view.open_folder_button),
            ("<F5>", self.app.view.refresh_button),
            ("<Control-KeyPress-p>", self.app.view.play_button),
        ):
            with patch.object(self.app, "open_folder") as action:
                button.configure(command=action, state="normal")
                self.root.event_generate(key)
                self.root.update()
                action.assert_called_once_with()
        entry = tk.Entry(self.root)
        entry.pack()
        # The app fixes its initial geometry; make room for this extra test input.
        self.root.geometry(
            f"{self.root.winfo_width()}x{self.root.winfo_height() + entry.winfo_reqheight()}"
        )
        self.root.update()
        entry.focus_force()
        self.root.update()
        self.assertTrue(entry.winfo_ismapped())
        self.assertIs(self.root.focus_get(), entry)
        for key in ("r", "space", "s"):
            entry.event_generate(f"<KeyPress-{key}>", state=0)
        self.root.update()
        self.assertEqual(entry.get(), "r s")
        self.assertEqual(self.app.state, "idle")
        self.assertIsNone(self.app.recorder.thread)

    def test_korean_ime_virtual_key_and_altgr_guard(self):
        from types import SimpleNamespace

        with patch.object(self.app, "start") as start:
            self.app.view.start_button.configure(command=start)
            self.app.on_control_shortcut(SimpleNamespace(keycode=82, keysym="Hangul", state=4))
            start.assert_called_once_with()
            self.app.on_control_shortcut(SimpleNamespace(keycode=82, keysym="r", state=0x20004))
            start.assert_called_once_with()

    def test_cancel_close_keeps_recording_and_save_close_preserves_file(self):
        self.app.start()
        self.wait_for(lambda: self.app.state == "recording")
        with patch("tkinter.messagebox.askyesnocancel", return_value=None):
            self.app.on_close()
        self.assertEqual(self.app.state, "recording")
        with patch("tkinter.messagebox.askyesnocancel", return_value=True):
            self.app.on_close()
        self.wait_for(lambda: self.app.state == "idle")
        self.assertTrue(self.app.last_file.exists())

    def test_discard_close_removes_only_current_recording(self):
        self.app.start()
        self.wait_for(lambda: self.app.state == "recording")
        self.app.stop()
        self.wait_for(lambda: self.app.state == "idle")
        previous = self.app.last_file
        self.app.start()
        self.wait_for(lambda: self.app.state == "recording")
        with patch("tkinter.messagebox.askyesnocancel", return_value=False):
            self.app.on_close()
        self.wait_for(lambda: self.app.state == "idle")
        self.assertEqual(list(Path(self.temp.name).rglob("*.wav")), [previous])



@unittest.skipUnless(sys.platform == "win32", "Windows Tk required")
class LegacyModeTests(unittest.TestCase):
    """English mode exercises the controller on Tk (tests/legacy). Runs before ModeTests, whose
    QApplication would send ui.dialogs to Qt."""

    def setUp(self):
        import tkinter as tk

        self.addCleanup(self.collect)  # registered first, so it runs last
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.close, self.root)
        self.errors = []
        for item in (
            patch.object(ui_app, "microphone_access_issue", return_value=None, create=True),
            patch.object(ui_app, "settings_file", side_effect=lambda name: self.folder / name),
            patch.object(ui_app, "desktop_folder", return_value=self.folder),
            patch("tkinter.messagebox.showerror",
                  side_effect=lambda *a, **k: self.errors.append(a)),
            patch("tkinter.messagebox.showwarning"),
        ):
            item.start()
            self.addCleanup(item.stop)

    @staticmethod
    def close(root):
        try:
            root.destroy()
        except Exception:
            pass

    def collect(self):
        # Collect Tk cycles on the owning thread; a worker thread's GC would crash Tcl.
        self.__dict__.pop("root", None)
        gc.collect()

    def test_english_mode_records_into_its_own_folder(self):
        from legacy import ENGLISH
        from legacy.english import RecorderView

        english = ui_app.RecorderApp(self.root, FakeAudio(), ENGLISH, RecorderView)
        self.assertEqual(english.folder, self.folder / "Speaking_Recordings")
        self.assertEqual(english.config, self.folder / "settings.json")
        english.shutdown()

    def test_english_mode_has_no_monitoring(self):
        from legacy import ENGLISH
        from legacy.english import RecorderView

        english = ui_app.RecorderApp(self.root, MonitorAudio(), ENGLISH, RecorderView)
        self.assertFalse(hasattr(english.view, "monitor_button"))
        english.shutdown()


class MonitorAudio(FakeAudio):
    """A sound card with an output and a duplex stream for the monitor."""

    def query_devices(self, device=None, kind=None):
        info = dict(super().query_devices(0), max_output_channels=2)
        return [info] if device is None else info

    def RawStream(self, **kwargs):
        class Stream:
            active = False

            def start(self):
                self.active = True

            def stop(self):
                self.active = False

            def close(self):
                pass

        self.duplex = Stream()
        return self.duplex



@unittest.skipUnless(sys.platform == "win32", "Windows Qt studio")
@unittest.skipIf(QApplication is None, "PySide6 not installed")
class ModeTests(unittest.TestCase):
    """The studio (녹음실) on Qt: RecorderApp drives qtui.song.SongView in a kit.Root."""

    @classmethod
    def setUpClass(cls):
        from speaking_recorder.qtui import theme

        cls.owned = QApplication.instance() is None
        cls.qt = QApplication.instance() or QApplication([])
        theme.apply(cls.qt)

    @classmethod
    def tearDownClass(cls):
        # A live QApplication sends ui.dialogs to Qt; Tk tests that run later must not see it.
        if cls.owned:
            cls.qt.processEvents()
            cls.qt.shutdown()

    def setUp(self):
        from speaking_recorder.qtui import kit

        self.addCleanup(self.collect)  # registered first, so it runs last
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.root = kit.Root()
        self.addCleanup(self.close, self.root)
        self.errors = []

        def notice(parent, title, message, kind="info"):
            if kind == "error":
                self.errors.append((title, message))
            return "ok"

        for item in (
            patch.object(ui_app, "microphone_access_issue", return_value=None, create=True),
            patch.object(ui_app, "settings_file", side_effect=lambda name: self.folder / name),
            patch.object(ui_app, "desktop_folder", return_value=self.folder),
            patch("speaking_recorder.qtui.dialogs.notice", side_effect=notice),
            patch("speaking_recorder.qtui.dialogs.ask", return_value=False),
        ):
            item.start()
            self.addCleanup(item.stop)

    @staticmethod
    def give_headphones(song, native):
        """Song mode with a stand-in for the native engine and one headphone output."""
        song.monitor.native = native
        song.outputs = [(0, "Headphones")]
        song.view.monitor_output["values"] = ["Headphones"]
        song.view.monitor_output.current(0)
        song.update_buttons()

    def pump(self):
        QApplication.processEvents()

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.pump()
            if condition():
                return
            time.sleep(0.01)
        self.fail("GUI did not reach expected state")

    def show(self):
        self.root.show()
        for _ in range(3):
            self.pump()

    def key(self, letter):
        """Ctrl+letter on the window, the way the Korean-IME-safe shortcut filter sees it."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        QTest.keyClick(self.root, getattr(Qt.Key, f"Key_{letter.upper()}"),
                       Qt.KeyboardModifier.ControlModifier)
        self.pump()

    @staticmethod
    def click(widget, x=None, y=None):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest

        point = QPoint(int(x), int(y)) if x is not None else QPoint()
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        QApplication.processEvents()

    @staticmethod
    def close(root):
        try:
            root.destroy()
        except Exception:
            pass

    def collect(self):
        from PySide6.QtCore import QEvent

        self.__dict__.pop("root", None)
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()

    @staticmethod
    def row_texts(takes):
        return [label.text() for row in takes.row_widgets for label in row.findChildren(QLabel)]

    def test_song_mode_records_into_its_own_folder(self):
        from speaking_recorder.config import SONG

        song = ui_app.RecorderApp(self.root, FakeAudio(), SONG)
        self.assertEqual(song.folder, self.folder / "Song_Recordings")
        self.assertEqual(song.config, self.folder / "song-settings.json")
        self.assertIn("Song", self.root.title())
        deadline = time.monotonic() + 5
        while song.state != "idle" and time.monotonic() < deadline:
            self.pump()
        song.start()
        while song.state != "recording" and time.monotonic() < deadline + 5:
            self.pump()
        song.stop()
        while song.state != "idle" and time.monotonic() < deadline + 10:
            self.pump()
        self.assertEqual(song.last_file.parents[1], self.folder / "Song_Recordings")
        song.shutdown()

    def test_song_mode_monitoring_toggles_alongside_recording(self):
        from speaking_recorder.config import SONG

        audio = MonitorAudio()
        with patch.object(ui_app, "output_choices", return_value=([(0, "Headphones")], 0)):
            song = ui_app.RecorderApp(self.root, audio, SONG)
            deadline = time.monotonic() + 5
            while song.state != "idle" and time.monotonic() < deadline:
                self.pump()
        self.assertEqual(song.view.monitor_output.get(), "Headphones")
        song.toggle_listen()  # the one listen button
        self.assertTrue(song.monitor_on and audio.duplex.active)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "ON")
        song.start()
        while song.state != "recording" and time.monotonic() < deadline + 5:
            self.pump()
        song.stop()
        while song.state != "idle" and time.monotonic() < deadline + 10:
            self.pump()
        self.assertTrue(song.last_file.exists())
        self.assertTrue(song.monitor_on, "recording must not stop monitoring")
        song.set_monitor_volume("40")
        self.assertEqual(song.monitor.gain, 0.4)
        self.assertEqual(song.view.monitor_volume.cget("to"), 200)  # up to 200 %
        song.set_monitor_volume("200")
        self.assertEqual(song.monitor.gain, 2.0)
        song.view.monitor_volume.set(150)  # the slider itself reaches the engine
        self.assertEqual(song.monitor.gain, 1.5)
        self.assertEqual(song.view.monitor_volume_text.cget("text"), "150%")
        audio.duplex.active = False  # device unplugged
        self.pump()
        time.sleep(0.1)
        self.wait_for(lambda: not song.monitor_on)
        self.assertIn("중단", song.view.monitor_status.get())
        self.assertEqual(song.autotune_level, 0)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "OFF")
        song.shutdown()

    def test_song_stage_disc_records_and_takes_play_on_tap(self):
        from speaking_recorder.config import SONG

        song = ui_app.RecorderApp(self.root, FakeAudio(), SONG)
        self.show()
        deadline = time.monotonic() + 5
        while song.state != "idle" and time.monotonic() < deadline:
            self.pump()
        view = song.view
        self.assertIsNone(view.play_button)
        self.assertIsNone(view.folder_button)
        self.assertIs(view.root.centralWidget(), view.body)
        cx, cy, _ = view._geometry()
        self.click(view.canvas, cx, cy)
        while song.state != "recording" and time.monotonic() < deadline + 5:
            self.pump()
        self.assertEqual(song.state, "recording")
        self.key("s")  # shortcut reaches the station's stop
        while song.state != "idle" and time.monotonic() < deadline + 10:
            self.pump()
        takes = view.library
        while not takes.records and time.monotonic() < deadline + 15:
            self.pump()
        self.assertEqual(takes.records[0].path, song.last_file)
        self.assertEqual(takes.records[0].path.parents[1], self.folder / "Song_Recordings")
        with patch("speaking_recorder.qtui.song_takes.play_file") as play:
            self.click(takes.row_widgets[0])
            play.assert_called_once_with(song.last_file)
        self.assertEqual(takes.playing, song.last_file)
        self.assertEqual(takes.row_widgets[0].play.text(), "재생 중")
        with patch("speaking_recorder.qtui.song_takes.stop_playback") as stop:
            takes.row_widgets[0].play.click()  # the row's play pill toggles the same way
            self.pump()
            stop.assert_called_once()
        self.assertIsNone(takes.playing)
        song.shutdown()

    def test_song_autotune_toggle_tunes_the_saved_take(self):
        from speaking_recorder.config import SONG

        song = ui_app.RecorderApp(self.root, FakeAudio(), SONG)
        deadline = time.monotonic() + 5
        while song.state != "idle" and time.monotonic() < deadline:
            self.pump()
        self.assertTrue(song.autotune_ready)
        from test_monitor import FakeNative

        self.give_headphones(song, FakeNative(exclusive=False))
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "OFF")
        self.show()
        self.key("t")
        self.assertEqual(song.autotune_level, 1)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "ON")
        self.assertTrue(song.monitor_on, "ON must start listening")
        self.key("t")
        self.assertEqual(song.autotune_level, 2)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "MAX")
        self.assertEqual(song.monitor.autotune, 2)
        view = song.view
        self.assertEqual(view.key_box.get(), "자동")
        self.assertEqual(str(view.scale_box.cget("state")), "disabled")
        view.key_box.current(10)          # A
        view.key_box.event_generate("<<ComboboxSelected>>")
        self.pump()
        self.assertEqual(song.autotune_key, (9, True))  # A Minor (scale defaults to Minor)
        view.scale_box.current(1)
        view.scale_box.event_generate("<<ComboboxSelected>>")
        self.pump()
        self.assertEqual(song.autotune_key, (9, False))  # A Major
        self.assertEqual(song.monitor.key, (9, False))
        self.pump()
        time.sleep(0.1)
        self.pump()
        self.assertTrue(view.key_hint.get().startswith("A B C# D E F# G#"), repr(view.key_hint.get()))
        song.start()
        while song.state != "recording" and time.monotonic() < deadline + 5:
            self.pump()
        song.stop()
        while song.state != "idle" and time.monotonic() < deadline + 15:
            self.pump()
        take = song.last_file
        self.assertTrue((take.parent / ".raw" / take.name).exists(), "raw original kept")
        self.assertEqual(song.take_key, (9, False))
        self.assertTrue(take.exists())
        # A fresh install has the 믹스 switch on: the take gets VER3's mix after the tune.
        self.assertTrue(song.view.mix.get())
        self.assertTrue(song.view.mix_box.isChecked())
        self.assertEqual(song.view.status.get(), "하드튠 + 믹스 적용 완료")
        song.toggle_listen()
        self.assertEqual(song.autotune_level, 0)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "OFF")
        self.assertTrue(song.monitor_on, "tune OFF bypasses the tuner; the mic keeps going")
        self.assertEqual(song.autotune_version, ui_app.SELF)
        self.assertEqual(song.view.listen_buttons[ui_app.SELF].cget("text"), "ON")
        song.shutdown()

    def test_muting_the_monitor_mid_take_keeps_the_native_capture_alive(self):
        from test_monitor import FakeNative

        from speaking_recorder.config import SONG

        song = ui_app.RecorderApp(self.root, FakeAudio(), SONG)
        deadline = time.monotonic() + 5
        while song.state != "idle" and time.monotonic() < deadline:
            self.pump()
        native = FakeNative()
        native.captured = [struct.pack("<480h", *([1000, -1000] * 240))] * 40
        self.give_headphones(song, native)
        song.toggle_listen()
        self.assertTrue(song.monitor.using_native)
        song.start()
        self.assertTrue(song.recording_via_monitor)
        while song.state != "recording" and time.monotonic() < deadline + 5:
            self.pump()
        song.toggle_monitor()  # stop listening during the take: mute only
        self.assertFalse(song.monitor_on)
        self.assertTrue(native.running)
        self.assertEqual(native.calls[-1], ("gain", 0.0))
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.pump()
        self.assertFalse(song.view.pitch_live, "muted mid-take: no live pitch either")
        starts = sum(1 for call in native.calls if call[0] == "start")
        song.toggle_monitor()  # listen again mid-take: un-mute, never restart
        self.assertTrue(song.monitor_on)
        self.assertTrue(native.running)
        self.assertEqual(sum(1 for call in native.calls if call[0] == "start"), starts)
        self.assertEqual(native.calls[-1][0], "gain")
        self.assertGreater(native.calls[-1][1], 0)
        self.assertEqual(song.tune_take, 1, "the take keeps the level it started with")
        song.toggle_monitor()  # stop again so the engine is released after the take
        song.stop()
        while song.state != "idle" and time.monotonic() < deadline + 10:
            self.pump()
        self.assertFalse(native.running)  # released after the take
        self.assertIs(song.recorder.audio, song.audio)
        self.assertTrue(song.last_file.exists())
        song.shutdown()

    def test_song_pitch_panel_names_the_sung_note(self):
        from test_monitor import FakeNative

        from speaking_recorder.config import SONG

        song = ui_app.RecorderApp(self.root, FakeAudio(), SONG)
        deadline = time.monotonic() + 5
        while song.state != "idle" and time.monotonic() < deadline:
            self.pump()
        self.show()
        view = song.view
        self.assertFalse(view.pitch_live)
        idle_texts = view.pitch_canvas.labels()
        self.assertTrue(any("튠을 켜면" in t for t in idle_texts), idle_texts)
        native = FakeNative()
        native.pitch = lambda: (198.0, 196.0, 0.95)  # G3, 18 cents sharp
        self.give_headphones(song, native)
        song.toggle_listen()
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            self.pump()
        self.assertTrue(view.pitch_live)
        self.assertEqual(view.pitch_now["label"], "1옥타브 솔")
        self.assertEqual(view.pitch_target["label"], "1옥타브 솔")
        texts = view.pitch_canvas.labels()
        self.assertIn("1옥타브 솔", texts)
        self.assertIn("+18센트  ·  조금 높아요", texts)
        self.assertIn("→ 하드튠: 1옥타브 솔", texts)
        self.assertIn("1옥타브 솔#", texts)  # black-key semitones are labelled too
        self.assertIn("1옥타브 라", texts)
        # The graph is its own column between the stage and the takes.
        def left(widget):
            return widget.mapTo(self.root, QPoint(0, 0)).x()

        self.assertLess(left(view.canvas), left(view.pitch_canvas))
        self.assertLess(left(view.pitch_canvas), left(view.library.frame))
        self.assertGreater(len(view.pitch_history), 3)
        song.toggle_monitor()  # stop listening
        self.pump()
        time.sleep(0.1)
        self.pump()
        self.assertFalse(view.pitch_live)
        song.shutdown()

    def song_app(self, mix=False):
        """Song mode; the 믹스 switch (on in a fresh install) off unless a test is about it."""
        from speaking_recorder.config import SONG, save_mix

        save_mix(self.folder / SONG.settings_name, mix)
        song = ui_app.RecorderApp(self.root, FakeAudio(), SONG)
        self.wait_for(lambda: song.state == "idle")
        return song

    def test_song_route_switches_live_and_returns_to_selected_headphones(self):
        from test_monitor import FakeNative

        song = self.song_app()
        native = FakeNative()
        song.monitor.native = native
        outputs = [(0, "Speakers"), (1, "CABLE In 16ch(VB-Audio Virtual Cable)"),
                   (2, "CABLE Input(VB-Audio Virtual Cable)"), (3, "Headphones")]
        devices = [dict(name=name, hostapi=0, max_input_channels=1) for _, name in outputs]
        with patch.object(ui_app, "output_choices", return_value=(outputs, 0)):
            song.refresh_outputs()
        view = song.view
        view.monitor_output.current(3)
        view.monitor_output.event_generate("<<ComboboxSelected>>")
        view.cable_button.invoke()
        self.assertEqual(view.monitor_output.current(), 2)
        self.assertFalse(song.monitor_on)
        self.assertIn("대기", view.route_status.get())
        with patch.object(song.audio, "query_devices", return_value=devices):
            song.toggle_listen(2)
            self.assertIn("송출 중", view.route_status.get())
            self.assertIn("송출 중", view.monitor_status.get())
            view.local_button.invoke()
            self.assertEqual(view.monitor_output.current(), 3)
            self.assertIn(("start", "Speakers", "Headphones"), native.calls)
            self.assertTrue(song.monitor_on)
            self.assertEqual(song.autotune_version, 2)
            song.state = "recording"
            song.update_buttons()
            view.cable_button.invoke()
            self.assertEqual(view.monitor_output.current(), 3)
            song.state = "idle"
            song.toggle_monitor()

    def test_map_toggles_each_output_independently(self):
        from unittest.mock import Mock

        from test_monitor import FakeNative
        song = self.song_app()
        native = FakeNative()
        native.start_dual = Mock(side_effect=lambda *args: setattr(native, "running", True))
        song.monitor.native = native
        outputs = [(0, "Headphones"), (1, "CABLE Input")]
        devices = [dict(name=name, hostapi=0, max_input_channels=1) for _, name in outputs]
        with patch.object(ui_app, "output_choices", return_value=(outputs, 0)):
            song.refresh_outputs()
        with patch.object(song.audio, "query_devices", return_value=devices):
            song.toggle_listen(2)
            song.toggle_destination(True)
            self.assertTrue(song.dual and song.monitor_on)
            native.start_dual.assert_called_once_with("Headphones", "Headphones", "CABLE Input")
            song.toggle_destination(False)
            self.assertFalse(song.dual)
            self.assertTrue(song.monitor_on)
            self.assertEqual(song.view.monitor_output.current(), 1)
            song.toggle_destination(False)
            self.assertTrue(song.dual)
            song.toggle_destination(True)
            self.assertFalse(song.dual)
            self.assertEqual(song.view.monitor_output.current(), 0)
            self.assertTrue(song.monitor_on)
            song.toggle_destination(False)
            self.assertFalse(song.monitor_on)

    def test_choosing_my_earphones_never_touches_the_virtual_mic(self):
        from unittest.mock import Mock

        from test_monitor import FakeNative
        song = self.song_app()
        native = FakeNative()
        native.start_dual = Mock(side_effect=lambda *args: setattr(native, "running", True))
        song.monitor.native = native
        outputs = [(0, "Headphones"), (1, "CABLE Input"), (2, "Speakers")]
        devices = [dict(name=name, hostapi=0, max_input_channels=1) for _, name in outputs]
        with patch.object(ui_app, "output_choices", return_value=(outputs, 0)):
            song.refresh_outputs()
        with patch.object(song.audio, "query_devices", return_value=devices):
            song.toggle_listen(2)
            song.toggle_destination(True)
            self.assertTrue(song.dual and song.monitor_on)
            song.choose_local("Speakers")  # both outputs: restart onto the new earphones
            self.assertTrue(song.dual and song.monitor_on)
            self.assertEqual(native.start_dual.call_args.args, ("Headphones", "Speakers", "CABLE Input"))
            song.toggle_destination(False)  # my earphones off: the virtual mic alone
            self.assertFalse(song.dual)
            self.assertEqual(song.view.monitor_output.current(), 1)
            calls = len(native.calls)
            song.choose_local("Headphones")  # only remembered for 오인페 -> 이어폰
            self.assertEqual(song.view.monitor_output.current(), 1)
            self.assertEqual(song.local_output, "Headphones")
            self.assertTrue(song.monitor_on)
            self.assertEqual(len(native.calls), calls)
            song.choose_local("CABLE Input")  # not an earphone choice
            self.assertEqual(song.local_output, "Headphones")
            song.toggle_monitor()
        song.shutdown()

    def test_song_route_requires_standard_cable(self):
        song = self.song_app()
        outputs = [(0, "Headphones"), (1, "CABLE In 16ch(VB-Audio Virtual Cable)")]
        with patch.object(ui_app, "output_choices", return_value=(outputs, 0)):
            song.refresh_outputs()
        self.assertEqual(str(song.view.cable_button["state"]), "disabled")
        self.assertIn("VB-CABLE", song.view.route_hint.get())

    def test_ver3_is_mode3(self):
        from test_monitor import FakeNative

        from speaking_recorder import tune

        song = self.song_app()
        native = FakeNative()
        self.give_headphones(song, native)
        song.autotune_ready = True
        song.toggle_listen(tune.VER3)
        self.assertEqual(song.monitor.version, 3)
        self.assertIn(("tune", 1, song.autotune_key, 3), native.calls)
        song.shutdown()

    def test_clipping_warning_while_listening(self):
        from test_monitor import FakeNative

        from speaking_recorder import tune

        song = self.song_app()
        native = FakeNative()
        self.give_headphones(song, native)
        song.autotune_ready = True
        song.toggle_listen(tune.VER3)
        with patch.object(song.monitor, "take_peak", return_value=0.95):
            self.wait_for(lambda: "입력이 너무 커요" in song.view.status.get())
        with patch.object(song.monitor, "take_peak", return_value=0.5):
            with patch.object(ui_app.time, "monotonic", return_value=time.monotonic() + 3.5):
                self.wait_for(lambda: song.view.status.get() == "대기")
        song.shutdown()

    def test_listen_start_failure_reverts_to_off(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.give_headphones(song, FakeNative())
        with patch.object(song.monitor, "start", side_effect=RuntimeError("busy")):
            song.toggle_listen()
        self.assertEqual(song.autotune_level, 0)
        self.assertFalse(song.monitor_on)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "OFF")
        self.assertTrue(self.errors)
        song.shutdown()

    def test_ctrl_m_no_longer_toggles_listening(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.give_headphones(song, FakeNative())
        self.show()
        self.key("m")
        self.assertFalse(song.monitor_on)
        song.shutdown()

    def test_listen_button_is_off_without_headphone_output(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.give_headphones(song, FakeNative())
        song.toggle_listen()
        self.assertTrue(song.monitor_on)
        with patch.object(ui_app, "output_choices", return_value=([], -1)):
            song.refresh_outputs()
        self.assertFalse(song.monitor_on)
        self.assertEqual(song.autotune_level, 0)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "OFF")
        self.assertEqual(str(song.view.listen_buttons[1].cget("state")), "disabled")
        song.shutdown()

    def test_failed_restart_after_device_change_shows_off(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.give_headphones(song, FakeNative())
        song.toggle_listen()
        self.assertTrue(song.monitor_on)
        with patch.object(song.monitor, "start", side_effect=RuntimeError("busy")):
            song.restart_monitor()
        self.assertFalse(song.monitor_on)
        self.assertEqual(song.autotune_level, 0)
        self.assertEqual(song.view.listen_buttons[1].cget("text"), "OFF")
        song.shutdown()

    def button_texts(self, song):
        return {n: song.view.listen_buttons[n].cget("text") for n in (1, 2, 3)}

    def test_versions_are_mutually_exclusive(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.assertTrue(song.autotune_ready)
        native = FakeNative()
        self.give_headphones(song, native)
        labels = {w.text() for w in song.view.listen_row.findChildren(QAbstractButton)}
        self.assertTrue({"튠 VER1", "VER2", "VER3"} <= labels, labels)
        self.assertEqual(self.button_texts(song), {1: "OFF", 2: "OFF", 3: "OFF"})
        song.toggle_listen(2)
        self.assertEqual(self.button_texts(song), {1: "OFF", 2: "ON", 3: "OFF"})
        self.assertEqual(song.monitor.version, 2)
        self.assertIn(("tune", 1, None, 2), native.calls)
        self.assertTrue(song.monitor_on)
        song.toggle_listen(3)
        self.assertEqual(self.button_texts(song), {1: "OFF", 2: "OFF", 3: "ON"})
        self.assertEqual((song.monitor.version, song.monitor.autotune), (3, 1))
        self.assertTrue(song.monitor_on)
        song.toggle_listen(3)
        self.assertEqual(self.button_texts(song), {1: "OFF", 2: "OFF", 3: "MAX"})
        self.assertEqual(song.monitor.autotune, 2)
        song.toggle_listen(3)
        self.assertEqual(self.button_texts(song), {1: "OFF", 2: "OFF", 3: "OFF"})
        self.assertTrue(song.monitor_on, "tune OFF keeps the mic, dry")
        song.toggle_listen(1)  # VER1 still steps OFF -> ON from any other version
        self.assertEqual(self.button_texts(song), {1: "ON", 2: "OFF", 3: "OFF"})
        self.assertEqual(song.monitor.version, 1)
        song.shutdown()

    def test_ctrl_y_and_u_pick_versions(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.give_headphones(song, FakeNative())
        self.show()
        self.key("y")
        self.assertEqual((song.autotune_version, song.autotune_level), (2, 1))
        self.key("u")
        self.assertEqual((song.autotune_version, song.autotune_level), (3, 1))
        self.key("u")
        self.assertEqual((song.autotune_version, song.autotune_level), (3, 2))
        self.key("t")
        self.assertEqual((song.autotune_version, song.autotune_level), (1, 1))
        with patch.object(ui_app, "output_choices", return_value=([], -1)):
            song.refresh_outputs()  # buttons disabled: the shortcuts do nothing
        self.key("y")
        self.assertEqual(song.autotune_version, 1)  # Ctrl+Y would have picked VER2
        self.assertEqual(song.autotune_level, 0)
        self.assertFalse(song.monitor_on)
        song.shutdown()

    def test_take_keeps_version_it_started_with(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.give_headphones(song, FakeNative(exclusive=False))
        song.toggle_listen(3)
        song.toggle_listen(3)  # VER3 MAX
        with patch("speaking_recorder.tune.apply_to_take") as apply:
            song.start()
            self.wait_for(lambda: song.state == "recording")
            song.toggle_listen(2)  # switching mid-take changes only what is heard
            self.assertEqual((song.autotune_version, song.autotune_level), (2, 1))
            song.stop()
            self.wait_for(lambda: apply.called and song.state == "idle")
        args = apply.call_args
        self.assertEqual(args.args[0], song.last_file)
        self.assertEqual((args.kwargs["version"], args.kwargs["level"]), (3, 2))
        self.assertEqual(song.view.status.get(), "VER3 적용 완료")
        song.shutdown()

    def test_stage_and_status_name_the_version(self):
        from test_monitor import FakeNative

        song = self.song_app()
        self.give_headphones(song, FakeNative())
        self.show()
        song.toggle_listen(2)
        self.assertTrue(song.view.monitor_status.get().startswith("VER2 듣는 중 · "),
                        song.view.monitor_status.get())
        # Classic: 16 ms buffers + (144 + half of 196 Hz's 244.9-frame period) / 48 kHz.
        self.assertIn("지연 약 22 ms", song.view.monitor_status.get())

        def stage_texts():
            return song.view.canvas.labels()

        self.wait_for(lambda: "2" in stage_texts())  # its badge rides the voice line
        song.toggle_listen(3)
        song.toggle_listen(3)
        self.assertTrue(song.view.monitor_status.get().startswith("VER3 듣는 중 · "))
        self.wait_for(lambda: "3" in stage_texts() and song.view.autotune_level == 2)
        song.toggle_listen(1)
        self.assertTrue(song.view.monitor_status.get().startswith("하드튠 듣는 중 · "))
        self.assertIn("지연 약 19 ms", song.view.monitor_status.get())  # VER1: unchanged
        self.wait_for(lambda: "1" in stage_texts())
        song.monitor.native.pitch = lambda: (0.0, 0.0, 0.0)  # silent: the period is unknown
        song.toggle_listen(2)
        self.assertIn("지연 최소 19 ms", song.view.monitor_status.get())
        song.shutdown()

    def test_tuned_take_badge_is_generic(self):
        import wave

        song = self.song_app()
        day = song.folder / "2026-11-26"
        (day / ".raw").mkdir(parents=True)
        for path in (day / "take.wav", day / ".raw" / "take.wav"):
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(48000)
                audio.writeframes(b"\0\0" * 4800)
        takes = song.view.library
        takes.refresh()
        self.wait_for(lambda: takes.records)

        row = " ".join(self.row_texts(takes))
        self.assertIn("튠", row)
        self.assertNotIn("하드튠", row)
        song.shutdown()

    def test_badges_tell_tune_from_legacy_gate(self):
        import wave

        song = self.song_app()
        day = song.folder / "2026-11-29"
        (day / ".raw").mkdir(parents=True)
        for path in (day / "gated.wav", day / ".raw" / "gated.wav"):
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(48000)
                audio.writeframes(b"\0\0" * 4800)
        (day / ".raw" / "gated.json").write_text('{"tune": false, "gate": true}', encoding="utf-8")
        takes = song.view.library
        takes.refresh()
        self.wait_for(lambda: takes.records)

        row = " ".join(self.row_texts(takes))
        self.assertIn("게이트", row)
        self.assertNotIn("튠", row)
        song.shutdown()

    def listening_song(self):
        from test_monitor import FakeNative

        song = self.song_app()
        native = FakeNative()
        self.give_headphones(song, native)
        song.autotune_ready = True
        return song, native

    def test_self_button_listens_without_tune(self):
        song, native = self.listening_song()
        buttons = song.view.listen_buttons
        self.assertEqual(list(buttons), [1, 2, 3, ui_app.SELF])  # SELF after VER3
        song.toggle_listen(ui_app.SELF)
        self.assertTrue(song.monitor_on)
        self.assertEqual(song.monitor.autotune, 0)
        self.assertEqual(buttons[ui_app.SELF].cget("text"), "ON")
        self.assertEqual([buttons[v].cget("text") for v in (1, 2, 3)], ["OFF"] * 3)
        self.assertTrue(song.view.monitor_status.get().startswith("내 목소리 듣는 중"))
        song.toggle_listen(ui_app.SELF)  # pressing it again never switches the mic off
        self.assertTrue(song.monitor_on)
        self.assertEqual(buttons[ui_app.SELF].cget("text"), "ON")
        song.shutdown()

    def test_tune_off_keeps_the_mic_and_sends_the_dry_voice(self):
        song, native = self.listening_song()
        buttons = song.view.listen_buttons
        song.toggle_listen(1)
        song.toggle_listen(1)
        self.assertEqual(song.autotune_level, 2)  # MAX
        starts = sum(1 for call in native.calls if call[0] == "start")
        song.toggle_listen(1)  # MAX -> OFF
        self.assertTrue(song.monitor_on)
        self.assertEqual(song.monitor.autotune, 0)
        self.assertEqual(sum(1 for call in native.calls if call[0] == "start"), starts)
        self.assertEqual([buttons[v].cget("text") for v in (1, 2, 3)], ["OFF"] * 3)
        self.assertEqual(buttons[ui_app.SELF].cget("text"), "ON")
        song.toggle_listen(1)  # OFF -> ON tunes the same running mic again
        self.assertTrue(song.monitor_on)
        self.assertEqual(song.monitor.autotune, 1)
        song.toggle_monitor()  # only the mic switch stops it
        self.assertFalse(song.monitor_on)
        song.shutdown()

    def test_self_and_versions_are_exclusive(self):
        song, native = self.listening_song()
        buttons = song.view.listen_buttons
        song.toggle_listen(ui_app.SELF)
        song.toggle_listen(2)
        self.assertEqual(buttons[2].cget("text"), "ON")
        self.assertEqual(buttons[ui_app.SELF].cget("text"), "OFF")
        self.assertEqual(song.monitor.autotune, 1)
        song.toggle_listen(ui_app.SELF)
        self.assertEqual(buttons[ui_app.SELF].cget("text"), "ON")
        self.assertEqual(buttons[2].cget("text"), "OFF")
        self.assertEqual(song.monitor.autotune, 0)
        self.assertTrue(song.monitor_on)
        song.shutdown()

    def test_key_change_while_self_keeps_the_dry_engine(self):
        song, native = self.listening_song()
        song.toggle_listen(ui_app.SELF)
        song.view.key_box.current(10)  # A
        song.view.key_box.event_generate("<<ComboboxSelected>>")
        self.pump()
        self.assertEqual(song.autotune_key, (9, True))
        self.assertEqual(native.calls[-1], ("tune", 0, (9, True), 3))  # level 0 on mode3, not engine "SELF"
        song.shutdown()

    def test_out_of_key_mode_needs_a_key_and_goes_with_the_take(self):
        from unittest.mock import patch

        song, native = self.listening_song()
        view = song.view
        song.update_buttons()
        self.assertEqual(str(view.out_of_key_box.cget("state")), "disabled")  # automatic key
        view.key_box.current(5)  # E (minor)
        view.key_box.event_generate("<<ComboboxSelected>>")
        self.pump()
        self.assertEqual(str(view.out_of_key_box.cget("state")), "normal")
        view.out_of_key_box.invoke()
        self.assertTrue(song.out_of_key)
        song.toggle_listen(1)  # VER1 ON: the take gets tuned with the mode it started with
        self.assertEqual(native.calls[-1], ("tune", 1, (4, True), 1, "out of key"))
        with patch("speaking_recorder.tune.apply_to_take") as apply:
            song.start()
            self.wait_for(lambda: song.state == "recording")
            view.out_of_key_box.invoke()  # switching mid-take changes only what is heard
            self.assertEqual(native.calls[-1], ("tune", 1, (4, True), 1))
            song.stop()
            self.wait_for(lambda: apply.called and song.state == "idle")
        self.assertTrue(apply.call_args.kwargs["out_of_key"])
        view.out_of_key_box.invoke()
        view.key_box.current(0)  # automatic: the mode has no key to step out of
        view.key_box.event_generate("<<ComboboxSelected>>")
        self.pump()
        self.assertEqual(native.calls[-1], ("tune", 1, None, 1))
        self.assertEqual(str(view.out_of_key_box.cget("state")), "disabled")
        song.shutdown()

    def test_mix_switch_reaches_the_engine_is_saved_and_mixes_self_takes(self):
        from unittest.mock import patch

        from speaking_recorder.config import SONG, load_mix

        song, native = self.listening_song()
        self.assertFalse(song.view.mix.get())
        song.toggle_listen(ui_app.SELF)
        self.assertEqual(native.calls[-1], ("tune", 0, None, 3))
        song.view.mix_box.invoke()
        self.assertEqual(native.calls[-1], ("tune", 0, None, 3, "mix"))  # dry voice + mix
        self.assertTrue(load_mix(self.folder / SONG.settings_name))
        self.assertIn("내 목소리 듣는 중 + 믹스", song.view.monitor_status.get())
        with patch("speaking_recorder.tune.apply_to_take") as apply:
            song.start()
            self.wait_for(lambda: song.state == "recording")
            song.stop()
            self.wait_for(lambda: apply.called and song.state == "idle")
        args = apply.call_args  # SELF takes: VER3 at OFF with the mix
        self.assertEqual((args.kwargs["level"], args.kwargs["version"], args.kwargs["mix"]),
                         (0, 3, True))
        self.assertEqual(song.view.status.get(), "믹스 적용 완료")
        song.toggle_listen(3)  # VER3 tunes with its own chain: the switch is passed, DLL skips
        self.assertEqual(native.calls[-1], ("tune", 1, None, 3, "mix"))
        song.view.mix_box.invoke()
        self.assertEqual(native.calls[-1], ("tune", 1, None, 3))
        self.assertFalse(load_mix(self.folder / SONG.settings_name))
        song.shutdown()

    def test_ctrl_i_toggles_self(self):
        song, native = self.listening_song()
        self.show()
        self.key("i")
        self.assertTrue(song.monitor_on)
        self.assertEqual(song.view.listen_buttons[ui_app.SELF].cget("text"), "ON")
        song.shutdown()

    def test_noise_gate_switch_is_gone(self):
        song, native = self.listening_song()
        self.assertFalse(hasattr(song.view, "noise_gate_check"))

        texts = [w.text() for w in self.root.findChildren(QLabel)]
        texts += [w.text() for w in self.root.findChildren(QAbstractButton)]
        self.assertIn("키 밖 음 허용", texts)  # the search sees the switches
        self.assertNotIn("노이즈 게이트", texts)
        song.toggle_listen(ui_app.SELF)
        self.assertEqual([c for c in native.calls if c[0] == "gate"], [])
        song.shutdown()

    def test_untuned_take_is_saved_as_recorded(self):
        from speaking_recorder import tune

        song = self.song_app()
        self.assertTrue(song.autotune_ready)
        with patch.object(tune, "apply_to_take") as apply:
            song.start()
            self.wait_for(lambda: song.state == "recording")
            song.stop()
            self.wait_for(lambda: song.state == "idle")
        apply.assert_not_called()
        self.assertEqual(song.view.status.get(), "저장 완료")
        song.shutdown()


    def mr_take(self, song):
        from test_mix import make_take

        take = make_take(song.folder)
        takes = song.view.library
        takes.refresh()
        self.wait_for(lambda: takes.records)
        return take, takes

    def test_take_with_mr_opens_the_mixer_and_keeps_its_settings(self):
        from test_mix import FakeOutput

        from speaking_recorder.core.takes import read_mix_record

        song = self.song_app()
        take, takes = self.mr_take(song)
        self.assertIs(takes.audio, song.audio)
        takes.audio = FakeOutput()
        labels = " ".join(self.row_texts(takes))
        self.assertIn("MR", labels)
        with patch("speaking_recorder.qtui.song_takes.play_file") as play:
            self.click(takes.row_widgets[0])
        play.assert_not_called()
        mixer = takes.mixer
        self.assertIsNotNone(mixer)
        self.assertTrue(mixer.window.windowTitle().startswith("믹스"))
        self.wait_for(lambda: mixer.volume_texts["voice"].text() == "100%")
        self.assertFalse(mixer.tick_timer.isActive())
        mixer.volume_scales["mr"].set(40)
        mixer.mute_buttons["voice"].click()
        mixer.solo_buttons["mr"].click()
        mixer.sync_scale.set(-25)
        self.pump()
        self.assertEqual(mixer.mix.settings.gains(), (0.0, 0.4))
        self.assertEqual(mixer.sync_text.text(), "-25 ms")
        self.assertEqual(mixer.mute_buttons["voice"].property("on"), "true")
        mixer.play_button.click()  # the fake stream plays to the end at once
        self.assertGreater(len(takes.audio.blocks), 0)
        self.assertTrue(mixer.tick_timer.isActive())
        self.wait_for(lambda: not mixer.play_button.playing)
        self.assertFalse(mixer.tick_timer.isActive())
        mixer.close()
        self.assertIsNone(takes.mixer)
        record = read_mix_record(take)
        self.assertEqual((record["mr"], record["voice_mute"], record["sync_ms"]), (0.4, True, -25.0))
        self.assertNotIn("mr_solo", record)
        song.shutdown()

    def test_mixer_exports_a_mix_that_joins_the_takes(self):
        from test_mix import FakeOutput

        song = self.song_app()
        take, takes = self.mr_take(song)
        takes.audio = FakeOutput()
        takes.open_mixer(take)
        mixer = takes.mixer
        destination = take.parent / "take_mix.wav"
        from speaking_recorder.ui.dialogs import filedialog

        with patch.object(filedialog, "asksaveasfilename", return_value=str(take)):
            mixer.export()  # never over the take itself
        self.assertTrue(self.errors)
        with patch.object(filedialog, "asksaveasfilename", return_value=str(destination)):
            mixer.export()
        self.assertTrue(destination.exists())
        self.assertIn("take_mix.wav", mixer.status.text())
        self.wait_for(lambda: len(takes.records) == 2)
        song.shutdown()

    def test_deleting_a_take_recycles_its_mr_too(self):
        from speaking_recorder.core.takes import backing_track, mix_record

        song = self.song_app()
        take, takes = self.mr_take(song)
        with patch("speaking_recorder.qtui.dialogs.ask", return_value=True), \
                patch("speaking_recorder.qtui.song_takes.recycle_file") as recycle:
            takes.delete(take)
        recycled = [call.args[0] for call in recycle.call_args_list]
        self.assertEqual(recycled, [take, backing_track(take), mix_record(take)])
        song.shutdown()

    def test_unsupported_mr_capture_is_not_retried_every_take(self):
        from test_recorder import FakeBacking

        song = self.song_app()
        song.native_audio = True
        made = []

        def capture():
            made.append(FakeBacking(start_error="process loopback unsupported"))
            return made[-1]

        with patch.object(ui_app.tune, "LoopbackCapture", side_effect=capture):
            for _ in range(2):
                song.start()
                self.wait_for(lambda: song.state == "recording")
                song.stop()
                self.wait_for(lambda: song.state == "idle")
        self.assertEqual(len(made), 1)
        self.assertFalse(song.loopback_ok)
        song.shutdown()

    def test_studio_animation_sleeps_when_idle_and_resumes_for_live_input(self):
        song = self.song_app()
        self.show()
        view = song.view
        self.assertFalse(view.frame_timer.isActive())
        view.show_pitch((220, 220, 1))
        self.assertTrue(view.frame_timer.isActive())
        view.show_pitch(None)
        self.assertFalse(view.frame_timer.isActive())
        view.stop_button.configure(state="normal")
        self.assertTrue(view.frame_timer.isActive())
        view.body.hide()
        self.assertFalse(view.frame_timer.isActive())
        view.body.show()
        self.assertTrue(view.frame_timer.isActive())
        view.stop_button.configure(state="disabled")
        self.assertFalse(view.frame_timer.isActive())
        song.shutdown()

    def test_library_coalesces_refresh_and_cancels_scan_on_close(self):
        from threading import Event

        song = self.song_app()
        takes = song.view.library
        entered, cancelled = Event(), Event()

        def scan(folder, cancel=None):
            entered.set()
            if cancel is not None and cancel.wait(2):
                cancelled.set()
            return []

        with patch("speaking_recorder.qtui.song_takes.scan_recordings", side_effect=scan) as read:
            takes.refresh()
            self.wait_for(entered.is_set)
            for _ in range(10):
                takes.refresh()
            song.shutdown()
            self.assertTrue(cancelled.is_set())
            self.assertEqual(read.call_count, 1)

    def test_large_library_loads_more_rows_on_scroll(self):
        from test_mix import write_wav

        song = self.song_app()
        self.show()
        takes = song.view.library
        for n in range(64):
            write_wav(song.folder / f"{n}.wav", 100, 4800)
        takes.refresh()
        self.wait_for(lambda: len(takes.records) == 64)
        self.assertLess(len(takes.row_widgets), 64)
        bar = takes.scroll.verticalScrollBar()
        for _ in range(6):
            self.pump()
            bar.setValue(bar.maximum())
        self.assertEqual([r.record for r in takes.row_widgets], takes.records)
        song.shutdown()

    def test_take_interactions_keep_rows_and_refresh_their_state(self):
        from test_mix import write_wav

        song = self.song_app()
        takes = song.view.library
        song.folder.mkdir(exist_ok=True)
        for name in ("one.wav", "two.wav"):
            write_wav(song.folder / name, 100, 4800)
        takes.refresh()
        self.wait_for(lambda: len(takes.records) == 2)
        first, second = takes.row_widgets
        with patch("speaking_recorder.qtui.song_takes.play_file"):
            takes.toggle(first.record)
            self.assertEqual(first.play.text(), "재생 중")
            takes.toggle(second.record)
            self.assertEqual(first.play.text(), "재생")
            self.assertEqual(second.play.text(), "재생 중")
        song.stop_playback()
        self.assertIsNone(takes.play_timer)
        self.assertIsNone(takes.playing)
        takes.set_idle(False)
        self.assertFalse(first.delete.isEnabled())
        self.assertFalse(second.play.isEnabled())
        takes.set_idle(True)
        self.assertTrue(first.delete.isEnabled())
        self.assertEqual(second.play.text(), "재생")
        self.assertEqual(takes.row_widgets, [first, second])
        song.shutdown()

    def test_take_without_mr_still_plays_on_tap(self):
        song = self.song_app()
        day = song.folder / "2026-12-09"
        day.mkdir(parents=True)
        import wave

        with wave.open(str(day / "take.wav"), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(48000)
            audio.writeframes(b"\0\0" * 4800)
        takes = song.view.library
        takes.refresh()
        self.wait_for(lambda: takes.records)
        with patch("speaking_recorder.qtui.song_takes.play_file") as play:
            self.click(takes.row_widgets[0])
        play.assert_called_once()
        self.assertIsNone(takes.mixer)
        song.shutdown()


if __name__ == "__main__":
    unittest.main()
