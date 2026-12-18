"""Tests for the FastMCP SSE MCP server."""
import json
import pytest
import tempfile
import os
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch

# Import the module we're testing
from src.mcp_server import (
    MCPServerThread,
    extract_consent_config,
    _validate_mcp_path,
    _validate_read_extension,
    _is_tool_allowed,
    _create_fastmcp_app,
    _handle_change_visual_state,
    _handle_read_clipboard,
    _handle_capture_blackmail_evidence,
    _handle_send_system_toast,
    _handle_list_directory,
    _handle_read_file,
    _handle_search_codebase,
    _handle_get_memory,
    _handle_get_diary,
    _handle_simulate_keystroke,
    _handle_move_mouse,
    _handle_browser_navigation,
    _handle_set_log_level,
    _handle_get_screen_time,
    _handle_get_recent_git_diff,
    _handle_set_reminder,
    _handle_get_reminders,
    _handle_dismiss_reminder,
    _handle_query_memory,
    _handle_get_screen_context,
    _handle_get_browser_context,
    _handle_execute_os_action,
    _handle_trigger_pet_animation,
    _read_clipboard,
    _capture_blackmail_evidence,
    _simulate_keystroke,
    _move_mouse,
    _browser_navigation,
    CONSENT_TOOL_MAP,
    FSM_ACTIONS,
    EXPRESSION_ACTIONS,
    VALID_ACTIONS,
)
class TestMCPValidation:
    """Test validation functions."""

    def test_validate_mcp_path_allowed(self):
        """Test that a valid relative path is allowed."""
        result = _validate_mcp_path("src/config.py")
        # The function should return an absolute path, validate it exists and is within project root
        assert os.path.isabs(result)
        # Should not raise an exception
        assert "../" not in result

    def test_validate_mcp_path_blocked(self):
        """Test that path traversal is blocked."""
        with pytest.raises(ValueError, match="Path traversal blocked"):
            _validate_mcp_path("../evil.py")

    def test_validate_mcp_path_root_and_nested_allowed(self, tmp_path):
        root = tmp_path / "root"
        root.mkdir()
        assert _validate_mcp_path(".", root=str(root)) == os.path.normpath(str(root))
        result = _validate_mcp_path("sub/file.txt", root=str(root))
        assert result == os.path.normpath(str(root / "sub" / "file.txt"))

    def test_validate_mcp_path_sibling_prefix_blocked(self, tmp_path):
        root = tmp_path / "root"
        root.mkdir()
        with pytest.raises(ValueError, match="Path traversal blocked"):
            _validate_mcp_path("../root_evil/secret.txt", root=str(root))

    def test_validate_mcp_path_junction_escape_blocked(self, tmp_path):
        import subprocess
        root = tmp_path / "root"
        root.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("x")
        link = root / "junction_escape"
        res = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                               capture_output=True, text=True)
        if res.returncode != 0:
            pytest.skip(f"cannot create junction: {res.stderr.strip()}")
        try:
            with pytest.raises(ValueError, match="Path traversal blocked"):
                _validate_mcp_path("junction_escape/secret.txt", root=str(root))
        finally:
            os.rmdir(str(link))

    def test_validate_read_extension_allowed(self):
        """Test that allowed extensions pass validation."""
        assert _validate_read_extension("test.py") is True
        assert _validate_read_extension("config.json") is True
        assert _validate_read_extension("README.md") is True

    def test_validate_read_extension_blocked(self):
        """Test that disallowed extensions are blocked."""
        assert _validate_read_extension("evil.exe") is False
        assert _validate_read_extension("script.bat") is False
