# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

datas = [('assets/audio-tower.ico', 'assets'), ('assets/fonts/*.otf', 'assets/fonts'),
         ('assets/icons/*.svg', 'assets/icons'), ('LICENSE', '.'),
         ('THIRD_PARTY_NOTICES.md', '.'), ('licenses', 'licenses')]
# Tune DSP and low-latency monitor (vocal-tune-engine, see docs/architecture.md).
binaries = [('speaking_recorder/tune/ta_tune.dll', 'tune')]
host = Path(os.environ["VOLUME_BOOSTER_ROOT"]) / "publish/console/VolumeBooster.ConsoleHost.exe"
datas.append((str(host), 'audio'))
hiddenimports = ['_cffi_backend']
tmp_ret = collect_all('_sounddevice_data')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['speaking_recorder/__main__.py'],
    pathex=[SPECPATH],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # sounddevice imports NumPy only if present; the app does not use it (it would double
    # the EXE and its start-up time).
    # The UI is Qt; Tk only remains for the legacy test views.
    excludes=['numpy', 'tkinter', '_tkinter', 'PySide6.QtNetwork'],
    noarchive=False,
    optimize=0,
)
# Hooks may discover ASIO as well; filter after Analysis to cover both paths.
a.binaries = [entry for entry in a.binaries if 'asio' not in entry[0].lower()]
a.datas = [entry for entry in a.datas if 'asio' not in entry[0].lower()]
# Omit plugins the widgets UI never loads.
# Kept: qwindows (platform), qsvg (stylesheet icons), qico (window icon), qmodernwindowsstyle.
UNUSED_QT = ('opengl32sw', 'qt6network', 'qtnetwork', 'qdirect2d', 'qoffscreen', 'qminimal',
             'qtiff', 'qwebp', 'qgif', 'qjpeg', 'qicns', 'qtga', 'qwbmp', 'qpdf',
             'networkinformation', 'tls', 'translations', 'qt6pdf', 'qt6qml', 'qt6quick',
             'qt6virtualkeyboard')
a.binaries = [e for e in a.binaries if not any(n in e[0].lower() for n in UNUSED_QT)]
a.datas = [e for e in a.datas if not any(n in e[0].lower() for n in UNUSED_QT)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='AudioTower',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets\\audio-tower.ico'],
)

# Install dependencies once alongside the launcher instead of unpacking at every launch.
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='AudioTower')
