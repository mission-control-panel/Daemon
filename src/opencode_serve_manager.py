"""Background lifecycle for `opencode serve`.

The daemon prefers the OpenCode HTTP API when available, but the API requires
a separate `opencode serve` process bound to port 4096. The TUI does not serve —
they are different processes. To make the API path "just work", the daemon
auto-spawns the server on startup if the port is not already bound.
"""
import base64
import csv
import os
import secrets
import shutil
import socket
import subprocess
import time
from typing import Optional
from urllib.parse import urlparse
import logging

from src.config import DEFAULT_SERVER_URL, config_get, session_get, session_set

logger = logging.getLogger(__name__)

_SERVE_PID: int | None = None
_SERVE_PASSWORD: str | None = None


def get_server_password() -> str:
    """Password for the spawned `opencode serve` (v2 requires Basic auth).

    Generated once per daemon run when nothing provides one, so the daemon's
    own workers can authenticate to the child it spawned. Falls back to the
    env var, the session store (set at spawn), and the configured
    `llm.server_password` secret (env / Credential Manager at load).
    """
    if _SERVE_PASSWORD:
        return _SERVE_PASSWORD
    env_pw = (os.environ.get("OPENCODE_SERVER_PASSWORD") or "").strip()
    if env_pw:
        return env_pw
    return (
        session_get("opencode_server_password", "")
        or (config_get("llm.server_password") or "")
    ).strip()


