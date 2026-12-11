# tests/test_ollama_manager.py
import pytest
from unittest.mock import patch, MagicMock
from src.llm.ollama_manager import OllamaManager


class TestOllamaManager:
    def test_status_changed_signal(self):
        mgr = OllamaManager()
        assert hasattr(mgr, "status_changed")

    def test_health_check_does_not_reset_retries_on_spawn(self):
        # TODO 11: _start_health_check reset _retries=0 on every spawn,
        # defeating the <3 cap in _retry_or_error -> infinite respawn loop.
        mgr = OllamaManager()
        mgr._retries = 2
        mgr._start_health_check()
        try:
            assert mgr._retries == 2
        finally:
            mgr._stop_health_timer()

    def test_retry_cap_emits_error_instead_of_respawning(self):
        mgr = OllamaManager()
        errors = []
        mgr.error_occurred.connect(errors.append)
        mgr._retries = 3
        mgr._retry_or_error()
        assert errors == ["ollama_crashed"]

    @patch("src.llm.ollama_manager.shutil.which", return_value=None)
    @patch.object(OllamaManager, "_is_ollama_running", return_value=False)
    def test_ollama_not_found(self, mock_health, mock_which):
        errors = []
        mgr = OllamaManager()
        mgr.error_occurred.connect(lambda e: errors.append(e))
        mgr.start()
        assert "ollama_not_found" in errors

    @patch("src.llm.ollama_manager.requests.get")
    def test_detects_already_running(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"models": []}
        mock_get.return_value = mock_resp
        statuses = []
        mgr = OllamaManager()
        mgr.status_changed.connect(lambda s: statuses.append(s))
        mgr.start()
        assert "ready" in statuses

    def test_stop_cleans_up(self):
        mgr = OllamaManager()
        with patch("src.llm.ollama_manager.requests.post") as mock_post:
            mock_post.return_value = MagicMock(status_code=200)
            mgr.stop()
        mock_post.assert_called_once()

    @patch("src.llm.ollama_manager.requests.post")
    def test_stop_does_not_terminate_external_server(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200)
        mgr = OllamaManager()
        mgr.stop()
        assert mgr._owns_process is False

    @patch("src.llm.ollama_manager.requests.get")
    def test_readiness_uses_configured_server_and_validates_tags(self, mock_get):
        response = MagicMock(status_code=200)
        response.json.return_value = {"models": []}
        mock_get.return_value = response
        mgr = OllamaManager(ollama_url="http://localhost:9999/")
        assert mgr._is_ollama_running() is True
        mock_get.assert_called_once_with("http://localhost:9999/api/tags", timeout=3)

    @patch("src.llm.ollama_manager.requests.post")
    def test_warm_model_classifies_oom(self, mock_post):
        response = MagicMock(status_code=500, text="CUDA out of memory")
        mock_post.return_value = response
        errors = []
        mgr = OllamaManager()
        mgr.error_occurred.connect(errors.append)
        mgr._warm_model()
        assert errors == ["ollama_oom"]
