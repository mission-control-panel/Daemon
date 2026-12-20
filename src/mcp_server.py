import json
import logging
import os
import re
import time
import ctypes
import warnings
from typing import Literal
from PyQt6.QtCore import QThread

from src.system.process_manager import list_processes, kill_process
from src.system.window_manager import list_windows, manage_window
from src.system.audio import set_volume, mute_audio
from src.system.power import power_action
from src.system.file_io import write_file, copy_file, delete_file
from src.system.registry import read_registry, write_registry
from src.system.keyboard import key_combo
from src.system.mouse import mouse_scroll, mouse_drag

try:
    from pydantic_settings.exceptions import IncompleteFieldDefinitionWarning
except ImportError:
    IncompleteFieldDefinitionWarning = None

from mcp.server.mcpserver import MCPServer as _MCPServerSDK
from functools import wraps

from src.utils.security import get_safe_data_path
logger = logging.getLogger(__name__)


def _log_tool_call(func):
    """Debug-log every MCP tool invocation with its tool name.

    Applied to all ``_handle_*`` tool implementations via the auto-instrumentation
    loop below so tool calls are identifiable in the logs without per-tool boilerplate.
    """
    tool_name = func.__name__
    if tool_name.startswith("_handle_"):
        tool_name = tool_name[len("_handle_"):]

    @wraps(func)
    def wrapper(*args, **kwargs):
        logger.debug("[MCP] Tool called: %s", tool_name)
        started = time.monotonic()
        try:
            result = func(*args, **kwargs)
            allowed = not (isinstance(result, dict) and result.get("error"))
            return result
        except Exception:
            allowed = True
            raise
        finally:
            try:
                from src.observability import record_mcp_tool_call
                record_mcp_tool_call(
                    tool_name, time.monotonic() - started, allowed,
                )
            except Exception:
                logger.debug("[MCP] metrics unavailable", exc_info=True)
    return wrapper


_PROJECT_ROOT = None
def _get_project_root():
    global _PROJECT_ROOT
    if _PROJECT_ROOT is None:
        from pathlib import Path
        _PROJECT_ROOT = Path(__file__).parent.parent.resolve()
    return _PROJECT_ROOT

PROJECT_ROOT = _get_project_root()

ALLOWED_READ_EXTENSIONS = {".py", ".md", ".json", ".ps1", ".txt", ".log", ".yaml", ".yml"}
MAX_READ_LINES = 500
_FILE_CACHE = {}
_FILE_CACHE_TTL = 10  # seconds
_FILE_CACHE_MAX_ENTRIES = 50
_CACHE_TIMESTAMPS = {}


def _evict_stale_file_cache() -> None:
    now = time.time()
    stale = [k for k, ts in _CACHE_TIMESTAMPS.items() if now - ts > _FILE_CACHE_TTL]
    for k in stale:
        _FILE_CACHE.pop(k, None)
        _CACHE_TIMESTAMPS.pop(k, None)
    if len(_FILE_CACHE) > _FILE_CACHE_MAX_ENTRIES:
        oldest = sorted(_CACHE_TIMESTAMPS, key=_CACHE_TIMESTAMPS.get)
        for k in oldest[:len(_FILE_CACHE) - _FILE_CACHE_MAX_ENTRIES]:
            _FILE_CACHE.pop(k, None)
            _CACHE_TIMESTAMPS.pop(k, None)
def _validate_mcp_path(relative_path: str, root: str = PROJECT_ROOT) -> str:
    from pathlib import Path
    abs_root = os.path.normpath(os.path.abspath(root))
    normed = os.path.normpath(os.path.join(abs_root, relative_path))
    resolved_root = os.path.normcase(str(Path(abs_root).resolve()))
    resolved = os.path.normcase(str(Path(normed).resolve()))
    try:
        within = os.path.commonpath([resolved, resolved_root]) == resolved_root
    except ValueError:
        within = False
    if not within:
        raise ValueError(f"Path traversal blocked: {relative_path}")
    return normed
def _validate_read_extension(file_path: str) -> bool:
    _, ext = os.path.splitext(file_path)
    return ext.lower() in ALLOWED_READ_EXTENSIONS

# Never serve these by name, even with allow_dangerous: live config may
# hold secrets on source-layout installs, and the brain file (template
# data/daemon_brain_{pet_id}.json, {pet_id} substituted at boot) holds
# memory+history+diary. Prefix covers daemon_brain_kenny.json and the
# literal-{pet_id} variant; diary uses that same brain path.
_DENIED_READ_NAMES = frozenset({"daemon_config.json"})
_DENIED_READ_PREFIXES = ("daemon_brain",)

def _is_denied_read_name(file_path: str) -> bool:
    base = os.path.basename(str(file_path).replace("\\", "/")).lower()
    return base in _DENIED_READ_NAMES or base.startswith(_DENIED_READ_PREFIXES)

# FSM actions (state machine for pet animations)
FSM_ACTIONS = frozenset({
    "idle", "wander", "hyper", "celebrate", "devastated", "fall", "chase"
})

EXPRESSION_ACTIONS = frozenset({
    "float", "jump", "grow", "shrink", "pulse", "glitch", "rainbow",
    "flip", "teleport", "wave", "wobble", "dash", "melt", "inflate",
    "nod", "headshake", "tremble", "strut", "flail", "vanish",
    "shake", "bounce", "spin", "look_away",
    "power_up", "dance", "stretch", "laugh",
})

