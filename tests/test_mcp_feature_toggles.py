from unittest.mock import Mock

from src.mcp_server import _is_tool_allowed


def test_disabled_feature_blocks_tool():
    server = Mock()
    server._config = {}
    server._features = {"desktop_interaction": False}

    allowed, message = _is_tool_allowed(server, "vision_capture_screen")

    assert allowed is False
    assert "desktop_interaction" in message


def test_missing_feature_defaults_enabled():
    server = Mock()
    server._config = {}
    server._features = {}

    assert _is_tool_allowed(server, "uia_get_window_tree") == (True, "")


def test_gated_tool_denied_when_config_none():
    server = Mock()
    server._config = None
    server._features = {}

    allowed, message = _is_tool_allowed(server, "uia_get_window_tree")
    assert allowed is False
    assert "blocked" in message


def test_gated_tool_denied_when_server_none():
    allowed, message = _is_tool_allowed(None, "set_log_level")
    assert allowed is False
    assert "blocked" in message


def test_ungated_tool_allowed_when_server_and_config_none():
    assert _is_tool_allowed(None, "get_screen_time") == (True, "")


def test_none_features_does_not_crash():
    server = Mock()
    server._config = {}
    server._features = None

    assert _is_tool_allowed(server, "uia_get_window_tree") == (True, "")
