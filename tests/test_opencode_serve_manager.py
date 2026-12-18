"""Tests for opencode_serve_manager.

The manager ensures `opencode serve --port 4096` is running before the daemon
attempts API calls. If the port is already bound, it does nothing. Otherwise
it spawns a detached background process and waits for it to bind.
"""
import sys
import os
import pytest
from unittest.mock import patch, MagicMock


class FakeCompletedProcess:
    def __init__(self, stdout: str = "", returncode: int = 0):
        self.stdout = stdout
        self.returncode = returncode


def test_port_bound_no_opencode_on_path_reuses_existing(tmp_path):
    """If port is bound but opencode not on PATH, reuse existing (can't kill+respawn)."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)
    with patch("src.opencode_serve_manager.socket.create_connection",
               return_value=fake_sock) as cc, \
         patch("src.opencode_serve_manager.shutil.which", return_value=None), \
         patch("src.opencode_serve_manager.subprocess.Popen") as popen:
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=1.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is True
    cc.assert_called_once_with(("127.0.0.1", 4096), timeout=0.5)
    popen.assert_not_called()


def test_port_bound_kills_and_respawns_fresh(tmp_path):
    """If port is bound and opencode is on PATH, kill existing and spawn fresh."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)

    popen_mock = MagicMock()
    popen_mock.poll.return_value = None

    call_count = {"n": 0}

    def _connect(addr, *args, **kwargs):
        # call 1: initial port bound check → succeeds (port bound)
        # call 2: post-kill check → raises (port freed, will spawn)
        # call 3+: post-spawn check → succeeds
        call_count["n"] += 1
        if call_count["n"] == 1:
            return fake_sock
        if call_count["n"] == 2:
            raise OSError("connection refused (was killed)")
        return fake_sock

    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=_connect), \
         patch("src.opencode_serve_manager.shutil.which",
               return_value="C:/fake/opencode.exe"), \
         patch("src.opencode_serve_manager._kill_process_on_port",
               return_value=True) as kill_mock, \
         patch("src.opencode_serve_manager.subprocess.Popen",
               return_value=popen_mock) as popen:
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=2.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is True
    kill_mock.assert_called_once_with("127.0.0.1", 4096)
    popen.assert_called_once()


def test_port_closed_spawns_opencode_serve(tmp_path):
    """If the port is closed, locate opencode on PATH and spawn it."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)

    popen_mock = MagicMock()
    popen_mock.poll.return_value = None  # process still running

    call_count = {"n": 0}

    def _connect(addr, *args, **kwargs):
        # First call (port check before spawn) raises; subsequent calls (post-spawn)
        # succeed so the function returns True
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise OSError("connection refused")
        return fake_sock

    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=_connect), \
         patch("src.opencode_serve_manager.shutil.which",
               return_value="C:/fake/opencode.exe"), \
         patch("src.opencode_serve_manager.subprocess.Popen",
               return_value=popen_mock) as popen:
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=2.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is True
    popen.assert_called_once()
    args, kwargs = popen.call_args
    cmd = args[0]
    assert cmd[0] == "C:/fake/opencode.exe"
    assert "serve" in cmd
    assert "--port" in cmd
    assert "4096" in cmd
    # opencode v2 only accepts lowercase --log-level values; "DEBUG" made the
    # child exit instantly with a usage error and the daemon never connected.
    assert cmd[cmd.index("--log-level") + 1] == "debug"
    # stdout must be redirected so the child doesn't hold a handle
    assert "stdout" in kwargs
    assert "stderr" in kwargs
    assert "stdin" in kwargs
    # detached so it survives parent exit (uses CREATE_NO_WINDOW + start_new_session)
    assert "creationflags" in kwargs
    flags = kwargs["creationflags"]
    assert flags & 0x08000000  # CREATE_NO_WINDOW
    assert kwargs.get("start_new_session") is True
    # audit 16: serve spawns with cwd at the app/bundle root so it finds
    # .opencode/opencode.json (daemon_fsm MCP) + skills even when the
    # packaged exe is launched from a shortcut with a foreign cwd.
    assert "cwd" in kwargs
    assert os.path.basename(os.path.normpath(kwargs["cwd"])) == "Daemon" or \
        os.path.exists(os.path.join(kwargs["cwd"], ".opencode", "opencode.json"))


def test_opencode_not_in_path_returns_false(tmp_path):
    """If opencode is not on PATH, return False and don't crash."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=OSError("refused")), \
         patch("src.opencode_serve_manager.shutil.which", return_value=None):
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=1.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is False


