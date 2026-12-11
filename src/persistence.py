from __future__ import annotations
import itertools
import json
import logging
import os
import threading
from src.constants import STATE_PATH

logger = logging.getLogger(__name__)

_DEFAULTS = {"mood": 0, "interactions": 0, "runtime_seconds": 0, "skill_greeted": False, "first_run_done": False, "screen_time": {}, "screen_time_date": ""}
_DEFAULT_PATH = STATE_PATH
_TMP_COUNTER = itertools.count()


def _unique_tmp(path: str) -> str:
    return f"{path}.tmp.{os.getpid()}.{threading.get_ident()}.{next(_TMP_COUNTER)}"


def _write_atomic(path: str, data: dict) -> None:
    tmp = _unique_tmp(path)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    # Refresh .bak from the new main (copy, never move): main exists at
    # every instant, so a crash mid-save keeps one good file.
    bak_tmp = _unique_tmp(path + ".bak")
    try:
        with open(bak_tmp, "wb") as f:
            f.write(open(path, "rb").read())
            f.flush()
            os.fsync(f.fileno())
        os.replace(bak_tmp, path + ".bak")
    finally:
        try:
            os.unlink(bak_tmp)
        except OSError:
            pass


def save_state(state: dict, path: str = _DEFAULT_PATH) -> None:
    try:
        _write_atomic(path, state)
        logger.info("State saved to %s: mood=%s, interactions=%d, runtime=%ds",
                    path, state.get("mood"), state.get("interactions"), state.get("runtime_seconds"))
    except Exception as e:
        logger.warning("Failed to save state to %s: %s", path, e)


def _load_one(path: str) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    result = dict(_DEFAULTS)
    result.update({k: data[k] for k in _DEFAULTS if k in data})
    return result


def load_state(path: str = _DEFAULT_PATH) -> dict:
    loaded = _load_one(path)
    if loaded is None:
        loaded = _load_one(path + ".bak")
    if loaded is None:
        logger.debug("State file not found; using defaults: %s", path)
        return dict(_DEFAULTS)
    return loaded
