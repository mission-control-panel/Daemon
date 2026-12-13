import pytest
from unittest.mock import MagicMock, patch
from src.ui.pet_window import PetWindow
from src.pet_fsm import PetState
import threading
from src.llm.opencode_session_manager import OpenCodeSessionManager

class TestSessionReuse:
    """Verify refill workers do NOT share the main dialog session to prevent
    concurrent request mixing."""

    def test_refill_worker_has_own_session(self):
        """When _on_refill_needed fires, the refill worker must NOT receive the
        cached _opencode_session_id — refill workers get their own session."""
        pw = MagicMock(spec=PetWindow)
        pw._opencode_session_id = "ses_abc123"
        pw._current_apm = 10
        pw._context_manager = MagicMock()
        pw._context_manager.build_mixed_bag_prompt.return_value = ("test prompt", "test prompt")
        pw._opencode_worker = None
        pw._refill_workers = {}
        pw._refill_workers_lock = threading.Lock()
        pw._llm_provider = "opencode"

        pw._make_llm_worker = MagicMock(return_value=MagicMock())

        PetWindow._on_refill_needed(pw)

        pw._make_llm_worker.assert_called_once()
        call_kwargs = pw._make_llm_worker.call_args[1]
        assert call_kwargs.get("session_id") is None, \
            f"Expected session_id=None (own session), got {call_kwargs.get('session_id')}"

    @patch("src.llm.opencode_session_manager.requests")
    def test_manager_reuses_session_until_turn_bound(self, requests_mock):
        requests_mock.post.return_value.status_code = 200
        requests_mock.post.return_value.json.return_value = {"id": "ses_1"}
        requests_mock.get.return_value.status_code = 200
        manager = OpenCodeSessionManager(enabled=True, max_turns=2)

        assert manager.acquire() == "ses_1"
        assert manager.acquire() == "ses_1"
        assert manager.turns == 2
        assert manager.acquire() == "ses_1"
        assert requests_mock.post.call_count == 2
        assert requests_mock.delete.call_count == 1

    @patch("src.llm.opencode_session_manager.requests")
    def test_manager_resets_on_unhealthy_session_and_closes(self, requests_mock):
        requests_mock.post.return_value.status_code = 200
        requests_mock.post.return_value.json.return_value = {"id": "ses_1"}
        requests_mock.get.return_value.status_code = 500
        manager = OpenCodeSessionManager(enabled=True)

        assert manager.acquire() == "ses_1"
        assert manager.acquire() == "ses_1"
        assert requests_mock.delete.call_count == 1
        manager.close()
        assert requests_mock.delete.call_count == 2

    @pytest.mark.parametrize("env_value,expected", [
        (None, True), ("0", False), ("1", True), ("false", False), ("true", True),
    ])
    def test_manager_default_enabled_from_env(self, monkeypatch, env_value, expected):
        """S1: unset defaults ON (session-per-run); 0/false restores per-message."""
        if env_value is None:
            monkeypatch.delenv("DAEMON_REUSE_OPENCODE_SESSIONS", raising=False)
        else:
            monkeypatch.setenv("DAEMON_REUSE_OPENCODE_SESSIONS", env_value)
        assert OpenCodeSessionManager().enabled is expected

    @patch("src.llm.opencode_session_manager.requests")
    def test_manager_disabled_acquire_returns_none(self, requests_mock):
        manager = OpenCodeSessionManager(enabled=False)
        assert manager.acquire() is None
        requests_mock.post.assert_not_called()

    @patch("src.llm.opencode_session_manager.requests")
    def test_manager_rollover_creates_new_id_and_deletes_old(self, requests_mock):
        requests_mock.post.return_value.status_code = 200
        requests_mock.get.return_value.status_code = 200
        requests_mock.post.return_value.json.side_effect = [
            {"data": {"id": "ses_old_123"}}, {"data": {"id": "ses_new_456"}},
        ]
        manager = OpenCodeSessionManager(enabled=True, max_turns=2)

        assert manager.acquire() == "ses_old_123"
        assert manager.acquire() == "ses_old_123"
        assert manager.acquire() == "ses_new_456"
        assert manager.turns == 1
        assert requests_mock.delete.call_count == 1
        assert requests_mock.delete.call_args[0][0].endswith("/api/session/ses_old_123")

    @patch("src.llm.opencode_session_manager.requests")
    def test_record_result_false_discards_session(self, requests_mock):
        requests_mock.post.return_value.status_code = 200
        requests_mock.post.return_value.json.return_value = {"id": "ses_1"}
        requests_mock.get.return_value.status_code = 200
        manager = OpenCodeSessionManager(enabled=True)

        assert manager.acquire() == "ses_1"
        manager.record_result(True)
        assert manager.session_id == "ses_1"
        manager.record_result(False)
        assert manager.session_id is None
        assert manager.turns == 0
        assert requests_mock.delete.call_count == 1

    @patch("src.llm.opencode_session_manager.requests")
    def test_record_result_stale_session_id_is_noop(self, requests_mock):
        """Fix round 1 (b): stale-id result must not discard/refresh the
        currently held session; current-id failure still discards."""
        requests_mock.post.return_value.status_code = 200
        requests_mock.post.return_value.json.return_value = {"id": "ses_current"}
        requests_mock.get.return_value.status_code = 200
        manager = OpenCodeSessionManager(enabled=True)
        assert manager.acquire() == "ses_current"

        manager.record_result(False, "ses_stale")
        assert manager.session_id == "ses_current"
        requests_mock.delete.assert_not_called()

        last_used = manager._last_used
        manager.record_result(True, "ses_stale")
        assert manager._last_used == last_used

        manager.record_result(False, "ses_current")
        assert manager.session_id is None
        assert requests_mock.delete.call_count == 1
        assert requests_mock.delete.call_args[0][0].endswith("/api/session/ses_current")

    def test_worker_with_managed_session_does_not_delete(self, qapp):
        from src.llm.opencode_worker import OpencodeWorker
        fake_manager = MagicMock()
        fake_manager.enabled = True
        fake_manager.acquire.return_value = "ses_managed"
        worker = OpencodeWorker(prompt="hi", session_manager=fake_manager)
        worker._post_message_streaming = MagicMock(
            return_value='[{"type":"observation","dialogue":"hi","thought":"x"}]')
        worker._delete_session = MagicMock()

        worker.run()

        fake_manager.record_result.assert_called_once_with(True, "ses_managed")
        worker._delete_session.assert_not_called()

    @patch("src.llm.opencode_session_manager.requests")
    def test_aborted_worker_finally_spares_successors_session(self, requests_mock, qapp):
        """Fix round 1 (a): W1 preempted mid-turn; W2 acquires the same
        managed session before W1's finally runs. W1's aborted finally must
        NOT discard/delete the session under W2 (review Important 1)."""
        from src.llm.opencode_worker import OpencodeWorker
        requests_mock.post.return_value.status_code = 200
        requests_mock.post.return_value.json.return_value = {"id": "ses_1"}
        requests_mock.get.return_value.status_code = 200
        manager = OpenCodeSessionManager(enabled=True)
        w1 = OpencodeWorker(prompt="hi", session_manager=manager)

        def _preempted_turn(session_id, _text):
            # Simulate preempt: successor acquires same session first,
            # then this turn winds down aborted with no successful reply.
            assert manager.acquire() == "ses_1"  # W2 acquires
            w1._abort = True
            return ""

        w1._post_message_streaming = MagicMock(side_effect=_preempted_turn)
        w1._delete_session = MagicMock()
        w1.run()

        assert manager.session_id == "ses_1"
        requests_mock.delete.assert_not_called()
        w1._delete_session.assert_not_called()

    @patch("src.llm.opencode_session_manager.requests")
    def test_failed_nonaborted_worker_still_discards_session(self, requests_mock, qapp):
        """Guard against over-skipping: a genuine (non-abort) failure still
        reports False with its session id and the manager discards it."""
        from src.llm.opencode_worker import OpencodeWorker
        requests_mock.post.return_value.status_code = 200
        requests_mock.post.return_value.json.return_value = {"id": "ses_1"}
        requests_mock.get.return_value.status_code = 200
        manager = OpenCodeSessionManager(enabled=True)
        worker = OpencodeWorker(prompt="hi", session_manager=manager)
        worker._post_message_streaming = MagicMock(return_value="")

        worker.run()

        assert manager.session_id is None
        assert requests_mock.delete.call_count == 1

    def test_worker_without_manager_deletes_ephemeral_session(self, qapp):
        from src.llm.opencode_worker import OpencodeWorker
        worker = OpencodeWorker(prompt="hi")
        worker._create_session = MagicMock(return_value="ses_eph")
        worker._post_message_streaming = MagicMock(
            return_value='[{"type":"observation","dialogue":"hi","thought":"x"}]')
        worker._delete_session = MagicMock()

        worker.run()

        worker._delete_session.assert_called_once_with("ses_eph")

    @patch("src.llm.opencode_worker.OpencodeWorker")
    def test_make_llm_worker_chat_gets_manager_autonomous_does_not(self, worker_cls):
        """Owner decision 2026-12-13: chat AND autonomous triggers share the
        per-run session; only explicit ephemeral workers (refill/summary/
        code-scan) get their own session."""
        pw = MagicMock(spec=PetWindow)
        pw._llm_provider = "opencode"
        sentinel = object()
        pw._interactive_session_manager = sentinel

        PetWindow._make_llm_worker(pw, prompt="hi", is_autonomous=False)
        assert worker_cls.call_args[1].get("session_manager") is sentinel

        worker_cls.reset_mock()
        PetWindow._make_llm_worker(pw, prompt="hi", is_autonomous=True)
        assert worker_cls.call_args[1].get("session_manager") is sentinel

        worker_cls.reset_mock()
        PetWindow._make_llm_worker(pw, prompt="hi", is_autonomous=True, ephemeral=True)
        assert "session_manager" not in worker_cls.call_args[1]

    def test_crash_hook_closes_session_manager(self, monkeypatch):
        import sys
        existing_calls = []
        monkeypatch.setattr(sys, "excepthook", lambda *a: existing_calls.append(a))
        pw = MagicMock(spec=PetWindow)
        pw._write_coalescer = MagicMock()
        pw._close_opencode_session = MagicMock()

        PetWindow._install_crash_recovery_hook(pw)
        sys.excepthook(ValueError, ValueError("boom"), None)

        pw._write_coalescer.flush.assert_called_once()
        pw._close_opencode_session.assert_called_once()
        assert len(existing_calls) == 1

    @patch("src.llm.opencode_session_manager.requests")
    def test_manager_expires_idle_session(self, requests_mock):
        requests_mock.post.return_value.status_code = 200
        requests_mock.post.return_value.json.return_value = {"id": "ses_1"}
        manager = OpenCodeSessionManager(enabled=True, idle_expiry_seconds=1)

        assert manager.acquire() == "ses_1"
        manager._last_used -= 2
        assert manager.acquire() == "ses_1"
        assert requests_mock.delete.call_count == 1