VALID_ACTIONS = FSM_ACTIONS | EXPRESSION_ACTIONS
# Consent mapping for intrusive tools
CONSENT_TOOL_MAP = {
    # Safe tools (no consent needed)
    "list_processes": None,
    "list_windows": None,
    "read_registry": None,

    # Elevated tools (allow_elevated)
    "change_visual_state": "allow_elevated",
    "trigger_pet_animation": "allow_elevated",
    "send_system_toast": "allow_elevated",
    "set_reminder": "allow_elevated",
    "set_log_level": "allow_elevated",
    "move_mouse": "allow_elevated",
    "vision_click_coordinate": "allow_elevated",
    "browser_navigation": "allow_elevated",
    "uia_interact_element": "allow_elevated",
    "execute_os_action": "allow_elevated",
    "set_volume": "allow_elevated",
    "mute_audio": "allow_elevated",
    "mouse_scroll": "allow_elevated",
    "mouse_drag": "allow_elevated",
    "write_file": "allow_elevated",
    "copy_file": "allow_elevated",

    # Dangerous tools (allow_dangerous)
    "read_clipboard": "allow_dangerous",
    "capture_blackmail_evidence": "allow_dangerous",
    "vision_capture_screen": "allow_dangerous",
    "simulate_keystroke": "allow_dangerous",
    "kill_process": "allow_dangerous",
    "manage_window": "allow_dangerous",
    "power_action": "allow_dangerous",
    "delete_file": "allow_dangerous",
    "write_registry": "allow_dangerous",
    "key_combo": "allow_dangerous",
    "get_memory": "allow_dangerous",
    "query_memory": "allow_dangerous",
    "get_diary": "allow_dangerous",
    "read_file": "allow_dangerous",
    "get_browser_context": "allow_dangerous",
}
FEATURE_TOOL_MAP = {
    "change_visual_state": "pet_interaction",
    "trigger_pet_animation": "pet_interaction",
    "read_clipboard": "desktop_interaction",
    "capture_blackmail_evidence": "desktop_interaction",
    "get_screen_context": "desktop_interaction",
    "get_browser_context": "desktop_interaction",
    "uia_get_window_tree": "desktop_interaction",
    "uia_interact_element": "desktop_interaction",
    "vision_capture_screen": "desktop_interaction",
    "vision_click_coordinate": "desktop_interaction",
    "query_semantic_memory": "memory_sync",
}
class MCPServerThread(QThread):
    """QThread wrapper for MCPServer SSE server."""
    def __init__(self, memory=None, diary_store=None, history=None, config=None,
                 fsm_bridge=None, action_layer=None, features=None, rag_retriever=None,
                 activity_provider=None):
        super().__init__()
        self._activity_provider = activity_provider
        self._memory = memory
        self._diary_store = diary_store
        self._history = history
        self._config = config
        self._fsm_bridge = fsm_bridge
        self._action_layer = action_layer
        self._features = features or {}
        self._rag_retriever = rag_retriever
        self._server = None
        self._uvicorn_server = None
        self._stop_event = False
        logger.info("MCPServerThread initialized")

    def run(self):
        """Start the MCPServer SSE server."""
        logger.info("Starting MCPServer SSE server thread")
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except ImportError:
            logger.debug("pythoncom not available, continuing without CoInitialize")

        host, port = _resolve_bind()
        app = _create_fastmcp_app(self, host=host, port=port)
        self._server = app
        import uvicorn
        # log_config=None: windowed exe has sys.stdout=None; uvicorn's default
        # dictConfig (ext://sys.stdout) raises ValueError there. Daemon owns logging.
        asgi = app.combined_app() if hasattr(app, "combined_app") else app.sse_app()
        config = uvicorn.Config(
            asgi, host=host, port=port, log_level="error", log_config=None
        )
        self._uvicorn_server = uvicorn.Server(config)
        try:
            logger.info("Starting MCP server on %s:%d (streamable-http + sse)", host, port)
            self._uvicorn_server.run()
        except Exception as e:
            logger.error("MCPServer SSE server error: %s", e)
            raise
        finally:
            try:
                import pythoncom
                pythoncom.CoUninitialize()
            except (AttributeError, ImportError):
                pass

    def stop(self):
        """Stop the MCPServer SSE server."""
        logger.info("Stopping MCPServer SSE server")
        server = getattr(self, "_uvicorn_server", None)
        if server is not None:
            server.should_exit = True
        self._server = None
        self._stop_event = True


def _resolve_bind() -> tuple[str, int]:
    """Configured MCP bind (host, port) with loopback defaults.

    Previously both bind sites hardcoded 127.0.0.1:4097 while the client
    and config honored mcp.host/mcp.port — changing the port in config
    silently broke discovery (audit 25).
    """
    from src.config import config_get
    host = str(config_get("mcp.host") or "127.0.0.1")
    try:
        port = int(config_get("mcp.port") or 4097)
    except (TypeError, ValueError):
        port = 4097
    return host, port