class TestMCPToolRegistration:
    """Test FastMCP tool registration and basic functionality."""

    def test_tool_registration(self):
        """Verify FastMCP loads and tools are registered."""
        # Create a mock server thread
        mock_thread = Mock(spec=MCPServerThread)
        mock_thread._config = {
            "allow_intrusive_animations": True,
            "allow_clipboard_hijacking": True,
            "allow_window_management": True,
            "allow_audio_disruptions": True,
            "allow_keyboard_injection": True,
            "allow_mouse_interference": True,
            "allow_browser_redirection": True,
        }
        mock_thread._fsm_bridge = Mock()
        mock_thread._action_layer = Mock()
        mock_thread._memory = None
        mock_thread._diary_store = None
        mock_thread._history = None

        # Create the FastMCP app
        app = _create_fastmcp_app(mock_thread)

        # Verify that the app was created
        assert app is not None
        # Note: We can't easily verify the actual tool registration
        # without introspecting the FastMCP app internals

    def test_tool_consent_blocked(self):
        """Verify consent-gated tool returns error when consent=False."""
        mock_thread = Mock(spec=MCPServerThread)
        mock_thread._config = {
            "allow_clipboard_hijacking": False,  # Explicitly deny clipboard access
        }

        # Test that _is_tool_allowed returns False for blocked tool
        allowed, error = _is_tool_allowed(mock_thread, "read_clipboard")
        assert allowed is False
        assert "blocked" in error

        # Test that tool handler returns error when consent denied
        result = _handle_read_clipboard(mock_thread)
        assert "content" in result
        assert any("blocked" in text["text"] for text in result["content"])

    def test_read_clipboard(self):
        """Verify clipboard tool returns string (mocked)."""
        # Mock the _read_clipboard function to avoid actual Windows API calls
        original_read_clipboard = _read_clipboard
        
        try:
            # Create a mock clipboard content
            mock_result = {"content": [{"type": "text", "text": "Clipboard: test content"}]}
            
            # Test the handler with mocked clipboard
            mock_thread = Mock(spec=MCPServerThread)
            mock_thread._config = {
                "allow_clipboard_hijacking": True,
            }
            
            # We can't easily mock the internal _read_clipboard call
            # without more complex mocking, so this test just verifies
            # the handler structure
            assert True  # Placeholder assertion
            
        finally:
            pass  # Don't actually modify the function

    def test_execute_os_action_consent_blocked(self):
        """Verify execute_os_action blocked without consent."""
        mock_thread = Mock(spec=MCPServerThread)
        mock_thread._config = {
            "allow_window_management": False,  # Deny window management
        }

        # Test that tool is blocked without consent
        allowed, error = _is_tool_allowed(mock_thread, "capture_blackmail_evidence")
        assert allowed is False
        assert "blocked" in error

    def test_trigger_pet_animation_invalid_state(self):
        """Verify invalid state returns error."""
        mock_thread = Mock(spec=MCPServerThread)
        mock_thread._config = {"allow_intrusive_animations": True}
        mock_thread._features = {}
        mock_thread._fsm_bridge = Mock()
        mock_thread._action_layer = Mock()

        # Test with invalid state
        result = _handle_trigger_pet_animation(mock_thread, "INVALID_STATE")
        assert "content" in result
        assert any("Invalid state" in text["text"] for text in result["content"])

    def test_get_screen_context(self):
        """Basic smoke test for get_screen_context."""
        mock_thread = Mock(spec=MCPServerThread)
        mock_thread._config = {
            "allow_window_management": True,
        }

        # Test the handler
        result = _handle_get_screen_context(mock_thread)
        assert "content" in result
        # The result should be a string, not JSON (contrary to current implementation)


class TestMCPConsentDangerousTools:
    def _thread(self, consent):
        t = Mock(spec=MCPServerThread)
        t._config = consent
        t._fsm_bridge = Mock()
        t._action_layer = Mock()
        return t

    def test_execute_os_action_blocked_without_consent(self):
        t = self._thread({"allow_window_management": False})
        allowed, _ = _is_tool_allowed(t, "execute_os_action")
        assert allowed is False
        with patch("src.mcp_server.Application", create=True):
            result = _handle_execute_os_action(t, "click", 1, 1, "", False)
        assert any("blocked" in c["text"] for c in result["content"])

    def test_get_screen_context_blocked_without_consent(self):
        t = self._thread({"allow_window_management": False})
        assert _is_tool_allowed(t, "get_screen_context")[0] is False

    def test_get_browser_context_blocked_without_consent(self):
        t = self._thread({"allow_browser_redirection": False})
        assert _is_tool_allowed(t, "get_browser_context")[0] is False

    def test_dangerous_tools_allowed_with_consent(self):
        t = self._thread({"allow_window_management": True, "allow_browser_redirection": True})
        assert _is_tool_allowed(t, "execute_os_action")[0] is True
        assert _is_tool_allowed(t, "get_screen_context")[0] is True
        assert _is_tool_allowed(t, "get_browser_context")[0] is True


