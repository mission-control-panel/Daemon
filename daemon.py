import sys
import os
import time
import atexit
import faulthandler
import argparse
import logging
import traceback
import socket
from pathlib import Path
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer
from src.constants import STORAGE_DIR, DEBUG, MAX_RESPONSE_CHARS
from src.config import DEFAULT_SERVER_URL

def _resolve_skill_path(pet_id: str) -> Path:
    """Resolve the SKILL.md path for a given pet_id, falling back to kenny if not found."""
    project_root = Path(__file__).parent
    skill_dir = project_root / ".opencode" / "skills" / pet_id
    if not skill_dir.exists():
        skill_dir = project_root / ".opencode" / "skills" / "kenny"
    return skill_dir / "SKILL.md"

logger = logging.getLogger("daemon")

_CRASH_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crash_dump.log")
_crash_fh = open(_CRASH_LOG, "wb", buffering=0)
faulthandler.enable(file=_crash_fh, all_threads=True)

_original_excepthook = sys.excepthook
def _crash_hook(exc_type, exc_value, exc_tb):
    # Best-effort flush if a PetWindow already exists. Pure-Python store
    # saves only (no Qt calls — unsafe from a crash hook). The pet's own
    # hook flushes the coalescer before chaining here, and atexit
    # _emergency_flush re-runs on unwind; this covers the gap where the
    # Qt loop survives a slot exception (no unwind/atexit yet).
    try:
        _emergency_flush(globals().get("_active_pet_window_ref"))
    except Exception:
        pass
    with open(_CRASH_LOG, "a") as f:
        f.write(f"\n=== UNHANDLED EXCEPTION: {exc_type.__name__} ===\n")
        f.write(f"Message: {exc_value}\n")
        traceback.print_tb(exc_tb, file=f)
        f.write("\n")
    _original_excepthook(exc_type, exc_value, exc_tb)
sys.excepthook = _crash_hook

# Track the active PetWindow reference for atexit emergency flush
_active_pet_window_ref = None


def _probe_ollama_health() -> None:
    """Probe the local Ollama server and record availability in the session store.

    Uses a strict 200ms timeout — this is a port-reachability check only, not inference.
    The result is written to session_get("ollama_available") and read by PetWindow.__init__.
    This function never writes to daemon_config.json.
    """
    import requests as _req
    from src.config import session_set
    try:
        r = _req.get("http://127.0.0.1:11434/api/tags", timeout=0.2)
        session_set("ollama_available", r.ok)
    except Exception:
        session_set("ollama_available", False)


def _emergency_flush(window: "PetWindow | None" = None) -> None:
    """Emergency data flush for atexit — last-resort save on abnormal exit.

    Tries to flush WriteCoalescer and save Memory/History. Silent on any
    failure since the interpreter may be partially torn down.
    """
    if window is None:
        return
    try:
        if hasattr(window, '_write_coalescer'):
            window._write_coalescer.flush()
    except Exception:
        pass
    try:
        if hasattr(window, '_memory'):
            window._memory.save()
    except Exception:
        pass
    try:
        if hasattr(window, '_history'):
            window._history.save()
    except Exception:
        pass
    try:
        # Unconditional (not just coalescer-dirty): atexit/crash must not
        # lose diary entries added without a dirty mark.
        if hasattr(window, '_diary_store'):
            window._diary_store.save()
    except Exception:
        pass
    try:
        if hasattr(window, '_close_opencode_session'):
            window._close_opencode_session()
    except Exception:
        pass


def _save_window_on_exit(window: "PetWindow | None") -> None:
    """Best-effort brain/history/diary save for daemon.py's finally path.

    Runs whether app.exec() returned or raised; never raises, so it can
    sit in a finally without masking the original exception.
    """
    if window is None:
        return
    try:
        window._log_data_state("Shutdown")
    except Exception:
        logger.warning("Shutdown data-state log failed", exc_info=True)
    for attr in ("_history", "_memory", "_diary_store"):
        store = getattr(window, attr, None)
        if store is None:
            continue
        try:
            if store.save() is False:
                logger.warning("Shutdown %s save returned False", attr)
        except Exception:
            logger.warning("Shutdown %s save failed", attr, exc_info=True)


