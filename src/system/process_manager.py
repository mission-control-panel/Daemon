from __future__ import annotations
import logging
import os
import subprocess
import json

logger = logging.getLogger(__name__)

def list_processes() -> list[dict]:
    """List running processes with PID, name, and memory usage if possible."""
    procs = []
    try:
        import psutil
        for p in psutil.process_iter(['pid', 'name', 'memory_info']):
            try:
                info = p.info
                procs.append({
                    "pid": info.get("pid"),
                    "name": info.get("name"),
                    "rss_mb": round((info.get("memory_info").rss if info.get("memory_info") else 0) / (1024 * 1024), 2)
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except ImportError:
        # Fallback to tasklist on Windows
        try:
            output = subprocess.check_output(["tasklist", "/FO", "CSV"], text=True, errors="ignore")
            lines = output.strip().splitlines()
            if len(lines) > 1:
                for line in lines[1:]:
                    parts = line.strip('"').split('","')
                    if len(parts) >= 2:
                        procs.append({"pid": None, "name": parts[0], "rss_mb": None})
        except Exception as e:
            logger.error("Failed to list processes via tasklist: %s", e)
    return procs[:100]  # limit to 100

def kill_process(pid: int | None = None, name: str | None = None) -> dict:
    """Terminate a process by PID or name."""
    try:
        import psutil
        if pid is not None:
            p = psutil.Process(pid)
            p.terminate()
            return {"success": True, "message": f"Terminated process PID {pid}"}
        elif name is not None:
            killed = 0
            for p in psutil.process_iter(['pid', 'name']):
                if p.info.get('name', '').lower() == name.lower():
                    p.terminate()
                    killed += 1
            return {"success": True, "message": f"Terminated {killed} processes matching '{name}'"}
    except ImportError:
        if pid is not None:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
            return {"success": True, "message": f"Killed PID {pid} via taskkill"}
        elif name is not None:
            subprocess.run(["taskkill", "/IM", name, "/F"], capture_output=True)
            return {"success": True, "message": f"Killed name '{name}' via taskkill"}
    return {"success": False, "error": "No PID or name provided"}
