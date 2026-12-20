from __future__ import annotations
import ctypes
import logging
from ctypes import wintypes

logger = logging.getLogger(__name__)

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_RESTORE = 9
WM_CLOSE = 0x0010

def list_windows() -> list[dict]:
    """List visible top-level windows with their titles and HWNDs."""
    windows = []
    if ctypes.windll is None:
        return windows

    user32 = ctypes.windll.user32

    def enum_windows_proc(hwnd, lParam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if title:
                    windows.append({"hwnd": hwnd, "title": title})
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(enum_windows_proc), 0)
    return windows

def manage_window(hwnd: int, action: str) -> dict:
    """Perform action on window: minimize, maximize, restore, close, focus."""
    if ctypes.windll is None:
        return {"error": "Non-Windows platform"}

    user32 = ctypes.windll.user32
    action = action.lower()
    if action == "minimize":
        user32.ShowWindow(hwnd, SW_SHOWMINIMIZED)
    elif action == "maximize":
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
    elif action == "restore":
        user32.ShowWindow(hwnd, SW_RESTORE)
    elif action == "close":
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    elif action == "focus":
        user32.SetForegroundWindow(hwnd)
    else:
        return {"error": f"Invalid action '{action}'. Valid: minimize, maximize, restore, close, focus"}
    return {"success": True, "action": action, "hwnd": hwnd}
