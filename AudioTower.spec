# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

datas = [('assets/audio-tower.ico', 'assets'), ('LICENSE', '.'),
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
    excludes=['numpy'],
    noarchive=False,
    optimize=0,
)
# Hooks may discover ASIO as well; filter after Analysis to cover both paths.
a.binaries = [entry for entry in a.binaries if 'asio' not in entry[0].lower()]
a.datas = [entry for entry in a.datas if 'asio' not in entry[0].lower()]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='AudioTower',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets\\audio-tower.ico'],
)