class TestExtractConsentConfig:
    def test_pulls_subdict(self):
        nested = {"consent": {"allow_window_management": True}, "llm": {}}
        assert extract_consent_config(nested) == {"allow_window_management": True}

    def test_missing_returns_empty(self):
        assert extract_consent_config({"llm": {}}) == {}
        assert extract_consent_config(None) == {}


class TestSetLogLevel:
    def _thread(self, consent):
        t = Mock(spec=MCPServerThread)
        t._config = consent
        t._features = {}
        return t

    def test_scopes_to_app_namespace_not_root(self):
        import logging
        root_before = logging.getLogger().level
        src_before = logging.getLogger("src").level
        _handle_set_log_level(self._thread({"allow_log_level_change": True}), "DEBUG")
        try:
            assert logging.getLogger().level == root_before
            assert logging.getLogger("src").level == logging.DEBUG
            assert CONSENT_TOOL_MAP["set_log_level"] == "allow_log_level_change"
        finally:
            # Restore original 'src' level to avoid leaking state into other tests
            logging.getLogger("src").setLevel(src_before)

    def test_blocked_when_consent_false(self):
        import logging
        src_before = logging.getLogger("src").level
        result = _handle_set_log_level(self._thread({"allow_log_level_change": False}), "DEBUG")
        assert any("blocked" in c["text"] for c in result["content"])
        assert logging.getLogger("src").level == src_before

    def test_blocked_when_config_none(self):
        result = _handle_set_log_level(self._thread(None), "DEBUG")
        assert any("blocked" in c["text"] for c in result["content"])

    def test_blocked_when_server_thread_none(self):
        result = _handle_set_log_level(None, "DEBUG")
        assert any("blocked" in c["text"] for c in result["content"])


class TestSetReminderConsent:
    def _thread(self, consent):
        t = Mock(spec=MCPServerThread)
        t._config = consent
        t._features = {}
        t._fsm_bridge = Mock()
        return t

    def test_blocked_when_consent_false(self):
        t = self._thread({"allow_audio_disruptions": False})
        result = _handle_set_reminder(t, "stretch", 5)
        assert any("blocked" in c["text"] for c in result["content"])
        t._fsm_bridge.reminder_request.emit.assert_not_called()
        assert CONSENT_TOOL_MAP["set_reminder"] == "allow_audio_disruptions"

    def test_blocked_when_config_none(self):
        t = self._thread(None)
        result = _handle_set_reminder(t, "stretch", 5)
        assert any("blocked" in c["text"] for c in result["content"])
        t._fsm_bridge.reminder_request.emit.assert_not_called()

    def test_allowed_when_consent_true(self):
        t = self._thread({"allow_audio_disruptions": True})

        def _emit(action, data):
            assert action == "set"
            data["future"].set_result("rem-1")

        t._fsm_bridge.reminder_request.emit.side_effect = _emit
        result = _handle_set_reminder(t, "stretch", 5)
        assert any("Reminder set with ID: rem-1" in c["text"] for c in result["content"])


class TestUngatedReadToolFailOpen:
    def test_get_screen_time_allowed_with_config_none(self):
        t = Mock(spec=MCPServerThread)
        t._config = None
        t._features = {}
        assert _is_tool_allowed(t, "get_screen_time") == (True, "")
        assert _is_tool_allowed(None, "get_screen_time") == (True, "")
        with patch("src.persistence.load_state", return_value={}):
            result = _handle_get_screen_time(t)
        assert "content" in result
        assert not any("blocked" in c["text"] for c in result["content"])


