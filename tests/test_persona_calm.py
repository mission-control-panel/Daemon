# tests/test_persona_calm.py
"""Calmer refill, shared autonomous sessions, toned-down catchphrases."""
import json
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]


def test_template_refill_threshold_is_calm():
    tpl = json.loads((ROOT / "assets" / "daemon_config_template.json").read_text(encoding="utf-8-sig"))
    assert tpl["behavior"]["thought_pool_threshold"] == 2


def test_prompts_tell_kenny_to_vary_and_use_nicknames_sparingly(qapp):
    from src.llm.context_manager import ContextManager

    cm = ContextManager.__new__(ContextManager)
    prompts = [
        cm.build_user_trigger("desktop_pet", "hi", 10, 5.0),
        cm.build_autonomous_trigger("desktop_pet", 10, 5.0),
        cm.build_mixed_bag_prompt(5),
    ]
    for prompt in prompts:
        assert "nicknames sparingly" in prompt
        assert "introduce yourself" in prompt


def test_autonomous_worker_shares_session_manager(safe_pet_window):
    pw = safe_pet_window
    pw._llm_provider = "opencode"
    manager = MagicMock()
    pw._interactive_session_manager = manager
    with patch("src.llm.opencode_worker.OpencodeWorker") as worker_cls:
        pw._make_llm_worker(prompt="hi", is_autonomous=True)
    assert worker_cls.call_args.kwargs.get("session_manager") is manager


def test_ephemeral_worker_gets_no_session_manager(safe_pet_window):
    pw = safe_pet_window
    pw._llm_provider = "opencode"
    pw._interactive_session_manager = MagicMock()
    with patch("src.llm.opencode_worker.OpencodeWorker") as worker_cls:
        pw._make_llm_worker(prompt="hi", is_autonomous=True, ephemeral=True)
    assert "session_manager" not in worker_cls.call_args.kwargs


def test_refill_requests_ephemeral_worker():
    from src.ui.pet_window import PetWindow

    pw = MagicMock(spec=PetWindow)
    pw._current_apm = 10
    pw._context_manager = MagicMock()
    pw._context_manager.build_mixed_bag_prompt.return_value = "test prompt"
    pw._opencode_worker = None
    pw._refill_workers = {}
    pw._refill_workers_lock = threading.Lock()
    pw._llm_provider = "opencode"
    pw._make_llm_worker = MagicMock(return_value=MagicMock())

    PetWindow._on_refill_needed(pw)

    call_kwargs = pw._make_llm_worker.call_args[1]
    assert call_kwargs.get("ephemeral") is True
    assert call_kwargs.get("session_id") is None