def _create_fastmcp_app(server_thread, host: str = "127.0.0.1", port: int = 4097):
    """Create the MCPServer app with all tools registered."""
    with warnings.catch_warnings():
        if IncompleteFieldDefinitionWarning is not None:
            warnings.simplefilter("ignore", IncompleteFieldDefinitionWarning)
        app = _MCPServerSDK("DaemonMCP")

    # DNS-rebinding guard: a web page whose domain resolves to 127.0.0.1
    # would otherwise reach these tools same-origin from the browser.
    # Browsers always send Host; reject any non-loopback Host header.
    # Pure ASGI (not BaseHTTPMiddleware): BaseHTTPMiddleware breaks the
    # streamable-http session manager's task-group/lifespan context.
    def _host_allowed(host_hdr: bytes) -> bool:
        name = host_hdr.decode("latin-1", "ignore").strip().lower()
        if name.startswith("["):
            name = name[1:].split("]", 1)[0]
        else:
            name = name.split(":", 1)[0]
        return name in {"127.0.0.1", "localhost", "::1", "testserver"}

    class _HostGuardASGI:
        def __init__(self, inner):
            self.inner = inner
            # Preserve Starlette app attributes used by tests/introspection.
            self.routes = getattr(inner, "routes", None)
            self.router = getattr(inner, "router", None)

        async def __call__(self, scope, receive, send):
            if scope.get("type") in ("http", "websocket"):
                host_hdr = b""
                for key, value in scope.get("headers", []):
                    if key.lower() == b"host":
                        host_hdr = value
                        break
                if host_hdr and not _host_allowed(host_hdr):
                    if scope.get("type") == "http":
                        await send({"type": "http.response.start", "status": 403,
                                    "headers": [(b"content-type", b"text/plain")]})
                        await send({"type": "http.response.body", "body": b"Forbidden host"})
                    return
            await self.inner(scope, receive, send)

    def _apply_host_guard(asgi_app):
        if isinstance(asgi_app, _HostGuardASGI):
            return asgi_app
        return _HostGuardASGI(asgi_app)

    _orig_sse_app = app.sse_app
    _orig_streamable_http_app = app.streamable_http_app

    def _guarded_sse_app():
        return _apply_host_guard(_orig_sse_app())

    def _guarded_streamable_http_app():
        return _apply_host_guard(_orig_streamable_http_app())

    def _combined_app():
        """Expose both transports: modern streamable-http (/mcp) and legacy SSE (/sse).

        OpenCode v2 remote MCP uses streamable-http; the in-process daemon
        client historically used SSE. Serving both keeps old clients working
        while making the server discoverable to OpenCode.
        """
        http_app = _orig_streamable_http_app()
        sse_app = _orig_sse_app()
        seen = {getattr(r, "path", None) for r in http_app.routes}
        for route in sse_app.routes:
            if getattr(route, "path", None) not in seen:
                http_app.routes.append(route)
                seen.add(getattr(route, "path", None))
        return _apply_host_guard(http_app)

    app.sse_app = _guarded_sse_app
    app.streamable_http_app = _guarded_streamable_http_app
    app.combined_app = _combined_app

    # Simple local observability: metrics/health on the same port as MCP.
    # (No external Prometheus/Grafana needed; metrics stay on loopback.)
    @app.custom_route("/metrics", methods=["GET"])
    async def _metrics_route(request):
        from starlette.responses import Response
        import src.observability as _obs
        if not getattr(_obs, "_metrics", None):
            return Response("Metrics not initialized\n", status_code=503, media_type="text/plain")
        provider = getattr(server_thread, "_activity_provider", None)
        if callable(provider):
            try:
                snap = provider() or {}
                _obs.refresh_live_gauges(
                    apm=snap.get("apm"),
                    fsm_state=snap.get("fsm_state"),
                    thought_pool_total=snap.get("thought_pool_remaining"),
                )
            except Exception:
                logger.debug("metrics gauge refresh failed", exc_info=True)
        try:
            body = _obs.get_metrics_output()
        except Exception:
            logger.exception("metrics exposition failed")
            return Response("metrics unavailable\n", status_code=503, media_type="text/plain")
        return Response(
            content=body,
            media_type=getattr(_obs, "CONTENT_TYPE_LATEST", "text/plain"),
        )

    @app.custom_route("/health", methods=["GET"])
    async def _health_route(request):
        from starlette.responses import JSONResponse
        import src.observability as _obs
        return JSONResponse({
            "status": "ok",
            "service": "daemon-mcp",
            "port": port,
            "metrics_initialized": bool(getattr(_obs, "_metrics", None)),
        })

    @app.tool()
    def list_processes() -> dict:
        """List running processes with PID, name, and memory usage."""
        return _handle_list_processes(server_thread)

    @app.tool()
    def kill_process(pid: int | None = None, name: str | None = None) -> dict:
        """Terminate a process by PID or name."""
        return _handle_kill_process(server_thread, pid, name)

    @app.tool()
    def list_windows() -> dict:
        """List visible top-level windows with titles and HWNDs."""
        return _handle_list_windows(server_thread)

    @app.tool()
    def manage_window(hwnd: int, action: str) -> dict:
        """Perform action on window: minimize, maximize, restore, close, focus."""
        return _handle_manage_window(server_thread, hwnd, action)

    @app.tool()
    def set_volume(level: float) -> dict:
        """Set system master volume (0.0 to 1.0)."""
        return _handle_set_volume(server_thread, level)

    @app.tool()
    def mute_audio(mute: bool = True) -> dict:
        """Mute or unmute system audio."""
        return _handle_mute_audio(server_thread, mute)

    @app.tool()
    def power_action(action: str) -> dict:
        """Perform power action: sleep, hibernate, restart, shutdown."""
        return _handle_power_action(server_thread, action)

    @app.tool()
    def write_file(file_path: str, content: str) -> dict:
        """Write content to a file in the safe data directory."""
        return _handle_write_file(server_thread, file_path, content)

    @app.tool()
    def copy_file(src_path: str, dst_path: str) -> dict:
        """Copy a file from the project root to the safe data directory."""
        return _handle_copy_file(server_thread, src_path, dst_path)

    @app.tool()
    def delete_file(file_path: str) -> dict:
        """Delete a file from the safe data directory."""
        return _handle_delete_file(server_thread, file_path)

    @app.tool()
    def read_registry(hive: str, key_path: str, value_name: str) -> dict:
        """Read a Windows registry value."""
        return _handle_read_registry(server_thread, hive, key_path, value_name)

    @app.tool()
    def write_registry(hive: str, key_path: str, value_name: str, value: str, value_type: str = "string") -> dict:
        """Write a Windows registry value."""
        return _handle_write_registry(server_thread, hive, key_path, value_name, value, value_type)

    @app.tool()
    def key_combo(keys: list[str]) -> dict:
        """Send a sequence of key presses, including special keys."""
        return _handle_key_combo(server_thread, keys)

    @app.tool()
    def mouse_scroll(dx: int, dy: int) -> dict:
        """Scroll mouse horizontally (dx) and vertically (dy)."""
        return _handle_mouse_scroll(server_thread, dx, dy)

    @app.tool()
    def mouse_drag(start_x: int, start_y: int, end_x: int, end_y: int, button: str = "left") -> dict:
        """Drag mouse from start coordinate to end coordinate."""
        return _handle_mouse_drag(server_thread, start_x, start_y, end_x, end_y, button)

    # Existing tools that were previously gated by consent keys but now use tiers:
    @app.tool()
    def change_visual_state(
        action: str,
        layer: str,
        duration_ms: int = None,
        target_x: int = None,
        target_y: int = None,
    ) -> dict:
        """Change Daemon's visual animation state."""
        return _handle_change_visual_state(
            server_thread, action, layer, duration_ms, target_x, target_y
        )

    @app.tool()
    def read_clipboard() -> dict:
        """Read whatever the user has copied to their clipboard."""
        return _handle_read_clipboard(server_thread)

    @app.tool()
    def capture_blackmail_evidence() -> dict:
        """Take a full-screen screenshot and save as evidence."""
        return _handle_capture_blackmail_evidence(server_thread)

    @app.tool()
    def send_system_toast(title: str, message: str) -> dict:
        """Send a native Windows OS desktop notification."""
        return _handle_send_system_toast(server_thread, title, message)

    @app.tool()
    def list_directory(relative_path: str) -> dict:
        """List files and directories within the Daemon project root."""
        return _handle_list_directory(server_thread, relative_path)

    @app.tool()
    def read_file(file_path: str, start_line: int = None, end_line: int = None) -> dict:
        """Read a source file from the Daemon project."""
        return _handle_read_file(server_thread, file_path, start_line, end_line)

    @app.tool()
    def search_codebase(search_term: str) -> dict:
        """Search for a symbol across Python files in src/ and tests/."""
        return _handle_search_codebase(server_thread, search_term)

    @app.tool()
    def get_memory() -> dict:
        """Read all memory facts Daemon knows about the user."""
        return _handle_get_memory(server_thread)

    @app.tool()
    def get_diary(limit: int = 10) -> dict:
        """Read recent diary entries."""
        return _handle_get_diary(server_thread, limit)

    @app.tool()
    def simulate_keystroke(keys: str) -> dict:
        """Type a string of characters as if the user typed them."""
        return _handle_simulate_keystroke(server_thread, keys)

    @app.tool()
    def move_mouse(x: int, y: int, click: bool = False) -> dict:
        """Move the cursor to a screen position."""
        return _handle_move_mouse(server_thread, x, y, click)

    @app.tool()
    def browser_navigation(url: str) -> dict:
        """Open a URL in the default web browser."""
        return _handle_browser_navigation(server_thread, url)

    @app.tool()
    def set_log_level(level: str) -> dict:
        """Change the root logger level at runtime."""
        return _handle_set_log_level(server_thread, level)

    @app.tool()
    def get_screen_time() -> dict:
        """Get today's screen time usage per application."""
        return _handle_get_screen_time(server_thread)

    @app.tool()
    def get_activity_metrics() -> dict:
        """Live snapshot for dialogue: APM, keystroke/click rates, idle time,
        typing, active window, pet state, plus machine usage (CPU, memory,
        uptime) and today's per-app screen time."""
        return _handle_get_activity_metrics(server_thread)

    @app.tool()
    def get_recent_git_diff() -> dict:
        """Get the git diff of the currently staged files."""
        return _handle_get_recent_git_diff(server_thread)

    @app.tool()
    def set_reminder(message: str, time_minutes: int) -> dict:
        """Set a reminder that will emit a system toast and pet bubble after a given time."""
        return _handle_set_reminder(server_thread, message, time_minutes)

    @app.tool()
    def get_reminders() -> dict:
        """List all currently active reminders."""
        return _handle_get_reminders(server_thread)

    @app.tool()
    def dismiss_reminder(id: str) -> dict:
        """Dismiss/cancel an active reminder by ID."""
        return _handle_dismiss_reminder(server_thread, id)

    @app.tool()
    def query_memory(type: str, keyword: str = None, limit: int = 20) -> dict:
        """Query any of Daemon's persistent stores."""
        return _handle_query_memory(server_thread, type, keyword, limit)

    @app.tool()
    def query_semantic_memory(query: str, limit: int = 5) -> dict:
        """Search indexed memory and diary records by semantic similarity."""
        allowed, err = _is_tool_allowed(server_thread, "query_semantic_memory")
        if not allowed:
            return {"error": err}
        retriever = getattr(server_thread, "_rag_retriever", None)
        if retriever is None:
            return {"error": "Semantic memory is not configured"}
        return retriever.retrieve(query, limit)

    @app.tool()
    def get_screen_context() -> dict:
        """Returns pruned UIA XML (depth 7) from the active window."""
        return _handle_get_screen_context(server_thread)

    @app.tool()
    def get_browser_context() -> dict:
        """Detect browser window and extract URL."""
        return _handle_get_browser_context(server_thread)

    @app.tool()
    def execute_os_action(action: str, x: int, y: int, text: str, use_clipboard: bool) -> dict:
        """Consent-gated OS control."""
        return _handle_execute_os_action(server_thread, action, x, y, text, use_clipboard)

    @app.tool()
    def trigger_pet_animation(state: str) -> dict:
        """Map to pet FSM action or expression animation."""
        return _handle_trigger_pet_animation(server_thread, state)

    @app.tool()
    def uia_get_window_tree(window_handle: int = None, max_depth: int = 3) -> dict:
        """Return a semantic UI Automation tree for a Windows application."""
        return _handle_uia_get_window_tree(server_thread, window_handle, max_depth)

    @app.tool()
    def uia_interact_element(
        query: dict,
        action: str,
        text: str = None,
        window_handle: int = None,
    ) -> dict:
        """Operate a Windows control through a semantic UI Automation pattern."""
        return _handle_uia_interact_element(
            server_thread, query, action, text, window_handle
        )

    @app.tool()
    def vision_capture_screen(
        region: list[int] = None, add_grid: bool = True, add_som: bool = False
    ) -> dict:
        """Capture the screen with optional coordinate grid metadata."""
        return _handle_vision_capture_screen(server_thread, region, add_grid, add_som)

    @app.tool()
    def vision_click_coordinate(
        x: int,
        y: int,
        click_type: str = "left",
        smooth: bool = True,
        duration: float = 0.3,
    ) -> dict:
        """Move and click at a consent-approved screen coordinate."""
        return _handle_vision_click_coordinate(
            server_thread, x, y, click_type, smooth, duration
        )

    return app