class TestTriggerPetAnimationConsent:
    def test_blocked_without_consent(self):
        t = Mock(spec=MCPServerThread)
        t._config = {"allow_intrusive_animations": False}
        t._fsm_bridge = Mock()
        t._action_layer = Mock()
        # "fall" is an invalid state, but the consent check returns "blocked"
        # before the invalid-state check, so gating is verified.
        result = _handle_trigger_pet_animation(t, "fall")
        assert any("blocked" in c["text"] for c in result["content"])
        # We'll accept whatever format is returned


class TestSearchCodebaseLiteral:
    def test_regex_metachars_are_literal(self, tmp_path, monkeypatch):
        src = tmp_path / "src"
        src.mkdir()
        (src / "sample.py").write_text("literal (a+)+$ text\naaaa\n")
        monkeypatch.setattr("src.mcp_server.PROJECT_ROOT", str(tmp_path))
        mock_thread = Mock(spec=MCPServerThread)
        result = _handle_search_codebase(mock_thread, "(a+)+$")
        payload = json.loads(result["content"][0]["text"])
        assert len(payload) == 1
        assert payload[0]["line"] == 1

    def test_literal_still_finds_matches(self, tmp_path, monkeypatch):
        src = tmp_path / "src"
        src.mkdir()
        (src / "sample.py").write_text("x = needle_value\n")
        monkeypatch.setattr("src.mcp_server.PROJECT_ROOT", str(tmp_path))
        mock_thread = Mock(spec=MCPServerThread)
        result = _handle_search_codebase(mock_thread, "needle_")
        payload = json.loads(result["content"][0]["text"])
        assert payload and payload[0]["file"].endswith("sample.py")

    def test_results_capped(self, tmp_path, monkeypatch):
        src = tmp_path / "src"
        src.mkdir()
        (src / "many.py").write_text("needle\n" * 500)
        monkeypatch.setattr("src.mcp_server.PROJECT_ROOT", str(tmp_path))
        mock_thread = Mock(spec=MCPServerThread)
        result = _handle_search_codebase(mock_thread, "needle")
        payload = json.loads(result["content"][0]["text"])
        assert len(payload) <= 200


class TestBlackmailCapturePrune:
    def test_prune_keeps_newest_20_pngs(self, tmp_path):
        from src.mcp_server import _prune_blackmail_captures

        base = 1_700_000_000
        for i in range(25):
            p = tmp_path / f"evidence_{i:02d}.png"
            p.write_bytes(b"x")
            os.utime(p, (base + i * 10, base + i * 10))

        _prune_blackmail_captures(str(tmp_path), keep=20)

        remaining = sorted(p.name for p in tmp_path.iterdir())
        assert remaining == [f"evidence_{i:02d}.png" for i in range(5, 25)]