def _ensure_ffmpeg_on_path():
    """Add an installed WinGet FFmpeg bin directory to PATH if present."""
    ffmpeg_dir = os.path.join(
        os.environ.get("LOCALAPPDATA", ""),
        "Microsoft", "WinGet", "Packages",
    )
    if os.path.isdir(ffmpeg_dir):
        for entry in os.listdir(ffmpeg_dir):
            if entry.lower().startswith("gyan.ffmpeg"):
                package_dir = os.path.join(ffmpeg_dir, entry)
                for root, _dirs, files in os.walk(package_dir):
                    if "ffmpeg.exe" in (name.lower() for name in files):
                        if root not in os.environ.get("PATH", ""):
                            os.environ["PATH"] = root + os.pathsep + os.environ.get("PATH", "")
                        return


def _lock_path(pet_id: str) -> Path:
    return STORAGE_DIR / f".daemon_{pet_id}.lock"

def _acquire_lock(pet_id: str) -> bool:
    lock = _lock_path(pet_id)
    if lock.exists():
        try:
            pid = int(lock.read_text().strip())
            import ctypes
            PROCESS_QUERY_LIMITED_INFO = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFO, False, pid)
            if handle:
                is_stale = False
                try:
                    from ctypes import wintypes
                    buf = ctypes.create_unicode_buffer(1024)
                    size = wintypes.DWORD(1024)
                    if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                        exe_name = os.path.basename(buf.value).lower()
                        if not any(x in exe_name for x in ("python", "py", "daemon")):
                            is_stale = True
                except Exception:
                    pass
                ctypes.windll.kernel32.CloseHandle(handle)
                if not is_stale:
                    return False
        except Exception:
            pass
    lock.write_text(str(os.getpid()))
    return True


def _release_lock(pet_id: str) -> None:
    lock = _lock_path(pet_id)
    try:
        lock.unlink(missing_ok=True)
    except Exception:
        pass


def _rotate_crash_dump(crash_log: str | os.PathLike) -> None:
    """Rotate crash_dump.log if it exceeds 1 MB on boot."""
    try:
        if os.path.getsize(crash_log) > 1024 * 1024:
            bak = str(crash_log) + ".bak"
            if os.path.exists(bak):
                os.remove(bak)
            os.rename(crash_log, bak)
    except FileNotFoundError:
        pass  # no crash dump to rotate
    except Exception:
        logger.exception("Failed to rotate crash_dump.log")


