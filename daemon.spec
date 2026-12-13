# -*- mode: python ; coding: utf-8 -*-
import glob as _glob
import os

from PyInstaller.utils.hooks import collect_all

# cryptography (transitive via mcp 2.x) ships a Rust extension (_rust.pyd)
# linked against OpenSSL DLLs whose filenames vary by version; the stock
# contrib hook missed them on CI (release run 49127450251: "DLL load failed
# while importing _rust"). Collect the whole package explicitly.
_crypto_datas, _crypto_binaries, _crypto_hidden = collect_all('cryptography')
# cryptography >=51 keeps OpenSSL DLLs in the sibling cryptography.libs/
# dir (auditwheel), outside the package collect_all scans; add them too.
try:
    import cryptography as _crypto_pkg
    _libs_dir = os.path.join(os.path.dirname(os.path.dirname(_crypto_pkg.__file__)), 'cryptography.libs')
    for _dll in _glob.glob(os.path.join(_libs_dir, '*.dll')):
        _crypto_binaries.append((_dll, '.'))
except Exception:
    pass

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
    binaries=_crypto_binaries,
    datas=_datas + _crypto_datas,
    hiddenimports=_crypto_hidden,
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
