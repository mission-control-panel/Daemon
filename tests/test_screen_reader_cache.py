# tests/test_screen_reader_cache.py
from __future__ import annotations
from unittest.mock import patch, MagicMock
import sys


def test_value_pattern_id_is_10002():
    """audit 13: ValuePattern is 10002, not 10018 (LegacyIAccessible)."""
    from src.system.screen_reader import _walk_for_text

    seen = []

    class _Pattern:
        CurrentValue = "a sufficiently long value"

    class _Element:
        def GetCurrentPattern(self, pid):
            seen.append(pid)
            return _Pattern() if pid == 10002 else None

    result = _walk_for_text(None, _Element())
    assert result == "a sufficiently long value"
    assert 10002 in seen
    assert 10018 not in seen


def test_prefetch_empty_does_not_cache():
    from src.system.screen_reader import prefetch_uia, get_cached_uia, clear_uia_cache

    clear_uia_cache()
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader.get_text_via_uia", return_value=""):
            with patch("src.system.screen_reader.get_text_via_wm_gettext", return_value=""):
                prefetch_uia()
            assert get_cached_uia() is None


def test_cache_keyed_by_foreground_window():
    from src.system.screen_reader import prefetch_uia, get_cached_uia, clear_uia_cache

    clear_uia_cache()
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader._foreground_key", return_value=(1, "Window A")):
            with patch("src.system.screen_reader.get_text_via_uia", return_value="Text A"):
                prefetch_uia()
        with patch("src.system.screen_reader._foreground_key", return_value=(2, "Window B")):
            assert get_cached_uia() is None


def test_prefetch_stores_text():
    """Test that prefetch_uia stores text in cache."""
    from src.system.screen_reader import (
        prefetch_uia,
        get_cached_uia,
        clear_uia_cache,
        get_text_via_uia,
        get_text_via_wm_gettext,
    )

    clear_uia_cache()
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader.get_text_via_uia", return_value="Hello UIA"):
            prefetch_uia()
            cached = get_cached_uia()
            assert cached == "Hello UIA"


def test_cached_returns_within_ttl():
    """Test that get_cached_uia returns cached text within TTL."""
    from src.system.screen_reader import (
        prefetch_uia,
        get_cached_uia,
        clear_uia_cache,
        _CACHE_TTL_SECONDS,
    )

    clear_uia_cache()
    
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader.time.time", return_value=1000.0):
            with patch("src.system.screen_reader.get_text_via_uia", return_value="Test Text"):
                prefetch_uia()
            cached = get_cached_uia()
            assert cached == "Test Text"


def test_cache_expires_after_ttl():
    """Test that get_cached_uia returns None when cache expires."""
    from src.system.screen_reader import (
        prefetch_uia,
        get_cached_uia,
        clear_uia_cache,
        _CACHE_TTL_SECONDS,
    )

    clear_uia_cache()
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader.time.time", return_value=1000.0):
            with patch("src.system.screen_reader.get_text_via_uia", return_value="Expiring Text"):
                prefetch_uia()
    
    with patch("src.system.screen_reader.time.time", return_value=1000.0 + _CACHE_TTL_SECONDS + 1.0):
        cached = get_cached_uia()
        assert cached is None


def test_cache_returned_via_get_foreground_text_delta():
    """Test that get_foreground_text_delta returns cached text when fresh."""
    from src.system.screen_reader import (
        prefetch_uia,
        get_foreground_text_delta,
        clear_uia_cache,
        clear_screen_cache,
    )

    clear_uia_cache()
    clear_screen_cache()
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader.time.time", return_value=1000.0):
            with patch("src.system.screen_reader.get_text_via_uia", return_value="Cached Delta"):
                prefetch_uia()
            result = get_foreground_text_delta()
            assert result == "Cached Delta"


def test_mcp_screen_context_bypasses_delta_hash():
    """Audit smaller: behavior-tick delta reads must not make the MCP
    get_screen_context tool return '[Screen unchanged]'."""
    from types import SimpleNamespace

    from src.mcp_server import _handle_get_screen_context
    from src.system.screen_reader import (
        get_foreground_text_delta,
        clear_screen_cache,
        clear_uia_cache,
    )

    clear_uia_cache()
    clear_screen_cache()
    thread = SimpleNamespace(
        _config={"allow_window_management": True}, _features={}
    )
    with patch("src.system.screen_reader.get_cached_uia", return_value="hello screen"):
        with patch("src.system.screen_reader.get_browser_url_via_uia", return_value=""):
            assert get_foreground_text_delta() == "hello screen"
            assert get_foreground_text_delta() == "[Screen unchanged]"
            result = _handle_get_screen_context(thread)
    text = result["content"][0]["text"]
    assert "hello screen" in text
    assert "[Screen unchanged]" not in text


def test_cache_expires_then_refetches():
    """Test that after cache expires, fresh text is retrieved."""
    from src.system.screen_reader import (
        prefetch_uia,
        get_foreground_text_delta,
        clear_uia_cache,
        clear_screen_cache,
        _CACHE_TTL_SECONDS,
    )

    clear_uia_cache()
    clear_screen_cache()

    # First fetch
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader.time.time", return_value=1000.0):
            with patch("src.system.screen_reader.get_text_via_uia", return_value="First"):
                prefetch_uia()
            result1 = get_foreground_text_delta()
            assert result1 == "First"

    # Clear cache and verify fresh fetch
    clear_uia_cache()
    with patch.object(sys, "platform", "win32"):
        with patch("src.system.screen_reader.time.time", return_value=1000.0):
            with patch("src.system.screen_reader.get_text_via_uia", return_value="New"):
                result2 = get_foreground_text_delta()
                assert result2 == "New"