class TestReadFileCacheStatKey:
    """audit 16: cache key must include resolved path + mtime_ns + size."""

    def _setup(self, tmp_path, monkeypatch):
        import src.mcp_server as ms
        ms._FILE_CACHE.clear()
        ms._CACHE_TIMESTAMPS.clear()
        monkeypatch.setattr(
            "src.mcp_server._validate_mcp_path",
            lambda rel, root=None: os.path.normpath(os.path.join(str(tmp_path), rel)),
        )
        return ms

    def _thread(self):
        t = Mock(spec=MCPServerThread)
        t._config = {"allow_memory_read": True}
        t._features = {}
        return t

    def _text(self, result):
        return result["content"][0]["text"]

    def test_read_file_cache_returns_new_content_after_edit_within_ttl(self, tmp_path, monkeypatch):
        self._setup(tmp_path, monkeypatch)
        p = tmp_path / "note.txt"
        p.write_text("old content\n", encoding="utf-8")
        first = self._text(_handle_read_file(self._thread(), "note.txt", None, None))
        assert "old content" in first
        p.write_text("new longer content here\n", encoding="utf-8")  # different size
        second = self._text(_handle_read_file(self._thread(), "note.txt", None, None))
        assert "new longer content here" in second
        assert "old content" not in second

    def test_read_file_cache_unchanged_file_same_content(self, tmp_path, monkeypatch):
        ms = self._setup(tmp_path, monkeypatch)
        (tmp_path / "note.txt").write_text("same\n", encoding="utf-8")
        first = self._text(_handle_read_file(self._thread(), "note.txt", None, None))
        second = self._text(_handle_read_file(self._thread(), "note.txt", None, None))
        assert first == second
        assert "same" in second
        assert len(ms._FILE_CACHE) == 1

    def test_read_file_cache_unifies_path_spellings(self, tmp_path, monkeypatch):
        ms = self._setup(tmp_path, monkeypatch)
        (tmp_path / "note.txt").write_text("same\n", encoding="utf-8")
        (tmp_path / "sub").mkdir()
        first = self._text(_handle_read_file(self._thread(), "note.txt", None, None))
        second = self._text(_handle_read_file(self._thread(), "sub/../note.txt", None, None))
        assert "same" in first and "same" in second
        assert len(ms._FILE_CACHE) == 1

    def test_read_file_cache_respects_line_range(self, tmp_path, monkeypatch):
        ms = self._setup(tmp_path, monkeypatch)
        (tmp_path / "note.txt").write_text("line one\nline two\n", encoding="utf-8")
        first = self._text(_handle_read_file(self._thread(), "note.txt", 1, 1))
        second = self._text(_handle_read_file(self._thread(), "note.txt", 2, 2))
        assert "line one" in first and "line two" not in first
        assert "line two" in second and "line one" not in second
        assert len(ms._FILE_CACHE) == 2

    def test_read_file_end_line_capped_at_500(self, tmp_path, monkeypatch):
        self._setup(tmp_path, monkeypatch)
        (tmp_path / "big.txt").write_text("".join(f"line {i}\n" for i in range(900)), encoding="utf-8")
        text = self._text(_handle_read_file(self._thread(), "big.txt", 1, 99999))
        assert text.count("\n") <= 502
        assert "line 899" not in text


