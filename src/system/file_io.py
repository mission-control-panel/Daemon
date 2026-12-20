from __future__ import annotations
import logging
import os
import shutil
from src.utils.security import is_safe_write_path

logger = logging.getLogger(__name__)

def write_file(file_path: str, content: str) -> dict:
    """Write content to a file in the safe data directory."""
    if not is_safe_write_path(file_path):
        return {"error": "File path outside data directory is denied"}
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)
        return {"success": True, "message": f"Wrote {len(content)} bytes to {file_path}"}
    except Exception as e:
        return {"error": str(e)}

def copy_file(src_path: str, dst_path: str) -> dict:
    """Copy a file from the project root to the safe data directory."""
    if not is_safe_write_path(dst_path):
        return {"error": "Destination path outside data directory is denied"}
    try:
        shutil.copy2(src_path, dst_path)
        return {"success": True, "message": f"Copied {src_path} to {dst_path}"}
    except Exception as e:
        return {"error": str(e)}

def delete_file(file_path: str) -> dict:
    """Delete a file from the safe data directory."""
    if not is_safe_write_path(file_path):
        return {"error": "File path outside data directory is denied"}
    try:
        os.remove(file_path)
        return {"success": True, "message": f"Deleted {file_path}"}
    except Exception as e:
        return {"error": str(e)}
