from __future__ import annotations
import logging
import ctypes
import os

logger = logging.getLogger(__name__)

def power_action(action: str) -> dict:
    """Perform power action: sleep, hibernate, restart, shutdown."""
    action = action.lower()
    if action == "sleep":
        ctypes.windll.kernel32.SetSuspendState(False, False, False)
        return {"success": True, "action": "sleep"}
    elif action == "hibernate":
        ctypes.windll.kernel32.SetSuspendState(True, False, False)
        return {"success": True, "action": "hibernate"}
    elif action == "restart":
        os.system("shutdown /r /t 0")
        return {"success": True, "action": "restart"}
    elif action == "shutdown":
        os.system("shutdown /s /t 0")
        return {"success": True, "action": "shutdown"}
    else:
        return {"error": f"Invalid action '{action}'. Valid: sleep, hibernate, restart, shutdown"}