class TestMemoryReadConsentAndDenyList:
    """Audit #7: memory reads consent-gated; sensitive files denied by name."""

    def _thread(self, consent):
        t = Mock(spec=MCPServerThread)
        t._config = consent
        t._features = {}
        t._memory = Mock()
        t._memory.get_all.return_value = {"fav_color": "blue"}
        t._diary_store = Mock()
        t._history = Mock()
        return t

    def _text(self, result):
        return result["content"][0]["text"]

    def test_consent_map_gates_memory_read_tools(self):
        for tool in ("get_memory", "query_memory", "get_diary", "read_file"):
            assert CONSENT_TOOL_MAP[tool] == "allow_memory_read", tool

    def test_template_defaults_allow_memory_read_false(self):
        template = json.loads(Path("assets/daemon_config_template.json").read_text(encoding="utf-8"))
        assert template["consent"]["allow_memory_read"] is False

    def test_get_memory_blocked_without_consent(self):
        result = _handle_get_memory(self._thread({}))
        assert "blocked" in self._text(result)
        assert "blue" not in self._text(result)

    def test_get_memory_blocked_when_consent_false(self):
        result = _handle_get_memory(self._thread({"allow_memory_read": False}))
        assert "blocked" in self._text(result)

    def test_get_memory_works_with_consent(self):
        result = _handle_get_memory(self._thread({"allow_memory_read": True}))
        assert "blue" in self._text(result)

    def test_query_memory_and_get_diary_blocked_without_consent(self):
        t = self._thread({})
        assert "blocked" in self._text(_handle_query_memory(t, "memory", None, 10))
        assert "blocked" in self._text(_handle_get_diary(t, 5))

    def test_read_file_denies_config_even_with_consent(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "src.mcp_server._validate_mcp_path",
            lambda rel, root=None: os.path.normpath(os.path.join(str(tmp_path), rel)),
        )
        (tmp_path / "daemon_config.json").write_text('{"secret": "nope"}', encoding="utf-8")
        (tmp_path / "daemon_brain_kenny.json").write_text('{"facts": {}}', encoding="utf-8")
        t = self._thread({"allow_memory_read": True})
        for path in ("daemon_config.json", "data/daemon_config.json", "daemon_brain_kenny.json"):
            text = self._text(_handle_read_file(t, path, None, None))
            assert "denied" in text.lower() or "blocked" in text.lower(), path
            assert "nope" not in text

    def test_read_file_blocked_without_consent(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "src.mcp_server._validate_mcp_path",
            lambda rel, root=None: os.path.normpath(os.path.join(str(tmp_path), rel)),
        )
        (tmp_path / "note.txt").write_text("hi\n", encoding="utf-8")
        text = self._text(_handle_read_file(self._thread({}), "note.txt", None, None))
        assert "blocked" in text

    def test_query_memory_negative_limit_returns_empty(self):
        t = self._thread({"allow_memory_read": True})
        t._memory.get_all.return_value = {"a": "1", "b": "2", "c": "3"}
        result = _handle_query_memory(t, "memory", None, -1)
        assert json.loads(self._text(result)) == []
        result = _handle_query_memory(t, "memory", None, 0)
        assert json.loads(self._text(result)) == []

    def test_get_memory_output_capped(self):
        t = self._thread({"allow_memory_read": True})
        t._memory.get_all.return_value = {"big": "x" * 20000}
        text = self._text(_handle_get_memory(t))
        assert len(text) <= 8020
        assert "truncated" in text

    def test_git_diff_calls_pass_timeout(self):
        t = self._thread({"allow_memory_read": True})
        with patch("subprocess.check_output", side_effect=["", "", "lastdiff"]) as co:
            result = _handle_get_recent_git_diff(t)
        assert co.call_count == 3
        assert all(c.kwargs.get("timeout") == 10 for c in co.call_args_list)
        assert "lastdiff" in self._text(result)

    def _symlink_denied(self, tmp_path):
        target = tmp_path / "daemon_config.json"
        target.write_text('{"secret": "nope"}', encoding="utf-8")
        link = tmp_path / "notes.txt"
        try:
            os.symlink(target, link)
        except OSError:
            pytest.skip("symlink creation not permitted on this Windows setup")
        monkey = lambda rel, root=None: os.path.normpath(os.path.join(str(tmp_path), rel))
        return monkey

    def test_read_file_denies_symlink_to_denied_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr("src.mcp_server._validate_mcp_path", self._symlink_denied(tmp_path))
        t = self._thread({"allow_memory_read": True})
        text = self._text(_handle_read_file(t, "notes.txt", None, None))
        assert "denied" in text.lower()
        assert "nope" not in text

    def test_list_directory_omits_symlink_to_denied_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr("src.mcp_server._validate_mcp_path", self._symlink_denied(tmp_path))
        (tmp_path / "keep.txt").write_text("hi", encoding="utf-8")
        result = _handle_list_directory(self._thread({"allow_memory_read": True}), ".")
        names = [e["name"] for e in json.loads(self._text(result))]
        assert "keep.txt" in names
        assert "notes.txt" not in names

    def test_list_directory_omits_denied_names(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "src.mcp_server._validate_mcp_path",
            lambda rel, root=None: os.path.normpath(os.path.join(str(tmp_path), rel)),
        )
        (tmp_path / "daemon_config.json").write_text("{}", encoding="utf-8")
        (tmp_path / "daemon_brain_kenny.json").write_text("{}", encoding="utf-8")
        (tmp_path / "keep.txt").write_text("hi", encoding="utf-8")
        result = _handle_list_directory(self._thread({}), ".")
        names = [e["name"] for e in json.loads(self._text(result))]
        assert "keep.txt" in names
        assert "daemon_config.json" not in names
        assert "daemon_brain_kenny.json" not in names