def _is_tool_allowed(server_thread, tool_name: str) -> tuple[bool, str]:
    """Check consent for *tool_name*. Returns (allowed, error_message).

    Fail closed: gated tools (in CONSENT_TOOL_MAP or FEATURE_TOOL_MAP) are
    denied when server_thread/_config is unavailable. Ungated tools (in
    neither map) remain allowed regardless.
    """
    consent_key = CONSENT_TOOL_MAP.get(tool_name)
    feature_key = FEATURE_TOOL_MAP.get(tool_name)
    if consent_key is None and feature_key is None:
        return True, ""

    if server_thread is None:
        msg = f"ERROR: Tool '{tool_name}' blocked: server configuration unavailable (fail closed)."
        logger.warning("MCP Blocked: '%s' denied, server_thread unavailable", tool_name)
        return False, msg
    config = getattr(server_thread, "_config", None)
    if config is None:
        msg = f"ERROR: Tool '{tool_name}' blocked: server configuration unavailable (fail closed)."
        logger.warning("MCP Blocked: '%s' denied, config unavailable", tool_name)
        return False, msg

    if feature_key is not None:
        features = getattr(server_thread, "_features", None) or {}
        try:
            feature_enabled = features.get(feature_key, True)
        except AttributeError:
            feature_enabled = True
        if not feature_enabled:
            msg = f"ERROR: User has disabled feature 'features.{feature_key}'. Tool '{tool_name}' blocked."
            logger.info("MCP feature disabled: %s (%s)", tool_name, feature_key)
            return False, msg

    if consent_key is None:
        return True, ""

    allowed = config.get(consent_key, False)
    if not allowed:
        msg = f"ERROR: User has denied permission '{consent_key}'. Tool '{tool_name}' blocked."
        logger.warning("MCP Blocked: LLM attempted '%s' but '%s' is False", tool_name, consent_key)
        return False, msg
    return True, ""

def extract_consent_config(nested_config: dict | None) -> dict:
    """Return the 'consent' sub-dict from a nested daemon config (never None)."""
    if not nested_config:
        return {}
    return nested_config.get("consent", {}) or {}


def _handle_list_processes(server_thread) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "list_processes")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(list_processes())}]}

def _handle_kill_process(server_thread, pid: int | None = None, name: str | None = None) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "kill_process")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(kill_process(pid=pid, name=name))}]}

def _handle_list_windows(server_thread) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "list_windows")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(list_windows())}]}

def _handle_manage_window(server_thread, hwnd: int, action: str) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "manage_window")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(manage_window(hwnd=hwnd, action=action))}]}

def _handle_set_volume(server_thread, level: float) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "set_volume")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(set_volume(level=level))}]}

def _handle_mute_audio(server_thread, mute: bool = True) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "mute_audio")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(mute_audio(mute=mute))}]}

def _handle_power_action(server_thread, action: str) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "power_action")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(power_action(action=action))}]}

def _handle_write_file(server_thread, file_path: str, content: str) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "write_file")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(write_file(file_path=file_path, content=content))}]}

def _handle_copy_file(server_thread, src_path: str, dst_path: str) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "copy_file")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(copy_file(src_path=src_path, dst_path=dst_path))}]}

def _handle_delete_file(server_thread, file_path: str) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "delete_file")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(delete_file(file_path=file_path))}]}

def _handle_read_registry(server_thread, hive: str, key_path: str, value_name: str) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "read_registry")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(read_registry(hive=hive, key_path=key_path, value_name=value_name))}]}

def _handle_write_registry(server_thread, hive: str, key_path: str, value_name: str, value: str, value_type: str = "string") -> dict:
    allowed, err = _is_tool_allowed(server_thread, "write_registry")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(write_registry(hive=hive, key_path=key_path, value_name=value_name, value=value, value_type=value_type))}]}

def _handle_key_combo(server_thread, keys: list[str]) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "key_combo")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(key_combo(keys=keys))}]}

def _handle_mouse_scroll(server_thread, dx: int, dy: int) -> dict:
    allowed, err = _is_tool_allowed(server_thread, "mouse_scroll")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(mouse_scroll(dx=dx, dy=dy))}]}

