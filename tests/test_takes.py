import os
import sys
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speaking_recorder.core.takes import (
    backing_track,
    companions,
    has_backing,
    read_mix_record,
    scan_recordings,
    write_mix_record,
)


class LibraryTests(unittest.TestCase):
    def test_scan_prunes_hidden_audio_directories_before_reading_them(self):
        from unittest.mock import patch

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in (".raw", ".mr", ".archive", "normal"):
                (folder / name).mkdir()
            with patch("os.scandir", wraps=os.scandir) as scan:
                self.assertEqual(scan_recordings(folder), [])
            visited = {Path(call.args[0]).name for call in scan.call_args_list}
            self.assertIn("normal", visited)
            self.assertFalse(visited & {".raw", ".mr", ".archive"})

    def test_nested_wav_metadata_and_invalid_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / '2026-11-16'
            nested.mkdir()
            path = nested / '연습.WAV'
            with wave.open(str(path), 'wb') as w:
                w.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                w.writeframes(b'\0\0' * 8000)
            (root / 'broken.wav').write_bytes(b'broken')
            records = scan_recordings(root)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].path, path)
            self.assertEqual(records[0].seconds, 1)
            self.assertEqual(records[0].size, path.stat().st_size)
            self.assertEqual(scan_recordings(root / 'missing'), [])

    def test_latest_first_uses_modification_time_not_filename(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, modified in [('z-old.wav', 1700000000), ('a-new.wav', 1700000020)]:
                with wave.open(str(root / name), 'wb') as audio:
                    audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                    audio.writeframes(b'\0\0' * 80)
                os.utime(root / name, (modified, modified))
            self.assertEqual([r.path.name for r in scan_recordings(root)],
                             ['a-new.wav', 'z-old.wav'])


    def test_mr_lives_in_a_hidden_folder_with_its_record(self):
        with TemporaryDirectory() as tmp:
            take = Path(tmp) / '2026-12-09' / 'take.wav'
            for path in (take, backing_track(take)):
                path.parent.mkdir(parents=True, exist_ok=True)
                with wave.open(str(path), 'wb') as w:
                    w.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                    w.writeframes(b'\0\0' * 80)
            self.assertEqual(backing_track(take).parent.name, '.mr')
            self.assertFalse(has_backing(take))  # no record yet: cut short, plays as a plain take
            self.assertEqual(read_mix_record(take), {})
            write_mix_record(take, {'voice_start_ms': 12.5})
            self.assertTrue(has_backing(take))
            self.assertEqual(read_mix_record(take), {'voice_start_ms': 12.5})
            self.assertEqual([r.path for r in scan_recordings(Path(tmp))], [take])
            self.assertEqual(len(companions(take)), 2)
            backing_track(take).with_suffix('.json').write_text('[1]', encoding='utf-8')
            self.assertEqual(read_mix_record(take), {})
