"""Tests for the get_activity_metrics MCP tool and its samplers."""
import json
from unittest.mock import patch

import pytest


def test_percent_busy_math():
    from src.system.activity_metrics import _percent_busy
    # idle 50 of total 400 -> 87.5% busy
    assert _percent_busy((100, 100, 100), (150, 300, 300)) == 87.5
    # no elapsed time -> None (caller keeps previous/no value)
    assert _percent_busy((100, 100, 100), (100, 100, 100)) is None
    # all idle -> 0.0 (kernel time includes idle on Windows)
    assert _percent_busy((0, 0, 0), (400, 400, 0)) == 0.0


def test_get_system_metrics_shape():
    from src.system.activity_metrics import get_system_metrics
    metrics = get_system_metrics()
    assert set(metrics) == {
        "cpu_percent", "memory_percent", "memory_used_mb", "memory_total_mb",
        "process_memory_mb", "uptime_seconds", "disk_free_mb",
    }
    for value in metrics.values():
        assert value is None or isinstance(value, (int, float))
    if metrics["memory_percent"] is not None:
        assert 0.0 <= metrics["memory_percent"] <= 100.0
    import os
    if os.name == "nt":
        # These samplers must actually work on Windows (cpu may be None on
        # the very first sample, which only establishes the baseline).
        assert metrics["process_memory_mb"] is not None
        assert metrics["uptime_seconds"] is not None
        assert metrics["disk_free_mb"] is not None
        assert metrics["memory_percent"] is not None


def test_apm_split_key_click_rates(qapp):
    from src.system.apm_worker import APMWorker
    worker = APMWorker()
    for _ in range(3):
        worker._record("key")
    for _ in range(2):
        worker._record("click")
    assert worker.keystrokes_per_minute == 3
    assert worker.clicks_per_minute == 2


def test_activity_metrics_handler_merges_sources():
    from types import SimpleNamespace
    from src.mcp_server import _handle_get_activity_metrics

    stub = SimpleNamespace(_activity_provider=lambda: {"apm": 42, "idle_seconds": 3.5})
    with patch("src.system.activity_metrics.get_system_metrics",
               return_value={"cpu_percent": 12.5, "memory_percent": 55.0}), \
         patch("src.persistence.load_state",
               return_value={"screen_time": {"code": 10}}):
        result = _handle_get_activity_metrics(stub)

    payload = json.loads(result["content"][0]["text"])
    assert payload["activity"]["apm"] == 42
    assert payload["system"]["cpu_percent"] == 12.5
    assert payload["screen_time"] == {"code": 10}


def test_activity_metrics_handler_without_provider():
    from types import SimpleNamespace
    from src.mcp_server import _handle_get_activity_metrics

    stub = SimpleNamespace()  # no _activity_provider attribute
    with patch("src.system.activity_metrics.get_system_metrics", return_value={}), \
         patch("src.persistence.load_state", return_value={}):
        result = _handle_get_activity_metrics(stub)

    payload = json.loads(result["content"][0]["text"])
    assert payload["system"] == {}
    assert "activity" not in payload
    assert payload["screen_time"] == {}