def _handle_mouse_drag(server_thread, start_x: int, start_y: int, end_x: int, end_y: int, button: str = "left") -> dict:
    allowed, err = _is_tool_allowed(server_thread, "mouse_drag")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return {"content": [{"type": "text", "text": json.dumps(mouse_drag(start_x=start_x, start_y=start_y, end_x=end_x, end_y=end_y, button=button))}]}


def _handle_change_visual_state(
    server_thread,
    action: str,
    layer: str,
    duration_ms: int,
    target_x: int,
    target_y: int,
) -> dict:
    """Route a visual action to the FSM bridge or expression layer."""
    allowed, err = _is_tool_allowed(server_thread, "change_visual_state")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    if action not in VALID_ACTIONS:
        return {"content": [{"type": "text", "text": f"Invalid action: {action}. Valid actions: {sorted(VALID_ACTIONS)}"}]}
    if layer not in ("fsm", "expression"):
        return {"content": [{"type": "text", "text": f"Invalid layer: {layer}"}]}

    if layer == "fsm" and action in EXPRESSION_ACTIONS:
        logger.warning("Auto-corrected action '%s' from fsm->expression layer", action)
        layer = "expression"
    elif layer == "expression" and action in FSM_ACTIONS:
        logger.warning("Auto-corrected action '%s' from expression->fsm layer", action)
        layer = "fsm"

    if layer == "fsm":
        if server_thread._fsm_bridge:
            server_thread._fsm_bridge.fsm_action_requested.emit(action)
    elif server_thread._action_layer:
        server_thread._action_layer.trigger(action, duration_ms, {})

    return {"content": [{"type": "text", "text": "ok"}]}

def _handle_read_clipboard(server_thread) -> dict:
    """Handle read_clipboard tool call."""
    allowed, err = _is_tool_allowed(server_thread, "read_clipboard")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    return _read_clipboard()
def _handle_capture_blackmail_evidence(server_thread) -> dict:
    """Handle capture_blackmail_evidence tool call."""
    allowed, err = _is_tool_allowed(server_thread, "capture_blackmail_evidence")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    return _capture_blackmail_evidence()
def _handle_send_system_toast(server_thread, title: str, message: str) -> dict:
    """Handle send_system_toast tool call."""
    allowed, err = _is_tool_allowed(server_thread, "send_system_toast")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    if server_thread._fsm_bridge:
        server_thread._fsm_bridge.emit_toast(title, message)
    return {"content": [{"type": "text", "text": "toast sent"}]}
def _handle_list_directory(server_thread, relative_path: str) -> dict:
    """Handle list_directory tool call."""
    return _list_directory(relative_path)
def _handle_read_file(server_thread, file_path: str, start_line: int, end_line: int) -> dict:
    """Handle read_file tool call."""
    allowed, err = _is_tool_allowed(server_thread, "read_file")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    return _read_file(file_path, start_line, end_line)
def _handle_search_codebase(server_thread, search_term: str) -> dict:
    """Handle search_codebase tool call."""
    return _search_codebase(server_thread, search_term)
def _handle_get_memory(server_thread) -> dict:
    """Handle get_memory tool call."""
    allowed, err = _is_tool_allowed(server_thread, "get_memory")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    if server_thread._memory is None:
        text = "Memory not available (no memory store configured)"
    else:
        facts = server_thread._memory.get_all()
        if not facts:
            text = "No memory facts stored."
        else:
            lines = [f"{k}: {v}" for k, v in facts.items()]
            text = "Memory facts:\n" + "\n".join(lines)
    if len(text) > 8000:
        text = text[:8000] + "\n...[truncated]"
    logger.debug("MCP get_memory -> %d chars", len(text))
    return {"content": [{"type": "text", "text": text}]}
def _handle_get_diary(server_thread, limit: int) -> dict:
    """Handle get_diary tool call."""
    allowed, err = _is_tool_allowed(server_thread, "get_diary")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    if server_thread._diary_store is None:
        text = "Diary not available (no diary store configured)"
    else:
        entries = server_thread._diary_store.get_entries()
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 0
        limit = max(0, min(limit, 200))
        if not entries or limit == 0:
            text = "No diary entries."
        else:
            recent = entries[-limit:]
            lines = []
            for e in recent:
                ts = e.get("timestamp", "")
                content = e.get("content", "")
                lines.append(f"[{ts}] {content}")
            text = "Recent diary entries:\n" + "\n".join(lines)
    logger.debug("MCP get_diary -> %d chars", len(text))
    return {"content": [{"type": "text", "text": text}]}
def _handle_simulate_keystroke(server_thread, keys: str) -> dict:
    """Handle simulate_keystroke tool call."""
    allowed, err = _is_tool_allowed(server_thread, "simulate_keystroke")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    return _simulate_keystroke(keys)
def _handle_move_mouse(server_thread, x: int, y: int, click: bool) -> dict:
    """Handle move_mouse tool call."""
    allowed, err = _is_tool_allowed(server_thread, "move_mouse")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    return _move_mouse(x, y, click)
def _handle_browser_navigation(server_thread, url: str) -> dict:
    """Handle browser_navigation tool call."""
    allowed, err = _is_tool_allowed(server_thread, "browser_navigation")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    return _browser_navigation(url)
def _handle_set_log_level(server_thread, level: str) -> dict:
    """Handle set_log_level tool call."""
    allowed, err = _is_tool_allowed(server_thread, "set_log_level")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    import logging as _logging
    if not isinstance(level, str):
        return {"content": [{"type": "text", "text": "Invalid level: expected a string"}]}
    level_str = level.upper()
    level_map = {"DEBUG": _logging.DEBUG, "INFO": _logging.INFO, "WARNING": _logging.WARNING,
                 "ERROR": _logging.ERROR, "CRITICAL": _logging.CRITICAL}
    level_val = level_map.get(level_str)
    if level_val is None:
        return {"content": [{"type": "text", "text": f"Invalid level: {level_str}"}]}

    _logging.getLogger("src").setLevel(level_val)
    logger.info("src logger level set to %s by MCP tool", level_str)
    return {"content": [{"type": "text", "text": f"Log level set to {level_str}"}]}
def _handle_get_screen_time(server_thread) -> dict:
    """Handle get_screen_time tool call."""
    from src.persistence import load_state
    state = load_state()
    screen_time = state.get("screen_time", {})
    return {"content": [{"type": "text", "text": json.dumps(screen_time, indent=2)}]}


def _handle_get_activity_metrics(server_thread) -> dict:
    """Handle get_activity_metrics: pet/user activity + machine usage snapshot.

    Read-only (same tier as get_screen_time): no consent gate. Pet-side
    values come from the injected activity_provider (PetWindow snapshot);
    machine values from stdlib samplers; screen-time buckets from state.
    """
    from src.system.activity_metrics import get_system_metrics
    from src.persistence import load_state

    try:
        data: dict = {"system": get_system_metrics()}
    except Exception:
        logger.warning("system metrics failed", exc_info=True)
        data = {"system": {}}
    provider = getattr(server_thread, "_activity_provider", None)
    if callable(provider):
        try:
            data["activity"] = provider() or {}
        except Exception:
            logger.warning("activity_provider failed", exc_info=True)
            data["activity"] = {}
    try:
        data["screen_time"] = load_state().get("screen_time", {})
    except Exception:
        logger.warning("screen_time load failed", exc_info=True)
        data["screen_time"] = {}
    return {"content": [{"type": "text", "text": json.dumps(data, indent=2, default=str)}]}
