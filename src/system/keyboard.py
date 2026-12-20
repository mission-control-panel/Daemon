from __future__ import annotations
import logging
from pynput.keyboard import Controller, Key, KeyCode

logger = logging.getLogger(__name__)

def key_combo(keys: list[str]) -> dict:
    """Send a sequence of key presses, including special keys."""
    try:
        keyboard = Controller()
        
        def parse_key(k: str):
            if k.startswith('Key.'):
                return getattr(Key, k[4:])
            elif len(k) == 1: # Regular character
                return k
            elif k.startswith('KeyCode.'):
                return getattr(KeyCode, k[8:])
            else:
                raise ValueError(f"Unknown key format: {k}")

        parsed_keys = [parse_key(k) for k in keys]
        
        # Simulate press and release for each key in sequence
        for key in parsed_keys:
            keyboard.press(key)
            keyboard.release(key)
            
        return {"success": True, "keys_pressed": keys}
    except Exception as e:
        return {"error": str(e)}
