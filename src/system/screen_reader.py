# src/system/screen_reader.py
from __future__ import annotations
import hashlib
import logging
import sys
import threading
import time

logger = logging.getLogger(__name__)

_UIA_AVAILABLE = False
try:
    import comtypes.client
    _UIA_AVAILABLE = True
except ImportError:
    pass

_uia_local = threading.local()
_last_screen_hash: str | None = None

# UIA text cache for overlay caching
_cached_uia_text: str | None = None
_cached_uia_timestamp: float | None = None
_cached_uia_key: tuple | None = None
_CACHE_TTL_SECONDS = 5.0


def _foreground_key() -> tuple[int, str]:
    """(hwnd, title) of the foreground window — the cache identity.

    Sending one window's cached text as another window's screen context
    (after a switch within the TTL) fed wrong text to prompts.
    """
    try:
        import ctypes
        hwnd = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        title = get_text_via_wm_gettext() if hwnd else ""
        return (hwnd, title)
    except Exception:
        return (0, "")


def _get_uia_automation():
    """Lazy initialization of IUIAutomation, thread-local."""
    if not _UIA_AVAILABLE:
        return None
    if hasattr(_uia_local, 'automation') and _uia_local.automation is not None:
        return _uia_local.automation

    try:
        import ctypes
        from comtypes.client import CreateObject, GetModule
        import comtypes

        # Initialize COM per thread
        comtypes.CoInitialize()

        # Load typelib once
        GetModule("UIAutomationCore.dll")
        from comtypes.gen.UIAutomationClient import IUIAutomation
        clsid = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
        _uia_local.automation = CreateObject(clsid, interface=IUIAutomation)
        logger.info("UIA automation initialized on thread %s", threading.current_thread().name)
        return _uia_local.automation
    except Exception as e:
        logger.warning("UIA initialization failed on thread %s: %s",
                       threading.current_thread().name, e)
        return None


_MAX_WALK_DEPTH = 4

def _walk_for_text(automation, element, depth: int = 0) -> str:
    """DFS walk — returns first non-empty text found via TextPattern or ValuePattern."""
    if depth > _MAX_WALK_DEPTH or element is None:
        return ""
    try:
        pattern = element.GetCurrentPattern(10014)
        if pattern:
            text_range = pattern.DocumentRange
            if text_range:
                text = text_range.GetText(-1) or ""
                if text.strip():
                    return text.strip()[:2000]
        val_pattern = element.GetCurrentPattern(10002)
        if val_pattern:
            val = val_pattern.CurrentValue or ""
            if val.strip() and len(val) > 10:
                return val.strip()[:2000]
    except Exception:
        pass
    try:
        walker = automation.CreateTreeWalker(automation.CreateTrueCondition())
        child = walker.GetFirstChildElement(element)
        while child:
            result = _walk_for_text(automation, child, depth + 1)
            if result:
                return result
            child = walker.GetNextSiblingElement(child)
    except Exception:
        pass
    return ""

def get_text_via_uia() -> str:
    automation = _get_uia_automation()
    if not automation:
        return ""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return ""
        element = automation.ElementFromHandle(hwnd)
        if not element:
            return ""
        return _walk_for_text(automation, element)
    except Exception as e:
        logger.debug("get_text_via_uia failed: %s", e)
        return ""


def get_text_via_wm_gettext() -> str:
    try:
        import ctypes
        import ctypes.wintypes

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        text = buf.value.strip()
        return text[:2000]
    except Exception as e:
        logger.debug("get_text_via_wm_gettext failed: %s", e)
        return ""


def get_browser_url_via_uia() -> str:
    """Extract browser URL from address bar via UIA ValuePattern.

    Uses FindFirst with Edit control type condition (fast path) and falls
    back to tree walker scanning for ValuePattern on all children.

    Returns the URL string if found, empty string otherwise.
    """
    automation = _get_uia_automation()
    if not automation:
        return ""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return ""
        element = automation.ElementFromHandle(hwnd)
        if not element:
            return ""

        # Fast path: FindFirst with Edit control type condition
        try:
            condition = automation.CreatePropertyCondition(30003, 50002)
            edit_element = element.FindFirst(4, condition)
            if edit_element:
                value_pattern = edit_element.GetCurrentPattern(10002)
                if value_pattern:
                    url = value_pattern.CurrentValue or ""
                    if url and (url.startswith("http") or url.startswith("www")):
                        return url.strip()
        except Exception:
            pass

        # Fallback: walk all children looking for ValuePattern with URL
        walker = automation.CreateTreeWalker(automation.CreateTrueCondition())
        child = walker.GetFirstChildElement(element)
        while child:
            try:
                value_pattern = child.GetCurrentPattern(10002)
                if value_pattern:
                    url = value_pattern.CurrentValue or ""
                    if url and (url.startswith("http") or url.startswith("www")):
                        return url.strip()
            except Exception:
                pass
            child = walker.GetNextSiblingElement(child)
    except Exception as e:
        logger.debug("get_browser_url_via_uia failed: %s", e)
    return ""