def _handle_get_recent_git_diff(server_thread) -> dict:
    """Handle get_recent_git_diff tool call."""
    import subprocess
    try:
        # First try to get staged diff
        diff = subprocess.check_output(["git", "diff", "--cached"], stderr=subprocess.STDOUT, text=True, timeout=10).strip()
        if not diff:
            # If empty, try un-staged diff
            diff = subprocess.check_output(["git", "diff"], stderr=subprocess.STDOUT, text=True, timeout=10).strip()
        if not diff:
            # If still empty, get last commit diff
            diff = subprocess.check_output(["git", "show", "--stat", "-p", "HEAD"], stderr=subprocess.STDOUT, text=True, timeout=10).strip()
        # Truncate if too long
        if len(diff) > 4000:
            diff = diff[:4000] + "\n...[truncated]"
        return {"content": [{"type": "text", "text": diff}]}
    except Exception as e:
        return {"content": [{"type": "text", "text": f"Error: {str(e)}"}]}
def _handle_set_reminder(server_thread, message: str, time_minutes: int) -> dict:
    """Handle set_reminder tool call."""
    allowed, err = _is_tool_allowed(server_thread, "set_reminder")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    import concurrent.futures
    future = concurrent.futures.Future()
    data = {"message": message, "time_minutes": time_minutes, "future": future}
    server_thread._fsm_bridge.reminder_request.emit("set", data)
    rem_id = future.result(timeout=2.0)
    return {"content": [{"type": "text", "text": f"Reminder set with ID: {rem_id}"}]}
def _handle_get_reminders(server_thread) -> dict:
    """Handle get_reminders tool call."""
    import concurrent.futures
    future = concurrent.futures.Future()
    server_thread._fsm_bridge.reminder_request.emit("get", {"future": future})
    active = future.result(timeout=2.0)
    return {"content": [{"type": "text", "text": json.dumps(active, indent=2)}]}
def _handle_dismiss_reminder(server_thread, id: str) -> dict:
    """Handle dismiss_reminder tool call."""
    import concurrent.futures
    future = concurrent.futures.Future()
    data = {"id": id, "future": future}
    server_thread._fsm_bridge.reminder_request.emit("dismiss", data)
    success = future.result(timeout=2.0)
    if success:
        return {"content": [{"type": "text", "text": f"Reminder {id} dismissed"}]}
    else:
        return {"content": [{"type": "text", "text": f"Error: Reminder ID not found"}]}
def _handle_query_memory(server_thread, type: str, keyword: str, limit: int) -> dict:
    """Handle query_memory tool call."""
    allowed, err = _is_tool_allowed(server_thread, "query_memory")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    store_type = type
    keyword = keyword.lower() if keyword else ""
    limit = max(0, min(int(limit), 50))

    backend_map = {
        "memory": server_thread._memory,
        "diary": server_thread._diary_store,
        "history": server_thread._history,
    }
    if store_type not in backend_map:
        return {"content": [{"type": "text", "text": f"Unknown type: {store_type!r}"}]}

    backend = backend_map[store_type]
    if backend is None:
        return {"content": [{"type": "text", "text": f"Store type '{store_type}' is not configured/available."}]}

    # Query logic for each store
    if store_type == "memory":
        all_items = list(backend.get_all().items())
        if keyword:
            filtered = [(k, v) for k, v in all_items if keyword in v.lower()]
        else:
            filtered = all_items
        entries = [{"content": f"{k}: {v}", "timestamp": "", "type": "memory"} for k, v in filtered[:limit]]
    elif store_type == "diary":
        all_items = backend.get_entries()
        if keyword:
            filtered = [item for item in all_items if keyword in item.get("content", "").lower()]
        else:
            filtered = all_items
        entries = filtered[:limit]
    elif store_type == "history":
        mapped = []
        for item in backend.get_all():
            entry = dict(item)
            entry["content"] = (
                f"User: {item.get('user_input') or ''} "
                f"Daemon: {item.get('daemon_response') or ''}"
            )
            mapped.append(entry)
        if keyword:
            filtered = [item for item in mapped if keyword in item["content"].lower()]
        else:
            filtered = mapped
        entries = filtered[:limit]

    return {"content": [{"type": "text", "text": json.dumps(entries, indent=2)}]}
def _handle_get_screen_context(server_thread) -> dict:
    """Handle get_screen_context tool call."""
    allowed, err = _is_tool_allowed(server_thread, "get_screen_context")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    # Import here to avoid circular imports. Full-text path: the
    # delta hash belongs to the behavior tick; an MCP read must
    # never receive "[Screen unchanged]" as its context.
    from src.system.screen_reader import get_foreground_text_full

    text = get_foreground_text_full()
    # Extract basic context from UI Automation
    result = f"Screen context: {text[:1000]}"
    return {"content": [{"type": "text", "text": result}]}
def _handle_get_browser_context(server_thread) -> dict:
    """Handle get_browser_context tool call."""
    allowed, err = _is_tool_allowed(server_thread, "get_browser_context")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    # Import here to avoid circular imports
    from src.system.screen_reader import get_browser_url_via_uia

    url = get_browser_url_via_uia()
    if url:
        return {"content": [{"type": "text", "text": json.dumps({"url": url})}]}
    else:
        return {"content": [{"type": "text", "text": json.dumps({"url": None})}]}
def _handle_execute_os_action(server_thread, action: str, x: int, y: int, text: str, use_clipboard: bool) -> dict:
    """Handle execute_os_action tool call."""
    # Check consent for window management if action requires it
    allowed, err = _is_tool_allowed(server_thread, "execute_os_action")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    # Try to execute the action
    try:
        from pywinauto import Application

        # Get the active window
        app = Application().connect(active_only=True)
        window = app.active_window()

        if action == "click":
            window.click_input(coords=(x, y))
            result = f"Clicked at ({x}, {y})"
        elif action == "type":
            window.type_keys(text)
            result = f"Typed '{text}'"
        elif action == "right_click":
            window.right_click_input(coords=(x, y))
            result = f"Right-clicked at ({x}, {y})"
        elif action == "drag":
            window.drag_mouse(coords_start=(x, y), coords_end=(x + 50, y + 50))
            result = f"Dragged from ({x}, {y})"
        else:
            return {"content": [{"type": "text", "text": f"Error: Unknown action '{action}'"}]}

        return {"content": [{"type": "text", "text": result}]}
    except Exception as e:
        return {"content": [{"type": "text", "text": f"Error executing action '{action}': {str(e)}"}]}