def test_popen_raises_returns_false(tmp_path):
    """If Popen itself fails (e.g. binary not executable), return False."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=OSError("refused")), \
         patch("src.opencode_serve_manager.shutil.which",
               return_value="C:/fake/opencode.exe"), \
         patch("src.opencode_serve_manager.subprocess.Popen",
               side_effect=OSError("not executable")):
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=1.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is False


def test_does_not_block_longer_than_max_wait(tmp_path):
    """If the spawned server never binds, return False after max_wait seconds."""
    from src.opencode_serve_manager import ensure_opencode_serve_running
    import time

    popen_mock = MagicMock()
    popen_mock.poll.return_value = None

    # Always raise so the bind check never succeeds
    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=OSError("never binds")), \
         patch("src.opencode_serve_manager.shutil.which",
               return_value="C:/fake/opencode.exe"), \
         patch("src.opencode_serve_manager.subprocess.Popen",
               return_value=popen_mock), \
         patch("src.opencode_serve_manager.time.monotonic") as mock_time:
        # Simulate clock advancing past max_wait on every call
        mock_time.side_effect = [0.0, 0.0, 0.0, 0.0, 0.0, 100.0, 100.0, 100.0, 100.0]
        t0 = time.monotonic()
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=2.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is False


def test_url_with_custom_port_parses_correctly(tmp_path):
    """Port is parsed from the URL, not hardcoded to 4096."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)
    with patch("src.opencode_serve_manager.socket.create_connection",
               return_value=fake_sock) as cc, \
         patch("src.opencode_serve_manager.shutil.which", return_value=None), \
         patch("src.opencode_serve_manager.subprocess.Popen") as popen:
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:9999",
            max_wait=1.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is True
    cc.assert_called_once_with(("127.0.0.1", 9999), timeout=0.5)


