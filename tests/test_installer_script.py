# tests/test_installer_script.py
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ISS = (ROOT / "installer" / "daemon_setup.iss").read_text(encoding="utf-8")
BUILD = (ROOT / "installer" / "build-installer.ps1").read_text(encoding="utf-8")


def test_installer_is_per_user_no_admin():
    assert "PrivilegesRequired=lowest" in ISS
    assert r"DefaultDirName={localappdata}\Daemon" in ISS


def test_installer_shortcuts_and_startup_task():
    assert "desktopicon" in ISS
    assert '"startup"' in ISS
    assert r"CurrentVersion\Run" in ISS
    assert "{autoprograms}\\Daemon" in ISS or "{autoprograms}\Daemon" in ISS


def test_installer_bundles_packaged_app_and_closes_running():
    assert r'Source: "..\dist\Daemon\*"' in ISS
    assert "CloseApplications=yes" in ISS
    assert "recursesubdirs" in ISS


def test_build_script_requires_iscc_and_builds_app_first():
    assert "build.ps1" in BUILD
    assert "ISCC" in BUILD
    assert "daemon_setup.iss" in BUILD


def test_build_script_always_rebuilds_app():
    # No existence guard: a stale dist\Daemon\Daemon.exe must never be
    # silently repackaged as if it were built from current source.
    assert "Daemon.exe missing" not in BUILD
    assert "Test-Path (Join-Path $root 'dist\\Daemon\\Daemon.exe')" not in BUILD
    assert "& powershell -ExecutionPolicy Bypass -File (Join-Path $root 'build.ps1')" in BUILD


def test_installer_warns_when_opencode_missing():
    assert "[Code]" in ISS
    assert "opencode.exe" in ISS
    assert "MsgBox" in ISS