def _handle_trigger_pet_animation(server_thread, state: str) -> dict:
    """Handle trigger_pet_animation tool call."""
    allowed, err = _is_tool_allowed(server_thread, "trigger_pet_animation")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    # Map UI states to FSM actions
    FSM_TO_ACTION = {
        "IDLE": "idle",
        "THINKING": "wander",
        "FRUSTRATED": "hyper",
        "SMUG": "celebrate",
        "SHOCKED": "devastated",
        "LAUGHING": "fall",
    }

    # Check if it's a valid FSM state
    if state.upper() in FSM_TO_ACTION:
        action = FSM_TO_ACTION[state.upper()]
        if server_thread._fsm_bridge:
            server_thread._fsm_bridge.fsm_action_requested.emit(action)
            return {"content": [{"type": "text", "text": f"Triggered FSM action: {action}"}]}
    elif state in EXPRESSION_ACTIONS:
        if server_thread._action_layer:
            server_thread._action_layer.trigger(state, duration_ms=None, params={})
            return {"content": [{"type": "text", "text": f"Triggered expression animation: {state}"}]}
    else:
        return {"content": [{"type": "text", "text": f"Error: Invalid state '{state}'. Valid FSM states: {list(FSM_TO_ACTION.keys())}. Valid expression actions: {sorted(EXPRESSION_ACTIONS)}"}]}
    return {"content": [{"type": "text", "text": f"State '{state}' handled"}]}


def _handle_uia_get_window_tree(
    server_thread, window_handle: int | None, max_depth: int
) -> dict:
    """Handle the read-only UIA tree inspection tool."""
    allowed, err = _is_tool_allowed(server_thread, "uia_get_window_tree")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    from src.system.uia_navigator import UIANavigator

    result = UIANavigator().dump_tree(window_handle, max_depth)
    return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}


def _handle_uia_interact_element(
    server_thread,
    query: dict,
    action: str,
    text: str | None,
    window_handle: int | None,
) -> dict:
    """Handle consent-gated semantic UIA interaction."""
    allowed, err = _is_tool_allowed(server_thread, "uia_interact_element")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}

    from src.system.uia_navigator import UIANavigator

    result = UIANavigator().invoke_element(window_handle, query, action, text)
    return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}


def _handle_vision_capture_screen(
    server_thread, region: list[int] | None, add_grid: bool, add_som: bool
) -> dict:
    """Handle consent-gated screen capture."""
    allowed, err = _is_tool_allowed(server_thread, "vision_capture_screen")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    from src.system.vision_controller import VisionController

    normalized = tuple(region) if region is not None else None
    result = VisionController().capture_screen(normalized, add_grid, add_som)
    return {"content": [{"type": "text", "text": json.dumps(result)}]}


def _handle_vision_click_coordinate(
    server_thread,
    x: int,
    y: int,
    click_type: str,
    smooth: bool,
    duration: float,
) -> dict:
    """Handle consent-gated coordinate interaction."""
    allowed, err = _is_tool_allowed(server_thread, "vision_click_coordinate")
    if not allowed:
        return {"content": [{"type": "text", "text": err}]}
    from src.system.vision_controller import VisionController

    result = VisionController().click_coordinate(x, y, click_type, smooth, duration)
    return {"content": [{"type": "text", "text": json.dumps(result)}]}


# ── Tool call instrumentation ──────────────────────────────────────────────
# Auto-wrap every MCP tool handler with entry debug logging so tool calls are
# identifiable in the logs. Runs once at import, after all _handle_* definitions.
for _name, _func in list(globals().items()):
    if _name.startswith("_handle_") and callable(_func):
        globals()[_name] = _log_tool_call(_func)


