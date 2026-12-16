# tests/test_quota_backoff.py
"""Quota/empty-turn classification + autonomous backoff (Dec-13 log storm)."""
from unittest.mock import MagicMock

from src.llm.opencode_worker import classify_turn_error


def test_classify_quota_error():
    err = "AI.Error: Free usage limit reached. Free models work in OpenCode"
    assert classify_turn_error(err) == "quota_exceeded"


def test_classify_other_provider_error_and_none():
    assert classify_turn_error("connection reset by peer") == "provider_error"
    assert classify_turn_error(None) == "parse_failed"
    assert classify_turn_error("") == "parse_failed"


def test_poll_captures_turn_error(monkeypatch):
    from src.llm import opencode_worker as ow
    from src.llm.opencode_worker import OpencodeWorker

    worker = OpencodeWorker.__new__(OpencodeWorker)
    worker._server_url = "http://127.0.0.1:4096"
    items = [{
        "type": "assistant",
        "content": [],
        "time": {"created": 1000, "completed": 2000},
        "error": {"message": "Free usage limit reached"},
    }]
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"data": items}
    monkeypatch.setattr(ow.requests, "get", lambda *a, **k: resp)
    text, complete = worker._poll_assistant_text("ses_x", 0)
    assert text == "" and complete is True
    assert "Free usage limit" in worker._last_turn_error


def test_quota_error_does_not_reset_session_manager(safe_pet_window):
    pw = safe_pet_window
    pw._llm_provider = "opencode"
    pw._autonomous_query_pending = True
    manager = MagicMock()
    pw._interactive_session_manager = manager
    pw._on_opencode_error("quota_exceeded")
    manager.reset.assert_not_called()


def test_timeout_error_resets_session_manager(safe_pet_window):
    pw = safe_pet_window
    pw._llm_provider = "opencode"
    pw._autonomous_query_pending = True
    manager = MagicMock()
    pw._interactive_session_manager = manager
    pw._on_opencode_error("timeout")
    manager.reset.assert_called_once()


def test_repeated_failures_back_off_autonomous(safe_pet_window):
    pw = safe_pet_window
    pw._llm_provider = "opencode"
    pw._response_manager = MagicMock()
    pw._response_manager.remaining.return_value = 5
    pw._opencode_enabled = True
    for _ in range(2):
        pw._autonomous_query_pending = True
        pw._on_opencode_error("quota_exceeded")
    assert pw._should_fire_autonomous("boredom") is False


def test_successful_dispatch_clears_failure_streak(safe_pet_window):
    pw = safe_pet_window
    pw._llm_provider = "opencode"
    pw._autonomous_query_pending = True
    pw._on_opencode_error("quota_exceeded")
    pw._on_opencode_error("quota_exceeded")
    assert getattr(pw, "_llm_failure_streak", 0) >= 2
    pw._dispatch_structured({"dialogue": "hello meat", "action": "idle"})
    assert pw._llm_failure_streak == 0
