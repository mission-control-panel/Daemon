"""Live machine-usage sampling for the get_activity_metrics MCP tool.

Stdlib ctypes only (no psutil dependency). Every metric fails soft to
None so one broken counter never sinks the whole snapshot.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import threading

_lock = threading.Lock()
_last_cpu_times: tuple[int, int, int] | None = None  # (idle, kernel, user) in 100ns units


def _percent_busy(prev: tuple[int, int, int], cur: tuple[int, int, int]) -> float | None:
    """Busy % between two GetSystemTimes samples (kernel time includes idle)."""
    idle_delta = cur[0] - prev[0]
    total_delta = (cur[1] + cur[2]) - (prev[1] + prev[2])
    if total_delta <= 0:
        return None
    busy = 100.0 * (1.0 - idle_delta / total_delta)
    return round(max(0.0, min(100.0, busy)), 1)


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]


def _filetime_value(ft: _FileTime) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def _cpu_percent() -> float | None:
    global _last_cpu_times
    idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    now = (_filetime_value(idle), _filetime_value(kernel), _filetime_value(user))
    with _lock:
        prev = _last_cpu_times
        _last_cpu_times = now
    if prev is None:
        return None  # first call only establishes the baseline
    return _percent_busy(prev, now)


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _memory_metrics() -> tuple[float | None, int | None, int | None]:
    """(load %, used MB, total MB) via GlobalMemoryStatusEx."""
    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None, None, None
    total_mb = status.ullTotalPhys // (1024 * 1024)
    used_mb = (status.ullTotalPhys - status.ullAvailPhys) // (1024 * 1024)
    return float(status.dwMemoryLoad), int(used_mb), int(total_mb)


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _process_memory_mb() -> int | None:
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    # GetCurrentProcess returns a pseudo-handle (-1) that default c_int
    # restype truncates; declare signatures so the pointer survives intact.
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    ok = psapi.GetProcessMemoryInfo(
        kernel32.GetCurrentProcess(),
        ctypes.byref(counters),
        ctypes.sizeof(counters),
    )
    if not ok:
        return None
    return int(counters.WorkingSetSize // (1024 * 1024))


def get_system_metrics() -> dict:
    """Snapshot of machine usage: CPU %, memory, this process, uptime, disk.

    Every value is None when its counter is unavailable (non-Windows host,
    first CPU sample, API failure) — callers treat missing as unknown.
    """
    metrics: dict = {
        "cpu_percent": None,
        "memory_percent": None,
        "memory_used_mb": None,
        "memory_total_mb": None,
        "process_memory_mb": None,
        "uptime_seconds": None,
        "disk_free_mb": None,
    }
    if os.name != "nt":
        return metrics
    try:
        metrics["cpu_percent"] = _cpu_percent()
    except Exception:
        pass
    try:
        pct, used, total = _memory_metrics()
        metrics["memory_percent"] = pct
        metrics["memory_used_mb"] = used
        metrics["memory_total_mb"] = total
    except Exception:
        pass
    try:
        metrics["process_memory_mb"] = _process_memory_mb()
    except Exception:
        pass
    try:
        ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        metrics["uptime_seconds"] = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
    except Exception:
        pass
    try:
        usage = shutil.disk_usage(os.path.abspath(os.sep))
        metrics["disk_free_mb"] = int(usage.free // (1024 * 1024))
    except Exception:
        pass
    return metrics