def _cleanup_uia():
    """Clean up COM on shutdown."""
    try:
        import comtypes
        comtypes.CoUninitialize()
    except Exception:
        pass


def get_foreground_text_full() -> str:
    """Return foreground text unconditionally — never '[Screen unchanged]'.

    Used when the full code content is needed (e.g., coding analysis prompts).
    Uses cached UIA text if fresh, otherwise performs a live extraction.
    """
    cached = get_cached_uia()
    if cached is not None:
        text = cached
    else:
        text = get_text_via_uia()
        if not text:
            text = get_text_via_wm_gettext()
    url = get_browser_url_via_uia()
    if url:
        text = f"[URL: {url}] {text}" if text else f"[URL: {url}]"
    return text[:2000]


def get_foreground_text_delta() -> str:
    """Return foreground text, or '[Screen unchanged]' if content hasn't changed.

    Uses SHA-256 hashing to detect changes in the extracted text. When the
    screen content is identical to the last call, returns a short sentinel
    string instead of the full text — saving ~2000 tokens per idle tick.

    If a browser URL is detected via UIA ValuePattern, prepends
    ``[URL: <url>] `` to the returned text.

    Returns empty string when no foreground window is detected.
    """
    global _last_screen_hash

    # First, try to return cached fresh text
    cached_text = get_cached_uia()
    if cached_text is not None:
        # Use cached raw text to construct the final output with URL prepending
        text = cached_text
        url = get_browser_url_via_uia()
        if url:
            text = f"[URL: {url}] {text}" if text else f"[URL: {url}]"
        text = text[:2000]
        if not text:
            _last_screen_hash = None
            return ""
        current_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if current_hash == _last_screen_hash:
            return "[Screen unchanged]"
        _last_screen_hash = current_hash
        return text

    # No fresh cache — fall back to normal extraction flow
    text = get_text_via_uia()
    if not text:
        text = get_text_via_wm_gettext()
    url = get_browser_url_via_uia()
    if url:
        text = f"[URL: {url}] {text}" if text else f"[URL: {url}]"
    text = text[:2000]
    if not text:
        _last_screen_hash = None
        return ""
    current_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if current_hash == _last_screen_hash:
        return "[Screen unchanged]"
    _last_screen_hash = current_hash
    return text


def clear_screen_cache() -> None:
    """Force the next call to return fresh text instead of '[Screen unchanged]'."""
    global _last_screen_hash
    _last_screen_hash = None


def prefetch_uia() -> None:
    """Force-fetch foreground text and cache it with a 5-second TTL.
    
    This will fetch text from UI or fallback methods and store it in the module-level
    cache for subsequent calls within the TTL window.
    """
    global _cached_uia_text, _cached_uia_timestamp, _cached_uia_key
    if not sys.platform.startswith("win"):
        _cached_uia_text = None
        _cached_uia_timestamp = None
        _cached_uia_key = None
        return

    raw_text = get_text_via_uia()
    if not raw_text:
        raw_text = get_text_via_wm_gettext()

    if not raw_text:
        # Never cache "": a transient UIA failure must not mask the
        # WM_GETTEXT fallback for the whole TTL.
        _cached_uia_text = None
        _cached_uia_timestamp = None
        _cached_uia_key = None
        return
    _cached_uia_text = raw_text[:2000]
    _cached_uia_timestamp = time.time()
    _cached_uia_key = _foreground_key()


def get_cached_uia() -> str | None:
    """Return cached UIA text if still within TTL, otherwise return None.
    
    Returns the cached text if it was stored within the last 5 seconds.
    If the cache is expired or empty, returns None.
    """
    global _cached_uia_text, _cached_uia_timestamp, _cached_uia_key
    if _cached_uia_text is not None and _cached_uia_timestamp is not None:
        now = time.time()
        if now - _cached_uia_timestamp <= _CACHE_TTL_SECONDS and _cached_uia_key == _foreground_key():
            return _cached_uia_text
        # Expired or foreground window changed, reset cache
        _cached_uia_text = None
        _cached_uia_timestamp = None
        _cached_uia_key = None
    return None


def clear_uia_cache() -> None:
    """Clear the UIA cache (internal)."""
    global _cached_uia_text, _cached_uia_timestamp, _cached_uia_key
    _cached_uia_text = None
    _cached_uia_timestamp = None
    _cached_uia_key = None


class ScreenReader:
    @staticmethod
    def get_foreground_text() -> str:
        if sys.platform != "win32":
            return ""
        result = get_foreground_text_delta()
        return result