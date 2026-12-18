"""Tests for daemon.py — crash_dump rotation, boot helpers."""
import pathlib


def test_crash_dump_rotated_when_over_1mb(tmp_path):
    """crash_dump.log > 1MB on boot should be renamed to crash_dump.log.bak."""
    crash_log = tmp_path / "crash_dump.log"
    bak_log   = tmp_path / "crash_dump.log.bak"

    crash_log.write_bytes(b"x" * (1024 * 1024 + 1))  # 1MB + 1 byte

    from daemon import _rotate_crash_dump
    _rotate_crash_dump(crash_log)

    assert bak_log.exists()
    assert not crash_log.exists() or crash_log.stat().st_size == 0


def test_crash_dump_not_rotated_when_under_1mb(tmp_path):
    """crash_dump.log under 1MB should not be rotated."""
    crash_log = tmp_path / "crash_dump.log"
    crash_log.write_text("small log")

    from daemon import _rotate_crash_dump
    _rotate_crash_dump(crash_log)

    assert crash_log.exists()
    assert not (tmp_path / "crash_dump.log.bak").exists()


def test_crash_dump_not_rotated_when_missing(tmp_path):
    """No crash_dump.log should not raise."""
    crash_log = tmp_path / "crash_dump.log"

    from daemon import _rotate_crash_dump
    _rotate_crash_dump(crash_log)  # must not raise

    assert not crash_log.exists()


def test_ensure_ffmpeg_on_path_finds_any_winget_version(tmp_path, monkeypatch):
    import os

    package_bin = (
        tmp_path / "Microsoft" / "WinGet" / "Packages"
        / "Gyan.FFmpeg.Shared_Test" / "ffmpeg-8.0.1-full_build" / "bin"
    )
    package_bin.mkdir(parents=True)
    (package_bin / "ffmpeg.exe").write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("PATH", "")

    from daemon import _ensure_ffmpeg_on_path
    _ensure_ffmpeg_on_path()

    assert str(package_bin) in os.environ["PATH"]


def test_probe_ollama_sets_available_true(monkeypatch):
    """When GET /api/tags returns ok=True, session is set to True."""
    from unittest.mock import MagicMock, patch
    from src import config as cfg_mod
    cfg_mod._SESSION.clear()

    mock_resp = MagicMock()
    mock_resp.ok = True

    with patch("requests.get", return_value=mock_resp) as mock_get:
        from daemon import _probe_ollama_health
        _probe_ollama_health()

    from src.config import session_get
    assert session_get("ollama_available") is True
    mock_get.assert_called_once_with("http://127.0.0.1:11434/api/tags", timeout=0.2)


def test_probe_ollama_sets_available_false_on_connection_error(monkeypatch):
    """When requests.get raises ConnectionError, session is False."""
    import requests
    from unittest.mock import patch
    from src import config as cfg_mod
    cfg_mod._SESSION.clear()

    with patch("requests.get", side_effect=requests.exceptions.ConnectionError):
        from daemon import _probe_ollama_health
        _probe_ollama_health()

    from src.config import session_get
    assert session_get("ollama_available") is False


def test_probe_ollama_sets_available_false_on_non_ok_status(monkeypatch):
    """When server responds but ok=False (e.g. 503), session is False."""
    from unittest.mock import MagicMock, patch
    from src import config as cfg_mod
    cfg_mod._SESSION.clear()

    mock_resp = MagicMock()
    mock_resp.ok = False

    with patch("requests.get", return_value=mock_resp):
        from daemon import _probe_ollama_health
        _probe_ollama_health()

    from src.config import session_get
    assert session_get("ollama_available") is False


def test_save_window_on_exit_saves_all_stores_and_never_raises():
    """audit 7: finally-path helper saves history/memory/diary even when
    one save (or the data-state log) raises — it must never mask the
    original app.exec() exception."""
    from unittest.mock import MagicMock

    from daemon import _save_window_on_exit

    window = MagicMock()
    window._log_data_state.side_effect = RuntimeError("log boom")
    window._history.save.side_effect = RuntimeError("history boom")

    _save_window_on_exit(window)  # must not raise

    window._log_data_state.assert_called_once_with("Shutdown")
    window._history.save.assert_called_once_with()
    window._memory.save.assert_called_once_with()
    window._diary_store.save.assert_called_once_with()


def test_save_window_on_exit_none_is_noop():
    from daemon import _save_window_on_exit

    _save_window_on_exit(None)  # must not raise


def test_save_window_on_exit_warns_when_save_returns_false(caplog):
    """E1-4: a store whose save() returns False logs a warning (parity with
    the coalescer) instead of failing silently."""
    import logging
    from unittest.mock import MagicMock

    from daemon import _save_window_on_exit

    window = MagicMock()
    window._log_data_state.return_value = None
    window._memory.save.return_value = False

    with caplog.at_level(logging.WARNING, logger="daemon"):
        _save_window_on_exit(window)  # must not raise

    assert any(
        "_memory" in rec.message and "False" in rec.message
        for rec in caplog.records if rec.levelno == logging.WARNING
    ), caplog.records


def test_emergency_flush_saves_diary():
    """audit 7: atexit/crash flush saves the diary unconditionally, not
    only when the coalescer has it marked dirty."""
    from unittest.mock import MagicMock

    from daemon import _emergency_flush

    window = MagicMock()
    _emergency_flush(window)

    window._write_coalescer.flush.assert_called_once_with()
    window._memory.save.assert_called_once_with()
    window._history.save.assert_called_once_with()
    window._diary_store.save.assert_called_once_with()
    # E1-2: atexit flush also best-effort closes the interactive session.
    window._close_opencode_session.assert_called_once_with()


def test_emergency_flush_session_close_failure_never_raises():
    """E1-2: a raising session close must not mask the flush or propagate."""
    from unittest.mock import MagicMock

    from daemon import _emergency_flush

    window = MagicMock()
    window._close_opencode_session.side_effect = RuntimeError("close boom")
    _emergency_flush(window)  # must not raise
    window._diary_store.save.assert_called_once_with()