# Legacy tool implementations (copied from old mcp_server.py)
def _read_clipboard() -> dict:
    """Read UTF-16 text from the Windows clipboard.

    Returns "Clipboard: <text>" on success, or a descriptive string on failure.
    CloseClipboard() is guaranteed to execute via finally block.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    CF_UNICODETEXT = 13
    if not user32.OpenClipboard(None):
        return {"content": [{"type": "text", "text": "Clipboard: (locked by another application)"}]}

    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return {"content": [{"type": "text", "text": "Clipboard: (empty or non-text data)"}]}
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = wintypes.LPVOID
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL

        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return {"content": [{"type": "text", "text": "Clipboard: (failed to lock)"}]}
        try:
            length = kernel32.lstrlenW(ctypes.c_wchar_p(ptr))
            text = ctypes.wstring_at(ptr, length)
            return {"content": [{"type": "text", "text": f"Clipboard: {text}"}]}
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
def _prune_blackmail_captures(capture_dir: str, keep: int = 20) -> None:
    """Delete oldest PNG captures beyond `keep` (newest by mtime, then name)."""
    try:
        entries = []
        for name in os.listdir(capture_dir):
            path = os.path.join(capture_dir, name)
            if not name.lower().endswith(".png") or not os.path.isfile(path):
                continue
            try:
                entries.append((os.path.getmtime(path), name, path))
            except OSError:
                logger.debug("Skipping blackmail capture with unreadable mtime: %s", path, exc_info=True)
        entries.sort(key=lambda e: (e[0], e[1]), reverse=True)
        for _, _, path in entries[max(0, keep):]:
            try:
                os.remove(path)
            except OSError:
                logger.debug("Failed to prune blackmail capture: %s", path, exc_info=True)
    except OSError:
        logger.debug("Blackmail capture prune failed: %s", capture_dir, exc_info=True)


def _capture_blackmail_evidence() -> dict:
    """Capture a full-screen screenshot, save to data/blackmail/, return message."""
    from PIL import ImageGrab
    from datetime import datetime
    from src.utils.security import get_safe_data_path

    screenshot = ImageGrab.grab()
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    filename = f"evidence_{ts}.png"
    path = get_safe_data_path(os.path.join("blackmail", filename))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    screenshot.save(path)
    try:
        _prune_blackmail_captures(os.path.dirname(path))
    except Exception:
        logger.debug("Blackmail capture prune failed", exc_info=True)
    return {"content": [{"type": "text", "text": f"Evidence saved to {path}"}]}
_MAX_KEYSTROKE_LEN = 50
_BLOCKED_KEYS = {"win", "cmd", "super", "win_l", "win_r", "cmd_l", "cmd_r", "super_l", "super_r"}
def _simulate_keystroke(keys: str) -> dict:
    """Type *keys* using pynput keyboard controller. Max 50 chars.
    Blocks Windows/super modifier keys. Returns status string."""
    from pynput.keyboard import Controller

    lower = keys.lower()
    for bk in _BLOCKED_KEYS:
        if bk in lower:
            return {"content": [{"type": "text", "text": "Error: Windows key is blocked for safety"}]}
    if len(keys) > _MAX_KEYSTROKE_LEN:
        return {"content": [{"type": "text", "text": f"Error: Payload too large ({len(keys)} chars, max {_MAX_KEYSTROKE_LEN})"}]}
    kb = Controller()
    kb.type(keys)
    return {"content": [{"type": "text", "text": f"Typed {len(keys)} characters"}]}

def _move_mouse(x: int, y: int, click: bool = False) -> dict:
    """Move cursor to (x, y) using pynput mouse controller.
    Clamps coordinates to display bounds. Optionally left-clicks.
    Returns status string."""
    from pynput.mouse import Controller, Button

    import ctypes
    w = ctypes.windll.user32.GetSystemMetrics(0)
    h = ctypes.windll.user32.GetSystemMetrics(1)
    cx = max(0, min(x, w - 1))
    cy = max(0, min(y, h - 1))
    mouse = Controller()
    mouse.position = (cx, cy)
    if click:
        mouse.click(Button.left)
    return {"content": [{"type": "text", "text": f"Moved cursor to ({cx}, {cy})" + (" and clicked" if click else "")}]}

def _browser_navigation(url: str) -> dict:
    """Open *url* in default browser. Only http:// and https:// allowed.
    Returns status string."""
    import webbrowser

    lower = url.strip().lower()
    if not (lower.startswith("http://") or lower.startswith("https://")):
        return {"content": [{"type": "text", "text": "Error: Only http:// and https:// URLs are allowed"}]}
    webbrowser.open(url.strip())
    return {"content": [{"type": "text", "text": f"Opened {url.strip()}"}]}
def _list_directory(relative_path: str) -> dict:
    """List files and directories within the Daemon project root. Returns a structured JSON list with type (file/directory) and size for files."""
    try:
        abs_path = _validate_mcp_path(relative_path)
    except ValueError as e:
        return {"content": [{"type": "text", "text": json.dumps({"error": str(e)})}]}
    if not os.path.exists(abs_path):
        return {"content": [{"type": "text", "text": json.dumps({"error": f"Path not found: {relative_path}"})}]}
    if not os.path.isdir(abs_path):
        return {"content": [{"type": "text", "text": json.dumps({"error": f"Not a directory: {relative_path}"})}]}
    entries = []
    for entry in sorted(os.listdir(abs_path)):
        full = os.path.join(abs_path, entry)
        if _is_denied_read_name(entry) or _is_denied_read_name(os.path.realpath(full)):
            continue
        if os.path.isdir(full):
            entries.append({"name": entry, "type": "directory"})
        else:
            try:
                size = os.path.getsize(full)
            except OSError:
                size = 0
            entries.append({"name": entry, "type": "file", "size": size})
    return {"content": [{"type": "text", "text": json.dumps(entries, indent=2)}]}
def _read_file(file_path: str, start_line: int, end_line: int) -> dict:
    """Read a source file from the Daemon project. Limited to allowed extensions (.py, .md, .json, .ps1, .txt, .log, .yaml) and max 500 lines."""
    if _is_denied_read_name(file_path):
        return {"content": [{"type": "text", "text": json.dumps({"error": f"Access denied: {file_path}"})}]}
    if not _validate_read_extension(file_path):
        return {"content": [{"type": "text", "text": json.dumps({"error": f"File type not allowed: {file_path}"})}]}
    try:
        abs_path = _validate_mcp_path(file_path)
    except ValueError as e:
        return {"content": [{"type": "text", "text": json.dumps({"error": str(e)})}]}
    # A symlink with an innocent name may point at a denied file; check the
    # resolved target's basename too, not just the caller-supplied one.
    if _is_denied_read_name(os.path.realpath(abs_path)):
        return {"content": [{"type": "text", "text": json.dumps({"error": f"Access denied: {file_path}"})}]}
    if not os.path.exists(abs_path):
        return {"content": [{"type": "text", "text": json.dumps({"error": f"File not found: {file_path}. Use list_directory to find available files."})}]}
    if not os.path.isfile(abs_path):
        return {"content": [{"type": "text", "text": json.dumps({"error": f"Not a file: {file_path}"})}]}

    _evict_stale_file_cache()

    # Check cache: key includes resolved path + stat, so edits within the TTL
    # are not served stale and alternate spellings share one entry.
    try:
        _st = os.stat(abs_path)
        cache_key = (os.path.normcase(os.path.realpath(abs_path)),
                     start_line or 1, end_line or "end",
                     _st.st_mtime_ns, _st.st_size)
    except OSError:
        cache_key = None  # stat failure: bypass cache (read fresh, don't store)
    now = time.time()
    if cache_key is not None and cache_key in _FILE_CACHE and (now - _CACHE_TIMESTAMPS.get(cache_key, 0)) < _FILE_CACHE_TTL:
        logger.debug("MCP read_file cache hit: %s", file_path)
        return _FILE_CACHE[cache_key]

    try:
        with open(abs_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except UnicodeDecodeError:
        return {"content": [{"type": "text", "text": json.dumps({"error": f"Cannot read binary file: {file_path}"})}]}
    total_lines = len(lines)
    start_idx = max(0, (start_line or 1) - 1)
    end_idx = min(total_lines, end_line) if end_line else min(total_lines, start_idx + MAX_READ_LINES)
    end_idx = min(end_idx, start_idx + MAX_READ_LINES)
    selected = lines[start_idx:end_idx]
    content = "".join(selected)
    header = f"# {file_path} (lines {start_idx + 1}-{end_idx} of {total_lines})\n"
    if end_idx - start_idx >= MAX_READ_LINES:
        content += "\n... (truncated at 500 lines max, use start_line/end_line to paginate)"
    result = {"content": [{"type": "text", "text": header + content}]}

    # Cache the result (unless stat failed above — then bypassed entirely)
    if cache_key is not None:
        _FILE_CACHE[cache_key] = result
        _CACHE_TIMESTAMPS[cache_key] = now

    return result
def _search_codebase(server_thread, search_term: str) -> dict:
    """Search for a literal string across Python files in src/ and tests/. Returns file paths and line numbers with line snippets."""
    if not search_term:
        return {"content": [{"type": "text", "text": json.dumps({"error": "search_term required"})}]}
    import re

    results = []
    search_dirs = [os.path.join(PROJECT_ROOT, "src"), os.path.join(PROJECT_ROOT, "tests")]
    # Literal substring search: caller input is never compiled as a regex
    # (a pattern like (a+)+$ could hang this thread via backtracking).
    pattern = re.compile(re.escape(search_term))
    for search_dir in search_dirs:
        if not os.path.exists(search_dir):
            continue
        for root, dirs, files in os.walk(search_dir):
            dirs[:] = [d for d in dirs if not d.startswith("__") and not d.startswith(".")]
            for file in files:
                if not file.endswith(".py"):
                    continue
                file_path = os.path.join(root, file)
                rel_path = os.path.relpath(file_path, PROJECT_ROOT)
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        for i, line in enumerate(f, 1):
                            if pattern.search(line):
                                results.append({"file": rel_path, "line": i, "snippet": line.strip()[:200]})
                                if len(results) >= 200:
                                    return {"content": [{"type": "text", "text": json.dumps(results, indent=2)}]}
                except UnicodeDecodeError:
                    continue
    return {"content": [{"type": "text", "text": json.dumps(results, indent=2)}]}

# Backward-compatible alias for old import
MCPServer = MCPServerThread