# src/system/ffmpeg_locator.py
"""Locate an ffmpeg executable: DAEMON_FFMPEG env, bundled bin/, then PATH."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def _bundled_dirs() -> list[str]:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    exe_dir = Path(sys.executable).resolve().parent
    return [str(root / "bin"), str(exe_dir / "bin")]


def find_ffmpeg(search_dirs: list[str] | None = None) -> str | None:
    env = os.environ.get("DAEMON_FFMPEG")
    if env:
        return env
    for directory in _bundled_dirs() if search_dirs is None else search_dirs:
        candidate = Path(directory) / "ffmpeg.exe"
        if candidate.exists():
            return str(candidate)
        candidate = Path(directory) / "ffmpeg"
        if candidate.exists():
            return str(candidate)
    return shutil.which("ffmpeg")
