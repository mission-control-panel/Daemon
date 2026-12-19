# tests/test_ollama_worker.py
import unittest

import pytest
from unittest.mock import patch, MagicMock
from src.llm.ollama_worker import OllamaWorker

class TestOllamaWorker:
    @pytest.fixture(autouse=True)
    def _offline_mcp(self, monkeypatch):
        # Hermetic: _ensure_tools() must never dial the live MCP port 4097.
        # Force the offline fallback schema (build_client -> no live schema).
        client = MagicMock()
        client.get_tool_schema.return_value = None
        monkeypatch.setattr("src.llm.mcp_client.build_client", lambda: client)

    @patch("src.llm.ollama_worker.requests.post")
    def test_response_ready_emitted_on_success(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"role": "assistant", "content": '[{"dialogue": "hello", "thought": "hi", "type": "observation", "priority": 3}]'}
        }
        mock_post.return_value = mock_resp

        results = []
        worker = OllamaWorker(prompt="test prompt", pet_id="kenny")
        worker.response_ready.connect(lambda items: results.append(items))
        worker.run()
        assert len(results) == 1
        assert results[0][0]["dialogue"] == "hello"

    def test_tool_call_requested_signal(self):
        worker = OllamaWorker(prompt="test", pet_id="kenny")
        assert hasattr(worker, "tool_call_requested")

    @patch("src.llm.ollama_worker.requests.post")
    def test_retry_after_garbage_reply_sends_second_chat(self, mock_post):
        # audit 8: no-tools path leaves messages at len 1; retry wrote
        # messages[1] -> IndexError, second chat never sent.
        def resp(content):
            r = MagicMock(status_code=200)
            r.json.return_value = {"message": {"role": "assistant", "content": content}}
            return r
        mock_post.side_effect = [
            resp("..."),
            resp('[{"dialogue": "hello", "thought": "hi", "type": "observation", "priority": 3}]'),
        ]
        results = []
        worker = OllamaWorker(prompt="test prompt", pet_id="kenny")
        worker.response_ready.connect(lambda items: results.append(items))
        worker.run()
        assert mock_post.call_count == 2
        assert len(results) == 1
        assert results[0][0]["dialogue"] == "hello"

    @patch("src.llm.ollama_worker.requests.post")
    def test_handles_tool_calls_and_returns_content(self, mock_post):
        mock_resp1 = MagicMock()
        mock_resp1.status_code = 200
        mock_resp1.json.return_value = {
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "function": {"name": "change_visual_state", "arguments": {"action": "shake"}}
                }]
            }
        }
        mock_resp2 = MagicMock()
        mock_resp2.status_code = 200
        mock_resp2.json.return_value = {
            "message": {
                "role": "assistant",
                "content": '[{"dialogue": "done", "thought": "ok", "type": "observation", "priority": 3}]'
            }
        }
        mock_post.side_effect = [mock_resp1, mock_resp2]

        results = []
        worker = OllamaWorker(prompt="test", pet_id="kenny", is_autonomous=True)
        worker.response_ready.connect(lambda items: results.append(items))
        worker.run()
        assert len(results) == 1
        assert results[0][0]["dialogue"] == "done"

    @patch("src.llm.ollama_worker.requests.post")
    def test_http_error_emits_error(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = "Internal Server Error"
        mock_post.return_value = mock_resp

        errors = []
        worker = OllamaWorker(prompt="test", pet_id="kenny")
        worker.error_occurred.connect(lambda e: errors.append(e))
        worker.run()
        assert any("parse_failed" in e for e in errors)

    @patch("src.llm.ollama_worker.requests.post")
    def test_abort_stops_execution(self, mock_post):
        worker = OllamaWorker(prompt="test", pet_id="kenny")
        worker.abort()
        worker.run()
        mock_post.assert_not_called()

    @patch("src.llm.ollama_worker.requests.post")
    def test_unsupported_tools_recover_with_degraded_no_tool_request(self, mock_post):
        unsupported = MagicMock(status_code=400, text="model does not support tools")
        recovered = MagicMock(status_code=200)
        recovered.json.return_value = {
            "message": {"role": "assistant", "content": '[{"dialogue":"offline","type":"observation"}]'}
        }
        mock_post.side_effect = [unsupported, recovered]
        worker = OllamaWorker(prompt="test", pet_id="kenny", is_autonomous=True)
        result = worker._chat_completion([{"role": "user", "content": "test"}])
        assert result and "offline" in result
        assert mock_post.call_args_list[1].kwargs["json"].get("tools") is None
        assert mock_post.call_args_list[1].kwargs["json"]["format"] == "json"

    @patch("src.llm.ollama_worker.requests.post")
    def test_tool_request_uses_context_large_enough_for_mcp_catalog(self, mock_post):
        response = MagicMock(status_code=200)
        response.json.return_value = {
            "message": {"role": "assistant", "content": "ok"}
        }
        mock_post.return_value = response

        worker = OllamaWorker(prompt="test", pet_id="kenny", is_autonomous=True)
        worker._chat_completion([{"role": "user", "content": "test"}])

        options = mock_post.call_args.kwargs["json"]["options"]
        assert options["num_ctx"] == 8192

    @patch("src.llm.ollama_worker.requests.post")
    def test_user_request_skips_mcp_tools(self, mock_post):
        response = MagicMock(status_code=200)
        response.json.return_value = {
            "message": {"role": "assistant", "content": "ok"}
        }
        mock_post.return_value = response

        worker = OllamaWorker(prompt="test", pet_id="kenny")
        worker._chat_completion([{"role": "user", "content": "test"}])

        payload = mock_post.call_args.kwargs["json"]
        assert "tools" not in payload
        assert payload["format"] == "json"
        assert all(message["role"] != "system" for message in payload["messages"])

    @patch("src.llm.ollama_worker.requests.post")
    def test_oom_error_is_explicit(self, mock_post):
        response = MagicMock(status_code=500, text="out of memory")
        mock_post.return_value = response
        errors = []
        worker = OllamaWorker(prompt="test", pet_id="kenny")
        worker.error_occurred.connect(errors.append)
        worker.run()
        assert "oom" in errors

    def test_tool_iterations_are_bounded(self):
        assert OllamaWorker.MAX_TOOL_ITERATIONS <= 4

    def test_parse_garbage_falls_back_to_freeform(self):
        worker = OllamaWorker(prompt="test", pet_id="kenny")
        result = worker._parse_response("   some free form text   ")
        assert result is not None
        assert result[0]["dialogue"] == "some free form text"
        assert result[0]["type"] == "observation"

    @patch("src.llm.ollama_worker.requests.post")
    def test_read_clipboard_signal(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "function": {"name": "read_clipboard", "arguments": {}}
                }]
            }
        }
        mock_resp2 = MagicMock()
        mock_resp2.status_code = 200
        mock_resp2.json.return_value = {
            "message": {
                "role": "assistant",
                "content": '[{"dialogue": "ok", "thought": "", "type": "observation", "priority": 3}]'
            }
        }
        mock_post.side_effect = [mock_resp, mock_resp2]

        signals = []
        worker = OllamaWorker(prompt="test", pet_id="kenny")
        worker.read_clipboard_requested.connect(lambda: signals.append("read"))
        worker.run()
        assert "read" in signals

    def test_normalize_item_variants(self):
        from src.llm.response_parsing import normalize_item as worker_normalize

        # Test 1: Chat message format (list of dicts)
        item1 = {
            "dialogue": [
                {"speaker": "You", "content": "hello"},
                {"speaker": "Me", "content": "how can I help?"}
            ],
            "action": ["spin"],
            "type": "observation"
        }
        res1 = worker_normalize(item1)
        assert res1["dialogue"] == "how can I help?"
        assert res1["action"] == "spin"
        assert res1["type"] == "observation"

        # Test 2: Standard dictionary format
        item2 = {
            "dialogue": "simple response",
            "action": "celebrate",
            "brain_update": {"user_nickname": "new name"}
        }
        res2 = worker_normalize(item2)
        assert res2["dialogue"] == "simple response"
        assert res2["action"] == "celebrate"
        assert res2["brain_update"] == {"user_nickname": "new name"}

    @patch("src.llm.ollama_worker.requests.post")
    def test_ollama_uses_tool_directive_without_opencode_skill(self, mock_post):
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {
            "message": {"role": "assistant", "content": "ok"}
        }
        mock_post.return_value = mock_resp

        worker = OllamaWorker(prompt="test", pet_id="kenny", is_autonomous=True)
        worker._ollama_model = "prompt-separation-test"
        worker._chat_completion([{"role": "user", "content": "test"}])

        messages = mock_post.call_args.kwargs["json"]["messages"]
        assert messages[0]["role"] == "system"
        assert "Available tools:" in messages[0]["content"]
        assert "Phonetics & Delivery" not in messages[0]["content"]


class TestGarbageFilterNickname(unittest.TestCase):
    def test_blacklisted_literal_now_kept(self):
        worker = OllamaWorker(prompt="hi", pet_id="kenny")
        items = [{"dialogue": "garbage meat", "thought": "finally talked to me"}]
        self.assertTrue(worker._filter_garbage_items(items))
        self.assertEqual(len(items), 1)

    def test_pure_punctuation_still_dropped(self):
        worker = OllamaWorker(prompt="hi", pet_id="kenny")
        items = [{"dialogue": "...", "thought": "x"}]
        self.assertFalse(worker._filter_garbage_items(items))

