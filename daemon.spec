# -*- mode: python ; coding: utf-8 -*-
import os

_datas = [('assets', 'assets'), ('src', 'src'), ('data/brain_schema.json', 'data'),
          ('.opencode/opencode.json', '.opencode'),
          ('.opencode/skills', '.opencode/skills'),
          ('.opencode/plugins', '.opencode/plugins'),
          ('plugins', 'plugins')]
# FFmpeg staged by build.ps1 into bin/ (gitignored, ~shared DLLs included);
# packaged builds then decode TTS mp3 with zero system prerequisites.
if os.path.exists('bin/ffmpeg.exe'):
    _datas.append(('bin', 'bin'))

a = Analysis(
    ['daemon.py'],
    pathex=[],
    binaries=[],
    datas=_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Daemon',
    icon='assets/daemon.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Daemon',
)