def main() -> None:
    _ensure_ffmpeg_on_path()
    _rotate_crash_dump(_CRASH_LOG)
    from src.config import config_file_path, load_config, flatten_config
    import src.constants as constants

    config_was_fresh = not config_file_path().exists()
    cfg = load_config(validate=False)
    from src.config import validate_config, MissingConfigurationError
    config_needs_setup = False
    try:
        validate_config(cfg)
    except MissingConfigurationError as e:
        config_needs_setup = True
        logger.warning("Configuration incomplete; pet will start and open Connectivity settings: %s", e)
    flat_cfg = flatten_config(cfg)
    storage_keys = {"MEMORY_PATH", "HISTORY_PATH", "DIARY_PATH", "STATE_PATH",
                    "RESPONSE_CACHE_PATH", "THOUGHTS_LOG_PATH",
                    "CONFIG_PATH"}
    project_root = os.path.abspath(os.path.dirname(__file__))
    for key, val in flat_cfg.items():
        if hasattr(constants, key):
            # Resolve relative storage paths against project root
            if key in storage_keys and isinstance(val, str) and not os.path.isabs(val):
                val = os.path.normpath(os.path.join(project_root, val))
            setattr(constants, key, val)

    # ── Ollama availability probe (session-only, does not write to disk) ─────
    _probe_ollama_health()

    from src.observability import init_observability
    init_observability()

    parser = argparse.ArgumentParser(description="Daemon Desktop Pet")
    parser.add_argument("--debug", action="store_true", help="Run the application with DEBUG logging")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose DEBUG logging")
    parser.add_argument("--no-opencode", action="store_true", help="Disable opencode integration")
    parser.add_argument("--pet-id", type=str, default=None, help="Pet persona ID (default: kenny)")
    args = parser.parse_args()

    pet_id = args.pet_id or cfg["pet"]["id"]
    constants.CURRENT_PET_ID = pet_id

    if not _acquire_lock(pet_id):
        print("Daemon is already running. Exiting.", file=sys.stderr)
        sys.exit(1)

    from src.logging_setup import setup_logging
    log_config = cfg.get("logging", {})
    setup_logging(
        debug=args.debug or args.verbose,
        log_dir=log_config.get("dir", "logs"),
        json_output=log_config.get("json", False),
        max_bytes=log_config.get("max_bytes", 10 * 1024 * 1024),
        backup_count=log_config.get("backup_count", 5),
        config_overrides=log_config.get("levels"),
        settings_path=log_config.get("settings_path", "data/log_settings.json"),
    )



    logger.info("=== DAEMON STARTUP (PID %d) ===", os.getpid())
    logger.info(
        "Observability (local only): Metrics=http://127.0.0.1:4097/metrics | "
        "Health=http://127.0.0.1:4097/health | Logs=logs/"
    )
    model_id = cfg.get("llm", {}).get("model_id", "Unknown")
    logger.info("Using LLM Model ID: %s", model_id)
    logger.info("Crash instrumentation active: crash_dump.log = %s", _CRASH_LOG)
    import time
    _boot_marks = {}  # Track boot stage timings
    _boot_marks["config"] = time.monotonic()

    # Generate codebase map for Kenny's self-awareness (runs at startup)
    try:
        from scripts.generate_ast_map import generate_codebase_map
        project_root = os.path.abspath(os.path.dirname(__file__))
        src_dir = os.path.join(project_root, "src")
        map_path = os.path.join(project_root, "data", "codebase_map.json")
        generate_codebase_map(src_dir, map_path)
    except Exception as e:
        logger.warning("Failed to generate codebase map: %s", e)

    # ── Plugin loading ───────────────────────────────────────────────────
    from src.plugin_registry import PluginRegistry
    from src.plugin_manager import PluginManager
    from src.animator import apply_plugin_profiles

    plugin_registry = PluginRegistry()
    plugin_manager = PluginManager(plugin_registry)
    plugin_manager.discover()
    plugin_manager.load_all()
    apply_plugin_profiles(plugin_registry)

    # Merge plugin-contributed brain fields into loaded schema.
    # load_brain_schema() returns {"fields": {tier: {field: spec}}, "tier_order": [...]},
    # so plugin fields go into a tier (identity fallback, as in load_brain_schema),
    # then the flat view / defaults are rebuilt from the tiered fields.
    from src.brain_schema import load_brain_schema
    _loaded_schema = load_brain_schema()
    _plugin_fields = plugin_registry.get_brain_fields()
    # A plugin field overriding a built-in must not leave the original in
    # another tier: the flat rebuild below iterates tiers in order, so a
    # leftover later-tier spec would silently win over the plugin's.
    for _tier_specs in _loaded_schema["fields"].values():
        for _fname in _plugin_fields:
            _tier_specs.pop(_fname, None)
    _loaded_schema["fields"]["identity"].update(_plugin_fields)
    # Patch module-level schema so apply_brain_update sees new fields
    import src.brain_schema as _bs
    _bs.BRAIN_SCHEMA = _loaded_schema["fields"]
    _bs._FLAT_BRAIN_SCHEMA = {
        field: spec
        for tier_specs in _bs.BRAIN_SCHEMA.values()
        for field, spec in tier_specs.items()
    }
    _bs.DEFAULT_BRAIN = {k: v["default"] for k, v in _bs._FLAT_BRAIN_SCHEMA.items()}

    logger.info("Loaded %d plugin(s)", len(plugin_manager.loaded_plugins))

    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            PHANDLER_ROUTINE = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

            @PHANDLER_ROUTINE
            def console_ctrl_handler(ctrl_type):
                logger.warning("Console control signal received: %d (0=CTRL_C, 1=CTRL_BREAK, 2=CTRL_CLOSE, 5=CTRL_LOGOFF, 6=CTRL_SHUTDOWN)", ctrl_type)
                return True

            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleCtrlHandler(console_ctrl_handler, True)
            logger.info("Windows console control handler installed")
        except Exception as e:
            logger.warning("Failed to install console control handler: %s", e)

    from src.opencode_serve_manager import ensure_opencode_serve_running, stop_opencode_serve
    opencode_server_url = cfg.get("llm", {}).get("server_url") or DEFAULT_SERVER_URL
    opencode_api_key = cfg.get("llm", {}).get("api_key", "")
    if not args.no_opencode and not config_needs_setup:
        # opencode serve is intentionally spawned AFTER the in-process MCP
        # server (port 4097) is up (see readiness gate below), so opencode
        # discovers the daemon_fsm MCP server on first boot. Spawning it here
        # first and then respawning it caused a connection-reset storm on any
        # in-flight sessions (e.g. EventStreamWorker) — see commit history.
        # It is started whenever opencode integration is enabled, not only
        # when opencode is the primary engine: it is also required as the
        # ollama->opencode fallback and for runtime provider switching.
        logger.debug("opencode serve will start after MCP server (port 4097) is ready")
    # Also register atexit to clean up opencode serve on crash or abnormal exit
    atexit.register(stop_opencode_serve)

    from src.persistence import load_state, save_state
    from src.ui.pet_window import PetWindow
    import time

    state = load_state()
    start_time = time.monotonic()

    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    window = PetWindow(
        opencode_enabled=not args.no_opencode,
        skill_ready=True,
        initial_state=state,
        pet_id=pet_id,
        plugin_registry=plugin_registry,
    )
    _boot_marks["petwindow"] = time.monotonic()
    if config_needs_setup:
        QTimer.singleShot(0, window._open_settings)
    else:
        from src.ui.onboarding_wizard import should_show_onboarding

        if should_show_onboarding(config_was_fresh):
            QTimer.singleShot(0, window._open_onboarding)

    # ── MCP readiness gate ────────────────────────────────────────────────
    # Wait for the in-process MCP server (port 4097) to start listening, then
    # spawn opencode serve ONCE so it discovers the daemon_fsm MCP server on
    # first boot. Spawning earlier and respawning here caused a connection-reset
    # storm (EventStreamWorker HTTP 10054) — a single spawn avoids that.
    if not args.no_opencode:
        _mcp_ready = False
        _mcp_deadline = time.monotonic() + 10.0
        while time.monotonic() < _mcp_deadline:
            try:
                with socket.create_connection(("127.0.0.1", 4097), timeout=0.5):
                    _mcp_ready = True
                    break
            except OSError:
                pass
        if ensure_opencode_serve_running(url=opencode_server_url, api_key=opencode_api_key):
            logger.debug("opencode serve ready at %s (MCP server ready=%s)", opencode_server_url, _mcp_ready)
        elif _mcp_ready:
            logger.warning("opencode serve unavailable; daemon_fsm tools will not be exposed")
        else:
            logger.info("opencode serve not available; CLI fallback will be used")

    # Log boot timing summary
    boot_start = _boot_marks["config"]
    logger.info(
        "Boot timing: config=%.2fs opencode=%ds petwin=%.2fs total=%.1fs",
        _boot_marks.get("opencode", boot_start) - boot_start,
        int(_boot_marks.get("opencode", 0) > 0),
        _boot_marks["petwindow"] - _boot_marks.get("opencode", boot_start),
        _boot_marks["petwindow"] - boot_start,
    )

    # Register atexit handler for emergency data flush on abnormal exit
    global _active_pet_window_ref
    _active_pet_window_ref = window
    atexit.register(_emergency_flush, window)

    try:
        exit_code = app.exec()
    finally:
        # Save on all exit paths (incl. app.exec() raising) — previously
        # these sat after the try/finally and were skipped on raise.
        _save_window_on_exit(window)
        _release_lock(pet_id)

    elapsed = int(time.monotonic() - start_time)

    stop_opencode_serve()

    save_state({
        "mood": window.mood_score,
        "interactions": window.interaction_count,
        "runtime_seconds": state.get("runtime_seconds", 0) + elapsed,
        "skill_greeted": True,
        "first_run_done": True,
    })

    sys.exit(exit_code)
if __name__ == "__main__":
    main()