def test_spawn_log_path_creates_parent_dir(tmp_path):
    """Log file's parent directory is created if it doesn't exist."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    log_path = str(tmp_path / "subdir" / "serve.log")
    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)

    call_count = {"n": 0}

    def _connect(addr, *args, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise OSError("refused")
        return fake_sock

    popen_mock = MagicMock()
    popen_mock.poll.return_value = None
    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=_connect), \
         patch("src.opencode_serve_manager.shutil.which",
               return_value="C:/fake/opencode.exe"), \
         patch("src.opencode_serve_manager.subprocess.Popen",
               return_value=popen_mock):
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=2.0,
            spawn_log_path=log_path,
        )
    assert result is True
    assert os.path.isdir(str(tmp_path / "subdir"))


def test_no_spawn_when_already_running_even_if_max_wait_small(tmp_path):
    """Early return path must not wait at all when port is bound but no opencode on PATH."""
    from src.opencode_serve_manager import ensure_opencode_serve_running

    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)
    with patch("src.opencode_serve_manager.socket.create_connection",
               return_value=fake_sock), \
         patch("src.opencode_serve_manager.shutil.which", return_value=None), \
         patch("src.opencode_serve_manager.subprocess.Popen") as popen, \
         patch("src.opencode_serve_manager.time.monotonic") as clock:
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=10.0,  # large
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is True
    # We never even queried the clock because we returned early
    clock.assert_not_called()


def test_stop_opencode_serve_kills_tracked_pid(monkeypatch):
    import src.opencode_serve_manager as osm
    osm._SERVE_PID = 12345
    killed_pid = [None]

    def mock_run(cmd, **kw):
        if "taskkill" in str(cmd):
            killed_pid[0] = cmd[3] if len(cmd) > 3 else None
        return FakeCompletedProcess(stdout="", returncode=0)

    monkeypatch.setattr("subprocess.run", mock_run)
    osm.stop_opencode_serve()
    assert killed_pid[0] == "12345"
    assert osm._SERVE_PID is None


def test_stop_opencode_serve_noop_when_no_pid(monkeypatch):
    import src.opencode_serve_manager as osm
    osm._SERVE_PID = None
    called = [False]

    def mock_run(cmd, **kw):
        called[0] = True
        return FakeCompletedProcess(stdout="", returncode=0)

    monkeypatch.setattr("subprocess.run", mock_run)
    osm.stop_opencode_serve()
    assert not called[0]


def test_check_health_returns_true_when_port_bound():
    from src.opencode_serve_manager import check_health
    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)
    with patch("src.opencode_serve_manager.socket.create_connection",
               return_value=fake_sock):
        result = check_health(port=4096, timeout=1.0)
    assert result is True


def test_check_health_returns_false_when_port_not_bound():
    from src.opencode_serve_manager import check_health
    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=OSError("refused")):
        result = check_health(port=4096, timeout=1.0)
    assert result is False


def test_check_health_returns_false_on_connection_error():
    from src.opencode_serve_manager import check_health
    with patch("src.opencode_serve_manager.socket.create_connection",
               side_effect=ConnectionRefusedError("no server")):
        result = check_health(port=4096, timeout=1.0)
    assert result is False


def test_session_model_payload_splits_provider():
    from src.opencode_serve_manager import session_model_payload
    assert session_model_payload("opencode/nemotron-3.5-lightning-free") == {
        "id": "nemotron-3.5-lightning-free", "providerID": "opencode",
    }
    assert session_model_payload("ollama/llama3.2") == {"id": "llama3.2", "providerID": "ollama"}


def test_session_model_payload_bare_and_empty():
    from src.opencode_serve_manager import session_model_payload
    assert session_model_payload("gemini-2.5-flash") == {"id": "gemini-2.5-flash"}
    assert session_model_payload("") is None
    assert session_model_payload(None) is None
    assert session_model_payload("  ") is None


def test_rotate_spawn_log_rolls_oversized_file(tmp_path):
    from src.opencode_serve_manager import _rotate_spawn_log
    log = tmp_path / "opencode-serve.log"
    log.write_bytes(b"x" * 101)
    (tmp_path / "opencode-serve.log.1").write_bytes(b"old1")
    (tmp_path / "opencode-serve.log.2").write_bytes(b"old2")
    _rotate_spawn_log(str(log), max_bytes=100)
    assert not log.exists()
    assert (tmp_path / "opencode-serve.log.1").read_bytes() == b"x" * 101
    assert (tmp_path / "opencode-serve.log.2").read_bytes() == b"old1"


def test_rotate_spawn_log_leaves_small_file(tmp_path):
    from src.opencode_serve_manager import _rotate_spawn_log
    log = tmp_path / "opencode-serve.log"
    log.write_bytes(b"tiny")
    _rotate_spawn_log(str(log), max_bytes=100)
    assert log.read_bytes() == b"tiny"
    _rotate_spawn_log(str(tmp_path / "missing.log"), max_bytes=100)  # no raise


def _fake_run_factory(tasklist_stdout="", tasklist_exc=None):
    """subprocess.run stub routing netstat/tasklist/taskkill; records calls."""
    calls = []

    def _run(cmd, **kwargs):
        calls.append((list(cmd), kwargs))
        if cmd[0] == "netstat":
            return FakeCompletedProcess(
                stdout="  TCP  127.0.0.1:4096  0.0.0.0:0  LISTENING  4242\n")
        if cmd[0] == "tasklist":
            if tasklist_exc is not None:
                raise tasklist_exc
            return FakeCompletedProcess(stdout=tasklist_stdout)
        return FakeCompletedProcess(stdout="")

    return _run, calls


def _taskkill_cmds(calls):
    return [cmd for cmd, _ in calls if cmd[0] == "taskkill"]


def test_kill_process_on_port_kills_opencode_owner():
    from src.opencode_serve_manager import _kill_process_on_port
    run, calls = _fake_run_factory(
        tasklist_stdout='"opencode.exe","4242","Console","1","12,000 K"\n')
    with patch("src.opencode_serve_manager.subprocess.run", side_effect=run):
        assert _kill_process_on_port("127.0.0.1", 4096) is True
    assert _taskkill_cmds(calls) == [["taskkill", "/F", "/PID", "4242"]]
    tasklist_cmd, tasklist_kw = next(c for c in calls if c[0][0] == "tasklist")
    assert tasklist_cmd == ["tasklist", "/FI", "PID eq 4242", "/FO", "CSV", "/NH"]
    assert tasklist_kw.get("timeout") == 5


def test_kill_process_on_port_skips_pid_mismatch():
    """E1-3: tasklist row whose PID column differs from the requested PID
    must not be trusted as identifying the port owner — no kill."""
    from src.opencode_serve_manager import _kill_process_on_port, _pid_image_name
    run, calls = _fake_run_factory(
        tasklist_stdout='"opencode.exe","9999","Console","1","12,000 K"\n')
    with patch("src.opencode_serve_manager.subprocess.run", side_effect=run):
        assert _pid_image_name("4242") is None
        assert _kill_process_on_port("127.0.0.1", 4096) is False
    assert _taskkill_cmds(calls) == []


def test_kill_process_on_port_skips_foreign_owner():
    from src.opencode_serve_manager import _kill_process_on_port
    run, calls = _fake_run_factory(
        tasklist_stdout='"python.exe","4242","Console","1","12,000 K"\n')
    with patch("src.opencode_serve_manager.subprocess.run", side_effect=run):
        assert _kill_process_on_port("127.0.0.1", 4096) is False
    assert _taskkill_cmds(calls) == []


def test_kill_process_on_port_skips_notopencode_owner():
    from src.opencode_serve_manager import _kill_process_on_port
    run, calls = _fake_run_factory(
        tasklist_stdout='"notopencode.exe","4242","Console","1","12,000 K"\n')
    with patch("src.opencode_serve_manager.subprocess.run", side_effect=run):
        assert _kill_process_on_port("127.0.0.1", 4096) is False
    assert _taskkill_cmds(calls) == []


def test_kill_process_on_port_skips_when_tasklist_empty_or_errors():
    from src.opencode_serve_manager import _kill_process_on_port
    for run, _calls in (
        _fake_run_factory(tasklist_stdout=""),
        _fake_run_factory(tasklist_exc=OSError("tasklist boom")),
        _fake_run_factory(tasklist_exc=Exception("timeout")),
    ):
        with patch("src.opencode_serve_manager.subprocess.run", side_effect=run):
            assert _kill_process_on_port("127.0.0.1", 4096) is False
        assert _taskkill_cmds(_calls) == []


def test_foreign_port_owner_reused_not_killed(tmp_path):
    """Foreign owner on 4096: ensure returns reuse outcome, never kills/spawns."""
    from src.opencode_serve_manager import ensure_opencode_serve_running
    fake_sock = MagicMock()
    fake_sock.__enter__ = MagicMock(return_value=fake_sock)
    fake_sock.__exit__ = MagicMock(return_value=False)
    run, calls = _fake_run_factory(
        tasklist_stdout='"python.exe","4242","Console","1","12,000 K"\n')
    with patch("src.opencode_serve_manager.socket.create_connection",
               return_value=fake_sock), \
         patch("src.opencode_serve_manager.shutil.which",
               return_value="C:/fake/opencode.exe"), \
         patch("src.opencode_serve_manager.subprocess.run", side_effect=run), \
         patch("src.opencode_serve_manager.subprocess.Popen") as popen:
        result = ensure_opencode_serve_running(
            url="http://127.0.0.1:4096",
            max_wait=1.0,
            spawn_log_path=str(tmp_path / "serve.log"),
        )
    assert result is True
    assert _taskkill_cmds(calls) == []
    popen.assert_not_called()