def server_auth_headers() -> dict:
    """Authorization header for opencode serve API calls ({} when unset)."""
    password = get_server_password()
    if not password:
        return {}
    token = base64.b64encode(f"opencode:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def _warn_if_unpinned(port: int) -> None:
    if not get_server_password():
        logger.warning(
            "[serve] reusing existing server on port %d without a pinned password; "
            "set OPENCODE_SERVER_PASSWORD to the password that server expects",
            port,
        )


def session_model_payload(model_id: str | None) -> dict | None:
    """Build the v2 create-session ``model`` object from a configured model id.

    Config format is ``provider/model`` (split on the first slash); a bare id
    without a provider is passed through as-is, empty means serve default.
    """
    full = (model_id or "").strip()
    if not full:
        return None
    if "/" in full:
        provider, mid = full.split("/", 1)
        if provider and mid:
            return {"id": mid, "providerID": provider}
    return {"id": full}

# Win32 creation flags — must be set so the child is detached and has no console
_DETACHED_PROCESS = 0x00000008
_CREATE_NO_WINDOW = 0x08000000

# Reasonable defaults; override via kwargs for tests
_DEFAULT_URL: str = DEFAULT_SERVER_URL
_DEFAULT_MAX_WAIT_SEC = 5.0
_DEFAULT_POLL_INTERVAL_SEC = 0.1
_DEFAULT_BIND_CHECK_TIMEOUT_SEC = 0.5
_DEFAULT_LOG_PATH = os.path.join(
    os.environ.get("TEMP", os.environ.get("TMP", "/tmp")),
    "opencode-serve.log",
)


def _parse_host_port(url: str) -> tuple[str, int]:
    """Extract (host, port) from a URL like http://127.0.0.1:4096/."""
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 4096
    return host, port


def _is_port_bound(host: str, port: int, timeout: float) -> bool:
    """Return True if a TCP connect to (host, port) succeeds within timeout."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _pid_image_name(pid: str) -> Optional[str]:
    """Image name for pid via tasklist CSV, or None on any failure. Never raises."""
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        )
    except Exception as e:
        logger.debug("[serve] tasklist for PID %s failed: %s", pid, e)
        return None
    stdout = (result.stdout or "").strip()
    if not stdout:
        return None
    try:
        row = next(csv.reader([stdout.splitlines()[0]]))
    except Exception:
        return None
    if not row or len(row) < 2 or row[1].strip() != str(pid).strip():
        return None
    return row[0].strip()


def _kill_process_on_port(host: str, port: int) -> bool:
    """Kill the opencode process listening on host:port (netstat + tasklist + taskkill).

    Only a PID whose image name is exactly "opencode"/"opencode.exe"
    (case-insensitive) is killed; any doubt (foreign image, tasklist
    failure/parse failure) warns and leaves the process alone — caller
    reuses the still-bound server.
    Returns True if at least one process was killed, False otherwise.
    Never raises.
    """
    try:
        result = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True, text=True, timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        )
        listen_str = f"{host}:{port}"
        killed = False
        for line in result.stdout.splitlines():
            if listen_str in line and "LISTENING" in line:
                parts = line.split()
                pid = parts[-1]
                image = _pid_image_name(pid)
                if not image or image.lower() not in {"opencode.exe", "opencode"}:
                    logger.warning(
                        "[serve] port %d owner PID %s (%s) not positively identified "
                        "as opencode; not killing it, reusing existing server",
                        port, pid, image or "unknown image",
                    )
                    continue
                subprocess.run(
                    ["taskkill", "/F", "/PID", pid],
                    capture_output=True, timeout=5,
                    creationflags=_CREATE_NO_WINDOW,
                )
                logger.debug("[serve] killed PID %s on port %d", pid, port)
                killed = True
        return killed
    except Exception as e:
        logger.debug("[serve] _kill_process_on_port failed: %s", e)
        return False


_SPAWN_LOG_MAX_BYTES = 5_000_000


def _rotate_spawn_log(path: str, max_bytes: int = _SPAWN_LOG_MAX_BYTES) -> None:
    """Roll the serve stdout log at spawn when oversized (keep 2 backups).

    Runs before the new handle opens and after any previous serve process
    was killed, so rename never fights a live writer; failures are logged
    at debug and spawning proceeds with the existing file.
    """
    try:
        if os.path.getsize(path) <= max_bytes:
            return
        for src, dst in ((path + ".1", path + ".2"), (path, path + ".1")):
            try:
                os.replace(src, dst)
            except FileNotFoundError:
                pass
            except OSError as e:
                logger.debug("[serve] spawn log rotation step failed (%s -> %s): %s", src, dst, e)
    except OSError as e:
        logger.debug("[serve] spawn log rotation skipped: %s", e)


def ensure_opencode_serve_running(
    url: str = _DEFAULT_URL,
    max_wait: float = _DEFAULT_MAX_WAIT_SEC,
    spawn_log_path: Optional[str] = None,
    api_key: str = "",
    which=None,
    popen=None,
) -> bool:
    """Ensure `opencode serve --port <port>` is running with a FRESH server.

    If the port is already bound, kills the existing process and spawns a new
    server so that updated configs (SKILL.md, opencode.json) are always loaded.

    Returns True if the port is bound after the attempt. Returns False if the
    server could not be started (binary not on PATH, spawn failed, or it never
    bound within `max_wait`).

    Never raises. Designed to be called at daemon startup.
    """
    spawn_log_path = spawn_log_path or _DEFAULT_LOG_PATH
    if which is None:
        which = shutil.which
    if popen is None:
        popen = subprocess.Popen

    host, port = _parse_host_port(url)

    # If something is already bound, kill it so we can spawn a fresh server
    if _is_port_bound(host, port, _DEFAULT_BIND_CHECK_TIMEOUT_SEC):
        bin_path = which("opencode")
        if bin_path:
            logger.debug("[serve] port %d already bound; killing to respawn fresh", port)
            # _kill_process_on_port only kills a positively identified opencode
            # owner; on False (foreign/unidentified) the port stays bound and
            # the check below takes the reuse path.
            if _kill_process_on_port(host, port):
                time.sleep(0.5)
            if _is_port_bound(host, port, _DEFAULT_BIND_CHECK_TIMEOUT_SEC):
                logger.debug("[serve] port %d still bound; reusing existing", port)
                _warn_if_unpinned(port)
                return True
        else:
            logger.debug("[serve] port %d already bound; opencode not on PATH, reusing", port)
            _warn_if_unpinned(port)
            return True

    # Port is free; try to find opencode on PATH
    bin_path = which("opencode")
    if not bin_path:
        logger.debug("[serve] opencode not on PATH; skipping auto-spawn (port %d)", port)
        return False

    # Make sure the log directory exists
    log_dir = os.path.dirname(spawn_log_path)
    if log_dir:
        try:
            os.makedirs(log_dir, exist_ok=True)
        except OSError as e:
            logger.debug("[serve] could not create log dir %s: %s", log_dir, e)
            return False

    logger.debug("[serve] spawning %s serve --port %s", bin_path, port)
    try:
        env = os.environ.copy()
        if api_key:
            env["OPENCODE_API_KEY"] = api_key
            env["GEMINI_API_KEY"] = api_key  # Some providers fallback to this
        # v2 serve requires Basic auth; pin a password we also know so the
        # daemon's workers can call /api/* instead of failing with 401.
        global _SERVE_PASSWORD
        _SERVE_PASSWORD = (
            (env.get("OPENCODE_SERVER_PASSWORD") or "").strip()
            or (config_get("llm.server_password") or "").strip()
            or secrets.token_urlsafe(24)
        )
        env["OPENCODE_SERVER_PASSWORD"] = _SERVE_PASSWORD
        session_set("opencode_server_password", _SERVE_PASSWORD)
        _rotate_spawn_log(spawn_log_path)
        log_file = open(spawn_log_path, "ab", buffering=0)
        # Spawn from the app/bundle root so opencode discovers
        # .opencode/opencode.json (daemon_fsm MCP) and skills even when a
        # packaged exe is launched from a shortcut with a foreign cwd.
        import sys
        from pathlib import Path as _Path
        _root = _Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) \
            else _Path(__file__).parent.parent
        _extra = {}
        if (_root / ".opencode" / "opencode.json").exists():
            _extra["cwd"] = str(_root)
        proc = popen(
            [bin_path, "serve", "--port", str(port), "--print-logs", "--log-level", "debug"],
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=log_file,
            env=env,
            creationflags=_CREATE_NO_WINDOW,
            close_fds=True,
            start_new_session=True,
            **_extra,
        )
    except OSError as e:
        logger.debug("[serve] spawn failed: %s", e)
        return False

    global _SERVE_PID
    _SERVE_PID = proc.pid

    # Wait up to max_wait for the server to bind
    deadline = time.monotonic() + max_wait
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            logger.debug("[serve] child exited early with code %s", proc.returncode)
            return False
        if _is_port_bound(host, port, _DEFAULT_BIND_CHECK_TIMEOUT_SEC):
            logger.debug("[serve] bound to %s:%s (pid %s)", host, port, proc.pid)
            return True
        time.sleep(_DEFAULT_POLL_INTERVAL_SEC)

    logger.debug("[serve] did not bind within %ss; giving up", max_wait)
    return False


def stop_opencode_serve() -> None:
    """Kill the tracked opencode serve process if it was spawned by us."""
    global _SERVE_PID
    if _SERVE_PID is None:
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/PID", str(_SERVE_PID)],
            capture_output=True, timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        )
        logger.info("Killed opencode serve (PID %d)", _SERVE_PID)
    except Exception as e:
        logger.debug("stop_opencode_serve failed: %s", e)
    finally:
        _SERVE_PID = None


def check_health(port: int = 4096, timeout: float = 1.0) -> bool:
    """Return True if the opencode serve port is accepting TCP connections.

    Uses socket.create_connection (same as _is_port_bound) to check whether
    the server process is alive. Returns False on any connection failure.
    Never raises.
    """
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False
