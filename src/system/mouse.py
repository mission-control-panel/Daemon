from __future__ import annotations
import logging
from pynput.mouse import Controller, Button

logger = logging.getLogger(__name__)

def mouse_scroll(dx: int, dy: int) -> dict:
    """Scroll mouse horizontally (dx) and vertically (dy)."""
    try:
        mouse = Controller()
        mouse.scroll(dx, dy)
        return {"success": True, "dx": dx, "dy": dy}
    except Exception as e:
        return {"error": str(e)}

def mouse_drag(start_x: int, start_y: int, end_x: int, end_y: int, button: str = "left") -> dict:
    """Drag mouse from start coordinate to end coordinate."""
    try:
        mouse = Controller()
        btn = Button.right if button.lower() == "right" else Button.left
        mouse.position = (start_x, start_y)
        mouse.press(btn)
        mouse.position = (end_x, end_y)
        mouse.release(btn)
        return {"success": True, "start": (start_x, start_y), "end": (end_x, end_y)}
    except Exception as e:
        return {"error": str(e)}
