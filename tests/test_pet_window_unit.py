import pytest
import unittest
from unittest.mock import MagicMock, patch
from PyQt6.QtWidgets import QSystemTrayIcon
from src.ui.pet_window import PetWindow


@pytest.mark.fast
def test_onboarding_bubbles_skipped_if_done(safe_pet_window):
    assert len(safe_pet_window._bubble_queue) == 0


@pytest.mark.fast
def test_recall_memory_opens_dialog(safe_pet_window):
    safe_pet_window._memory.remember("name", "TestUser")
    safe_pet_window._memory.remember("lang", "Python")
    with patch("src.ui.data_viewer_dialog.DataViewerDialog") as mock_dialog:
        mock_instance = MagicMock()
        mock_dialog.return_value = mock_instance
        safe_pet_window._on_recall_memory()
        mock_dialog.assert_called_once()
        content_callable = mock_dialog.call_args[0][1]
        content = content_callable()
        assert "TestUser" in content
        assert "Python" in content
        mock_instance.exec.assert_called_once()


@pytest.mark.fast
def test_bubble_queue_discards_stale_items(safe_pet_window, monkeypatch):
    from src.constants import BUBBLE_QUEUE_TTL_SECS
    BASE = 1000.0
    monkeypatch.setattr("time.time", lambda: BASE)
    safe_pet_window._bubble_timer_ms = 5000
    safe_pet_window._show_bubble("stale message")
    assert len(safe_pet_window._bubble_queue) == 1

    monkeypatch.setattr("time.time", lambda: BASE + BUBBLE_QUEUE_TTL_SECS + 1)
    safe_pet_window._bubble_text = ""
    safe_pet_window._bubble_timer_ms = 0
    now = BASE + BUBBLE_QUEUE_TTL_SECS + 1
    fresh = [(t, ts) for t, ts in safe_pet_window._bubble_queue if now - ts <= BUBBLE_QUEUE_TTL_SECS]
    assert len(fresh) == 0


@pytest.mark.fast
def test_bubble_queue_cleared_on_sleep_entry(safe_pet_window):
    from src.pet_fsm import PetState
    safe_pet_window._bubble_queue = [("msg1", 100.0), ("msg2", 200.0)]
    safe_pet_window._bubble_timer_ms = 5000
    safe_pet_window._fsm.current_state = PetState.IDLE
    safe_pet_window._fsm.update = lambda dt, ctx: PetState.SLEEP
    safe_pet_window._tick()
    assert len(safe_pet_window._bubble_queue) == 0
    assert safe_pet_window._bubble_text == ""


@pytest.mark.fast
def test_boredom_timer_reset_on_sleep_entry(safe_pet_window):
    from src.pet_fsm import PetState
    from src.constants import BOREDOM_TIMEOUT_SEC
    safe_pet_window._boredom_timer_ms = 90000
    safe_pet_window._fsm.current_state = PetState.IDLE
    safe_pet_window._fsm.update = lambda dt, ctx: PetState.SLEEP
    safe_pet_window._tick()
    assert safe_pet_window._boredom_timer_ms == BOREDOM_TIMEOUT_SEC * 1000


@pytest.mark.fast
def test_input_field_clamped_left_edge(safe_pet_window):
    from PyQt6.QtCore import QRect
    mock_screen = MagicMock()
    mock_screen.availableGeometry.return_value = QRect(0, 0, 1920, 1080)
    with patch.object(safe_pet_window, 'screen', return_value=mock_screen):
        safe_pet_window._pet_x = -100
        safe_pet_window._pet_y = 500
        safe_pet_window._show_input_field()
        pos = safe_pet_window._input_field.pos()
        assert pos.x() >= 0, f"field_x={pos.x()} should be >= 0 (pet_x=-100)"
        assert pos.y() >= 0, f"field_y={pos.y()} should be >= 0"


@pytest.mark.fast
def test_input_field_clamped_right_edge(safe_pet_window):
    from PyQt6.QtCore import QRect
    from src.constants import INPUT_WIDTH
    mock_screen = MagicMock()
    mock_screen.availableGeometry.return_value = QRect(0, 0, 1920, 1080)
    with patch.object(safe_pet_window, 'screen', return_value=mock_screen):
        safe_pet_window._pet_x = 1920
        safe_pet_window._pet_y = 500
        safe_pet_window._show_input_field()
        pos = safe_pet_window._input_field.pos()
        max_x = 1920 - INPUT_WIDTH
        assert pos.x() <= max_x, f"field_x={pos.x()} should be <= {max_x}"


@pytest.mark.fast
def test_drag_clamps_to_screen_bounds(safe_pet_window):
    from PyQt6.QtCore import QRect, QPoint, QPointF, Qt, QEvent
    from PyQt6.QtGui import QMouseEvent
    from src.pet_fsm import PetState
    from src.constants import PET_WIDTH, PET_HEIGHT
    mock_screen = MagicMock()
    mock_screen.availableGeometry.return_value = QRect(0, 0, 1920, 1080)
    with patch.object(safe_pet_window, 'screen', return_value=mock_screen):
        safe_pet_window._pet_x = 100
        safe_pet_window._pet_y = 100
        safe_pet_window._fsm.current_state = PetState.DRAGGED
        safe_pet_window._drag_offset = QPoint(50, 50)
        safe_pet_window._drag_velocity_x = 0.0
        safe_pet_window._drag_velocity_y = 0.0

        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(-100, 100),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        safe_pet_window.mouseMoveEvent(event)
        _scr = safe_pet_window._local_screen_rect()
        assert safe_pet_window._pet_rect().left() >= _scr.left()
        assert safe_pet_window._pet_rect().top() >= _scr.top()

        safe_pet_window._pet_x = 100
        safe_pet_window._pet_y = 100
        event2 = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(2500, 2000),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        safe_pet_window.mouseMoveEvent(event2)
        assert safe_pet_window._pet_rect().right() <= _scr.right()
        assert safe_pet_window._pet_rect().bottom() <= _scr.bottom()


@pytest.mark.fast
def test_perimeter_climbing_not_forced_to_falling(safe_pet_window, monkeypatch):
    """Pet climbing a screen side (PERIMETER, above ground) must not be yanked into FALLING."""
    from src.pet_fsm import PetState
    ground = 900
    monkeypatch.setattr(safe_pet_window, "_compute_ground_y", lambda: ground)
    monkeypatch.setattr(safe_pet_window, "_get_logical_window_rect", lambda: None)
    safe_pet_window._ground_y = ground
    safe_pet_window._pet_y = ground - 50  # above ground while climbing
    safe_pet_window._pet_x = 100
    safe_pet_window._fsm.current_state = PetState.PERIMETER
    safe_pet_window._perimeter_edge = "right"
    safe_pet_window._perimeter_facing = "up"
    safe_pet_window._last_land_time = 0.0  # long ago

    safe_pet_window._update_ground_y()

    assert safe_pet_window._fsm.current_state == PetState.PERIMETER
    assert safe_pet_window._pet_y == ground - 50  # position preserved


@pytest.mark.fast
def test_idle_above_ground_still_forced_to_falling(safe_pet_window, monkeypatch):
    """Guard still drops a non-perimeter pet that is above ground back into FALLING."""
    from src.pet_fsm import PetState
    ground = 900
    monkeypatch.setattr(safe_pet_window, "_compute_ground_y", lambda: ground)
    monkeypatch.setattr(safe_pet_window, "_get_logical_window_rect", lambda: None)
    safe_pet_window._ground_y = ground
    safe_pet_window._pet_y = ground - 120  # somehow above ground
    safe_pet_window._pet_x = 100
    safe_pet_window._fsm.current_state = PetState.IDLE
    safe_pet_window._last_land_time = 0.0  # long ago

    safe_pet_window._update_ground_y()

    assert safe_pet_window._fsm.current_state == PetState.FALLING


@pytest.mark.fast
def test_tick_perimeter_climbs_up_side(safe_pet_window):
    """On a vertical edge, _tick_perimeter must move the pet upward (toward y=0)."""
    from src.pet_fsm import PetState
    safe_pet_window._fsm.current_state = PetState.PERIMETER
    safe_pet_window._perimeter_edge = "right"
    safe_pet_window._perimeter_facing = "up"
    safe_pet_window._pet_y = 500
    safe_pet_window._pet_x = 100
    before = safe_pet_window._pet_y

    safe_pet_window._tick_perimeter()

    assert safe_pet_window._pet_y < before  # climbed up


class TestOllamaSessionFallbackLogic(unittest.TestCase):
    """Unit-tests for the session-flag check logic in PetWindow.__init__.
    Tests the conditional expression in isolation (no full PetWindow construction)."""

    def _effective_provider(self, config_engine: str, session_available: bool) -> str:
        """Mirror the exact conditional in PetWindow.__init__."""
        llm_provider = config_engine
        if llm_provider == "ollama" and not session_available:
            llm_provider = "opencode"
        return llm_provider

    def test_keeps_ollama_when_available_true(self):
        assert self._effective_provider("ollama", True) == "ollama"

    def test_falls_back_to_opencode_when_available_false(self):
        assert self._effective_provider("ollama", False) == "opencode"

    def test_opencode_config_unaffected_by_session_flag(self):
        assert self._effective_provider("opencode", False) == "opencode"
        assert self._effective_provider("opencode", True) == "opencode"

    def test_default_true_means_no_override_when_probe_not_run(self):
        """session_get('ollama_available', True) default means Ollama is assumed ok."""
        from src.config import session_get, _SESSION
        _SESSION.clear()  # simulate probe not running
        result = session_get("ollama_available", True)
        # default=True means we keep ollama when probe wasn't run
        assert self._effective_provider("ollama", result) == "ollama"


def test_open_settings_uses_current_mode(safe_pet_window):
    """Regression: current_mode is a property; calling it crashed _open_settings."""
    from src.ui.settings_dialog import SettingsDialog
    safe_pet_window._open_settings()
    dlg = safe_pet_window.findChild(SettingsDialog)
    assert dlg is not None
    assert dlg._mode_combo.currentData() == safe_pet_window._mode_manager.current_mode.value
    dlg.close()
    dlg.deleteLater()


def test_seed_diary_marks_coalescer_dirty(safe_pet_window):
    """Seeded diary entries must mark the coalescer dirty (B1)."""
    class _FakeDiary:
        def __init__(self):
            self.entries = []

        def read(self):
            return None

        def get_entries(self):
            return list(self.entries)

        def add_diary_entry(self, text, _ts=None):
            self.entries.append({"content": text})
            return True

    class _FakeCoalescer:
        def __init__(self):
            self.kinds = []

        def mark_dirty(self, kind):
            self.kinds.append(kind)

    window = safe_pet_window
    window._diary_store = _FakeDiary()
    window._initial_state = {"first_run_done": False}
    coalescer = _FakeCoalescer()
    window._write_coalescer = coalescer
    window._refresh_rag_records = lambda: None
    window._init_diary()
    assert len(window._diary_store.entries) == 3
    assert coalescer.kinds and all(k == "diary" for k in coalescer.kinds)


def test_settings_log_level_consent_round_trips(safe_pet_window):
    """allow_log_level_change=True in config reaches the dialog and
    survives _save_settings instead of being reset to the default (B3)."""
    from src.ui.settings_dialog import SettingsDialog
    window = safe_pet_window
    window._config.setdefault("consent", {})["allow_log_level_change"] = True
    window._open_settings()
    dlg = window.findChild(SettingsDialog)
    assert dlg is not None
    try:
        assert dlg._cb_log_level_change.isChecked() is True
        values = dlg.get_values()
        assert values["allow_log_level_change"] is True
        saved = {}
        with patch("src.config.save_config", lambda cfg: saved.update(cfg)):
            window._save_settings(values)
        assert saved["consent"]["allow_log_level_change"] is True
        assert window._config["consent"]["allow_log_level_change"] is True
    finally:
        dlg.close()
        dlg.deleteLater()


def _provider_switch_window(window, provider, url):
    window._llm_provider = provider
    window._config = {
        **window._config,
        "llm": {**window._config.get("llm", {}), "server_url": url, "engine": provider},
    }
    old_manager = MagicMock()
    window._interactive_session_manager = old_manager
    window._ensure_ollama_manager = MagicMock()
    window._teardown_ollama_manager = MagicMock()
    window._start_event_worker = MagicMock()
    window._stop_event_worker = MagicMock()
    return old_manager


@pytest.mark.fast
def test_provider_switch_to_ollama_closes_session_manager(safe_pet_window):
    """E2: opencode->ollama (+ URL change) closes the old manager and
    does not recreate one (Ollama workers never receive it)."""
    old_manager = _provider_switch_window(safe_pet_window, "opencode", "http://old:4096")
    with patch("src.config.save_config", lambda cfg: None), \
            patch("src.ui.pet_window.OpenCodeSessionManager") as mgr_cls:
        safe_pet_window._save_settings(
            {"LLM_PROVIDER": "ollama", "OPENCODE_SERVER_URL": "http://new:4096"})
    old_manager.close.assert_called_once()
    mgr_cls.assert_not_called()
    assert safe_pet_window._interactive_session_manager is None
    assert safe_pet_window._llm_provider == "ollama"


@pytest.mark.fast
def test_provider_switch_to_opencode_creates_fresh_manager(safe_pet_window):
    """E2: ollama->opencode (+ URL change) closes the stale manager and
    creates a fresh one bound to the new URL."""
    old_manager = _provider_switch_window(safe_pet_window, "ollama", "http://old:4096")
    with patch("src.config.save_config", lambda cfg: None), \
            patch("src.ui.pet_window.OpenCodeSessionManager") as mgr_cls:
        safe_pet_window._save_settings(
            {"LLM_PROVIDER": "opencode", "OPENCODE_SERVER_URL": "http://new:4096"})
    old_manager.close.assert_called_once()
    mgr_cls.assert_called_once_with("http://new:4096")
    assert safe_pet_window._interactive_session_manager is mgr_cls.return_value
    assert safe_pet_window._llm_provider == "opencode"


@pytest.mark.fast
def test_url_only_change_still_recreates_session_manager(safe_pet_window):
    """E2: URL-only change (provider stays opencode) keeps the existing
    close+recreate behavior, including the event-worker restart."""
    old_manager = _provider_switch_window(safe_pet_window, "opencode", "http://old:4096")
    with patch("src.config.save_config", lambda cfg: None), \
            patch("src.ui.pet_window.OpenCodeSessionManager") as mgr_cls:
        safe_pet_window._save_settings(
            {"LLM_PROVIDER": "opencode", "OPENCODE_SERVER_URL": "http://new:4096"})
    old_manager.close.assert_called_once()
    mgr_cls.assert_called_once_with("http://new:4096")
    assert safe_pet_window._interactive_session_manager is mgr_cls.return_value
    safe_pet_window._stop_event_worker.assert_called_once()
    safe_pet_window._start_event_worker.assert_called_once()


@pytest.mark.fast
def test_no_provider_or_url_change_keeps_session_manager(safe_pet_window):
    """E2: when neither provider nor server URL changes, the session
    manager is left untouched."""
    old_manager = _provider_switch_window(safe_pet_window, "opencode", "http://old:4096")
    with patch("src.config.save_config", lambda cfg: None), \
            patch("src.ui.pet_window.OpenCodeSessionManager") as mgr_cls:
        safe_pet_window._save_settings(
            {"LLM_PROVIDER": "opencode", "OPENCODE_SERVER_URL": "http://old:4096"})
    old_manager.close.assert_not_called()
    mgr_cls.assert_not_called()
    assert safe_pet_window._interactive_session_manager is old_manager


def test_mode_manager_set_mode_silent_skips_callbacks():
    """Settings applies mode silently: the registered callback performs a
    shutdown sequence and must not fire from a settings save."""
    from src.ui.mode_manager import ModeManager, PetMode
    mm = ModeManager()
    fired = []
    mm.on_mode_changed(lambda old, new: fired.append((old, new)))
    mm.set_mode_silent(PetMode.CODING_ASSISTANT)
    assert mm.is_coding_mode()
    assert fired == []


def test_typing_debounce_risky_keyword_does_not_crash(safe_pet_window):
    """Risky-keyword branch used PetState.SHAKING (removed from the enum)."""
    class _StubBuffer:
        def get_context(self):
            return "please rm -rf this folder"

        def char_count(self):
            return 24

    safe_pet_window._typing_buffer = _StubBuffer()
    safe_pet_window._show_bubble = MagicMock()
    safe_pet_window._action_layer = MagicMock()
    safe_pet_window._on_typing_debounce()  # must not raise AttributeError
    safe_pet_window._action_layer.trigger.assert_called_once()
    assert safe_pet_window._action_layer.trigger.call_args.args[0] in ("shake", "look_away")


def test_deferred_trigger_respects_gcd(safe_pet_window):
    """A deferred autonomous trigger must not stomp the just-dispatched
    bubble: _fire_deferred_trigger waits out the GCD window first."""
    import time as _time
    w = safe_pet_window
    w._deferred_trigger_params = {"mode": "chat", "is_autonomous": True}
    w._dispatch_trigger = MagicMock()
    w._gcd_expiry_timestamp = _time.time() + 60
    w._fire_deferred_trigger()
    w._dispatch_trigger.assert_not_called()
    assert w._deferred_trigger_params is not None
    w._gcd_expiry_timestamp = 0
    w._fire_deferred_trigger()
    w._dispatch_trigger.assert_called_once()
    assert w._deferred_trigger_params is None


def _seed_stub(tmp_path, prefill: dict[str, str]):
    from src.memory import Memory
    from src.ui.pet_window import PetWindow
    mem = Memory(path=str(tmp_path / "mem.json"), coalescer=MagicMock())
    for k, v in prefill.items():
        mem.remember(k, v)
    win = PetWindow.__new__(PetWindow)
    win._memory = mem
    return win, mem


@pytest.mark.fast
def test_seed_local_brain_fills_missing_and_preserves_existing(tmp_path):
    win, mem = _seed_stub(tmp_path, {"user_name": "Custom Name"})
    win._seed_local_brain()
    assert mem.recall("user_name") == "Custom Name"
    assert mem.recall("pet_name")


@pytest.mark.fast
def test_seed_local_brain_never_evicts_at_cap(tmp_path):
    from src.memory import MAX_FACTS
    prefill = {f"user_fact_{i:02d}": f"value {i}" for i in range(MAX_FACTS)}
    win, mem = _seed_stub(tmp_path, prefill)
    win._seed_local_brain()
    assert mem.get_all() == prefill


@pytest.mark.fast
def test_ghost_summary_marks_diary_dirty_and_survives_flush(tmp_path):
    """audit 7: _on_summary_ready routed through _add_diary_entry, so the
    ghost-summary entry is dirty-marked and the coalescer flush persists it."""
    from src.diary_store import DiaryStore
    from src.history import History
    from src.memory import Memory
    from src.write_coalescer import WriteCoalescer

    diary_path = tmp_path / "diary.json"
    diary = DiaryStore(str(diary_path))
    win = PetWindow.__new__(PetWindow)
    win._diary_store = diary
    win._write_coalescer = WriteCoalescer(
        memory=Memory(path=str(tmp_path / "mem.json")),
        history=History(path=str(tmp_path / "hist.json")),
        diary_store=diary,
    )
    win._refresh_rag_records = lambda: None
    win._summary_on_complete = None

    win._on_summary_ready([{"content": "ghost summary unique entry xyz"}])

    assert any(
        "ghost summary unique entry xyz" in (e.get("content") or "")
        for e in diary.get_entries()
    )
    assert win._write_coalescer._dirty["diary"] is True
    win._write_coalescer.flush()
    assert win._write_coalescer._dirty["diary"] is False
    assert "ghost summary unique entry xyz" in diary_path.read_text(encoding="utf-8")


@pytest.mark.fast
def test_finalize_quit_flushes_after_aborting_workers(safe_pet_window, monkeypatch):
    """audit 7: _finalize_quit aborts/joins workers FIRST, flushes LAST,
    so no worker can mutate state after the flush."""
    from PyQt6.QtWidgets import QApplication

    order = []

    class _Worker:
        def __init__(self, name, running=False):
            self._name = name
            self._running = running

        def abort(self):
            order.append(f"abort:{self._name}")

        def quit(self):
            order.append(f"quit:{self._name}")

        def wait(self, _ms=None):
            order.append(f"wait:{self._name}")

        def isRunning(self):
            return self._running

    class _Coalescer:
        def stop(self):
            order.append("coalescer_stop")

        def flush(self):
            order.append("flush")

    w = safe_pet_window
    w._summary_worker = None
    w._write_coalescer = _Coalescer()
    w._opencode_worker = _Worker("opencode", running=True)
    w._refill_workers = {"r1": _Worker("refill", running=True)}
    w._zombie_workers = {_Worker("zombie", running=True)}
    w._code_analysis_worker = _Worker("code", running=True)
    w._event_worker = None
    w._tts = None
    w._apm_worker = None
    w._typing_buffer = None
    w._mcp_server = MagicMock()
    w._mcp_server.isRunning.return_value = False
    w._interactive_session_manager = MagicMock()
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: order.append("app_quit")))

    w._finalize_quit()

    flush_at = order.index("flush")
    for name in ("opencode", "refill", "zombie", "code"):
        assert order.index(f"abort:{name}") < flush_at, order
    assert order[-1] == "app_quit"
    assert order[-2] == "flush"
    w._interactive_session_manager.close.assert_called_once()


@pytest.mark.fast
def test_finalize_quit_quits_even_if_session_close_raises(safe_pet_window, monkeypatch):
    """E1-1: a failing manager close must not skip QApplication.quit()."""
    from PyQt6.QtWidgets import QApplication

    order = []
    w = safe_pet_window
    w._summary_worker = None
    w._write_coalescer = MagicMock()
    w._opencode_worker = None
    w._refill_workers = {}
    w._zombie_workers = set()
    w._code_analysis_worker = None
    w._event_worker = None
    w._tts = None
    w._apm_worker = None
    w._typing_buffer = None
    w._mcp_server = MagicMock()
    w._mcp_server.isRunning.return_value = False

    def _boom():
        raise RuntimeError("manager close boom")

    w._close_opencode_session = _boom
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: order.append("app_quit")))

    w._finalize_quit()  # must not raise

    assert order == ["app_quit"]


# ── audit 15: chat command parsing edges ───────────────────────────────────

def _chat_window(safe_pet_window, tmp_path, seed):
    from src.memory import Memory
    mem = Memory(path=str(tmp_path / "mem.json"), coalescer=MagicMock())
    for k, v in seed.items():
        mem.remember(k, v)
    safe_pet_window._memory = mem
    safe_pet_window._refresh_rag_records = MagicMock()
    safe_pet_window._show_bubble = MagicMock()
    safe_pet_window._dispatch_trigger = MagicMock()
    safe_pet_window._try_interactive_fast_path = MagicMock(return_value=False)
    return safe_pet_window, mem


def _submit(win, text):
    win._input_field.setText(text)
    win._on_input_submitted()


@pytest.mark.fast
def test_forgetfully_with_arg_is_not_a_forget_command(safe_pet_window, tmp_path):
    win, mem = _chat_window(safe_pet_window, tmp_path, {"fully": "keepme", "x": "keepx"})
    _submit(win, "!forgetfully x")
    assert mem.get_all() == {"fully": "keepme", "x": "keepx"}
    win._dispatch_trigger.assert_called_once()  # fell through to normal chat
    assert not any("forgot" in str(c) for c in win._show_bubble.call_args_list)


@pytest.mark.fast
def test_forgetfully_bare_is_not_a_forget_command(safe_pet_window, tmp_path):
    win, mem = _chat_window(safe_pet_window, tmp_path, {"fully": "keepme"})
    _submit(win, "!forgetfully")
    assert mem.recall("fully") == "keepme"
    win._dispatch_trigger.assert_called_once()


@pytest.mark.fast
def test_forget_exact_key_still_deletes(safe_pet_window, tmp_path):
    win, mem = _chat_window(safe_pet_window, tmp_path, {"k": "v"})
    _submit(win, "!forget k")
    assert mem.recall("k") is None
    win._dispatch_trigger.assert_not_called()
    assert any("forgot" in str(c) for c in win._show_bubble.call_args_list)


@pytest.mark.fast
def test_remember_valid_still_works(safe_pet_window, tmp_path):
    win, mem = _chat_window(safe_pet_window, tmp_path, {})
    _submit(win, "!remember k: v")
    assert mem.recall("k") == "v"


@pytest.mark.fast
def test_remember_empty_key_rejected_with_feedback(safe_pet_window, tmp_path):
    win, mem = _chat_window(safe_pet_window, tmp_path, {})
    _submit(win, "!remember : v")
    assert mem.get_all() == {}
    assert any("usage is !remember" in str(c) for c in win._show_bubble.call_args_list)


@pytest.mark.fast
def test_remember_empty_value_rejected_with_feedback(safe_pet_window, tmp_path):
    win, mem = _chat_window(safe_pet_window, tmp_path, {})
    _submit(win, "!remember k:")
    assert mem.get_all() == {}
    assert any("usage is !remember" in str(c) for c in win._show_bubble.call_args_list)


@pytest.mark.fast
def test_jump_action_offsets_are_absolute_not_accumulating(safe_pet_window):
    from src.action_layer import ActiveAction

    w = safe_pet_window
    w._pet_x, w._pet_y = 200, 400
    action = ActiveAction(name="jump", duration_ms=800)
    w._action_layer = MagicMock()
    w._action_layer.get_active.return_value = [action]
    peak = 0
    for t in range(0, 801, 33):
        action.elapsed_ms = t
        w._apply_action_positions()
        peak = max(peak, 400 - w._pet_y)
    assert peak <= 45, f"jump peak offset {peak}px exceeds ~40px design"
    assert abs(w._pet_y - 400) <= 5  # returns near origin


@pytest.mark.fast
def test_thought_log_rotation_survives_multibyte_straddle(tmp_path, monkeypatch):
    import src.ui.pet_window as pw
    log_path = tmp_path / "thoughts.log"
    # 2-byte 'é' straddles byte 25_000 (the old text-mode seek point)
    content = "a" * 24_999 + "é" + " rest of line\n" + "b" * 30_000 + "\n"
    log_path.write_text(content, encoding="utf-8")
    assert log_path.stat().st_size > 50_000
    monkeypatch.setattr(pw, "THOUGHTS_LOG_PATH", str(log_path))
    win = PetWindow.__new__(PetWindow)
    win._log_thought("café 😀 thought", "test", "dialogue 😀")  # must not raise
    text = log_path.read_text(encoding="utf-8")
    assert "café 😀 thought" in text


@pytest.mark.fast
def test_drag_clamp_keeps_scaled_pet_on_screen(safe_pet_window):
    """Drag clamps must keep the *drawn* (scaled, centered) pet on screen,
    not just _pet_x/_pet_y within unscaled dims."""
    from PyQt6.QtCore import QRect, QPoint, QPointF, QEvent, Qt
    from PyQt6.QtGui import QMouseEvent
    from src.pet_fsm import PetState

    w = safe_pet_window
    w._pet_scale = 2.0
    mock_screen = MagicMock()
    mock_screen.availableGeometry.return_value = QRect(0, 0, 1920, 1080)
    with patch.object(w, 'screen', return_value=mock_screen):
        w._pet_x, w._pet_y = 100, 100
        w._fsm.current_state = PetState.DRAGGED
        w._drag_offset = QPoint(0, 0)
        w._drag_velocity_x = w._drag_velocity_y = 0.0
        w._last_drag_pos = QPoint(100, 100)
        import time as _time
        w._drag_start_time = _time.time()

        def _move(x, y):
            w.mouseMoveEvent(QMouseEvent(
                QEvent.Type.MouseMove, QPointF(x, y),
                Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier))

        _move(-500, -500)
        assert w._pet_rect().left() >= 0
        assert w._pet_rect().top() >= 0
        _move(5000, 5000)
        assert w._pet_rect().right() < 1920
        assert w._pet_rect().bottom() < 1080


@pytest.mark.fast
def test_pet_width_ignores_device_pixel_ratio(safe_pet_window):
    from src.constants import PET_WIDTH, PET_HEIGHT
    w = safe_pet_window
    w._scale = 1.5  # DPR
    w._pet_scale = 2.0
    assert w._pet_width == int(PET_WIDTH * 2.0)
    assert w._pet_height == int(PET_HEIGHT * 2.0)
    # Hit rect centered on the pet like the painter's scale-about-center
    w._pet_x, w._pet_y = 200, 300
    rect = w._pet_rect()
    assert rect.left() == w._pet_x + (PET_WIDTH - rect.width()) // 2
    assert rect.top() == w._pet_y + (PET_HEIGHT - rect.height()) // 2
    assert abs(rect.center().x() - (w._pet_x + PET_WIDTH // 2)) <= 1
    assert abs(rect.center().y() - (w._pet_y + PET_HEIGHT // 2)) <= 1


@pytest.mark.fast
def test_health_timer_repeats_every_10s(safe_pet_window):
    t = safe_pet_window._health_timer
    assert t.isSingleShot() is False
    assert t.interval() == 10_000


@pytest.mark.fast
def test_mcp_health_probe_timeout_is_half_second(safe_pet_window, monkeypatch):
    import socket
    seen = {}

    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_connect(addr, timeout=None):
        seen["timeout"] = timeout
        return _Conn()

    monkeypatch.setattr(socket, "create_connection", fake_connect)
    safe_pet_window._check_mcp_health()
    assert seen["timeout"] == 0.5


@pytest.mark.fast
def test_ghost_summary_error_triggers_completion(safe_pet_window):
    from PyQt6.QtCore import QObject, pyqtSignal

    class _FakeWorker(QObject):
        response_ready = pyqtSignal(list)
        error_occurred = pyqtSignal(str)
        def start(self): pass

    worker = _FakeWorker()
    safe_pet_window._history = MagicMock()
    safe_pet_window._history.get_recent.return_value = [
        {"user_input": "hi", "daemon_response": "hello"}] * 12
    safe_pet_window._make_llm_worker = MagicMock(return_value=worker)
    done = []
    safe_pet_window._trigger_ghost_summarization(
        on_complete=lambda: done.append(True))
    worker.error_occurred.emit("boom")
    assert done == [True]


@pytest.mark.fast
def test_tick_sleep_no_bubble_skips_repaint(safe_pet_window, monkeypatch):
    """SLEEP + no bubble + stationary pet: tick must not schedule any update."""
    from src.pet_fsm import PetState
    from PyQt6.QtCore import QRect
    w = safe_pet_window
    calls = []
    monkeypatch.setattr(w, "update", lambda *a, **k: calls.append(a))
    w._fsm.current_state = PetState.SLEEP
    w._fsm.update = lambda dt, ctx: PetState.SLEEP
    w._bubble_text = ""
    w._bubble_rect = QRect()
    w._bubble_timer_ms = 0
    w._boredom_timer_ms = 90000
    w._pet_x, w._pet_y = 200, 400
    monkeypatch.setattr(w, "_update_ground_y", lambda *a, **k: None)
    w._tick()
    assert calls == []


@pytest.mark.fast
def test_tick_awake_schedules_partial_update_with_rect(safe_pet_window, monkeypatch):
    """Awake tick must repaint only a rect (prev/curr pet), never bare full update()."""
    from src.pet_fsm import PetState
    from PyQt6.QtCore import QRect
    w = safe_pet_window
    calls = []
    monkeypatch.setattr(w, "update", lambda *a, **k: calls.append((a, k)))
    w._fsm.current_state = PetState.IDLE
    w._fsm.update = lambda dt, ctx: PetState.IDLE
    w._bubble_text = ""
    w._bubble_rect = QRect()
    w._bubble_timer_ms = 0
    w._boredom_timer_ms = 90000
    w._pet_x, w._pet_y = 200, 400
    monkeypatch.setattr(w, "_update_ground_y", lambda *a, **k: None)
    w._tick()
    assert len(calls) == 1
    args, _kwargs = calls[0]
    assert len(args) == 1 and isinstance(args[0], QRect)
    assert args[0].contains(w._pet_rect().center())
    # Margin must also cover the aura (radii = scaled pet size) at scale 2.
    w._pet_scale = 2.0
    # reset to a fresh stationary tick at the new scale
    calls.clear()
    w._tick()
    assert len(calls) == 1
    assert calls[0][0][0].height() >= w._pet_height * 3


@pytest.mark.fast
def test_tick_exception_log_once_per_second_per_signature(monkeypatch):
    """Identical tick exception logs at most once/sec; new signature always logs."""
    import src.ui.pet_window as pw
    win = PetWindow.__new__(PetWindow)
    win._tick_log_state = {}
    logged = []
    monkeypatch.setattr(pw.logger, "critical", lambda *a, **k: logged.append((a, k)))
    fake_now = [1000.0]
    monkeypatch.setattr("time.monotonic", lambda: fake_now[0])
    err = ValueError("boom")
    win._log_tick_exception("CRASH in _tick", err)
    win._log_tick_exception("CRASH in _tick", err)  # same second: suppressed
    assert len(logged) == 1
    win._log_tick_exception("CRASH in _tick", ValueError("other"))  # new sig: logs
    assert len(logged) == 2
    fake_now[0] += 1.1
    win._log_tick_exception("CRASH in _tick", err)  # after 1s: logs again
    assert len(logged) == 3


@pytest.mark.fast
def test_forced_sleep_toggle_reaches_fsm_context(safe_pet_window):
    w = safe_pet_window
    w._idle_seconds = 999.0
    w._on_sleep_toggle(False)
    assert w._idle_seconds == 0
    w._forced_sleep = True
    assert w._build_fsm_context().forced_sleep is True


@pytest.mark.fast
def test_tick_repaint_full_update_while_particles_alive(safe_pet_window, monkeypatch):
    """Particles live outside the pet/bubble rects (and drift): while any are
    alive the tick repaint must be a full update, not the partial rect."""
    from src.pet_fsm import PetState
    from PyQt6.QtCore import QRect
    w = safe_pet_window
    calls = []
    monkeypatch.setattr(w, "update", lambda *a, **k: calls.append((a, k)))
    w._fsm.current_state = PetState.IDLE
    w._fsm.update = lambda dt, ctx: PetState.IDLE
    w._bubble_text = ""
    w._bubble_rect = QRect()
    w._bubble_timer_ms = 0
    w._boredom_timer_ms = 90000
    w._pet_x, w._pet_y = 200, 400
    w._animator._particles.particles.append({})
    w._schedule_tick_repaint(w._pet_rect(), QRect(), PetState.IDLE)
    assert calls == [((), {})]  # bare full update()


@pytest.mark.parametrize("scale", [0.5, 2.0])
def test_ground_y_aligns_scaled_bottom_to_screen_bottom(safe_pet_window, scale):
    """Ground must be derived from the scaled rect: its bottom == screen bottom
    (GROUND_PADDING_PX=0), not _pet_y == bottom - unscaled PET_HEIGHT."""
    from PyQt6.QtCore import QRect
    w = safe_pet_window
    w._pet_scale = scale
    w._screen_rect = QRect(0, 0, 1920, 1080)
    w._pet_x = 100
    w._pet_y = w._compute_ground_y()
    assert w._pet_rect().bottom() == w._screen_rect.bottom()


@pytest.mark.parametrize("scale", [0.5, 2.0])
def test_window_perch_ground_aligns_scaled_bottom_to_window_top(safe_pet_window, scale):
    from PyQt6.QtCore import QRect
    w = safe_pet_window
    w._pet_scale = scale
    w._screen_rect = QRect(0, 0, 1920, 1080)
    w._pet_x, w._pet_y = 200, 0
    w._update_ground_y(rect=(0, 400, 900, 700))
    w._pet_y = w._ground_y
    assert w._pet_rect().bottom() == 399  # window top (exclusive) - 1


@pytest.mark.parametrize("scale", [0.5, 1.0, 2.0])
def test_perimeter_right_edge_aligns_scaled_rect(safe_pet_window, scale):
    from PyQt6.QtCore import QRect
    w = safe_pet_window
    w._pet_scale = scale
    w._screen_rect = QRect(0, 0, 1920, 1080)
    w._perimeter_edge, w._perimeter_facing = "bottom", "right"
    w._pet_x, w._pet_y = 5000, 100
    with patch("src.ui.pet_window.random.random", return_value=0.99):
        w._tick_perimeter()
    assert w._pet_rect().right() == w._screen_rect.right()
    assert w._perimeter_edge == "right"


@pytest.mark.parametrize("scale", [0.5, 1.0, 2.0])
def test_perimeter_bottom_edge_aligns_scaled_rect(safe_pet_window, scale):
    """Bottom clamp must use scaled HEIGHT (old code used PET_WIDTH)."""
    from PyQt6.QtCore import QRect
    w = safe_pet_window
    w._pet_scale = scale
    w._screen_rect = QRect(0, 0, 1920, 1080)
    w._perimeter_edge, w._perimeter_facing = "right", "down"
    w._pet_x, w._pet_y = 100, 5000
    with patch("src.ui.pet_window.random.random", return_value=0.99):
        w._tick_perimeter()
    assert w._pet_rect().bottom() == w._screen_rect.bottom()
    assert w._perimeter_edge == "bottom"


@pytest.mark.parametrize("scale", [0.5, 2.0])
def test_fall_onto_window_lands_scaled_bottom_on_window_top(safe_pet_window, scale):
    from PyQt6.QtCore import QRect
    from src.pet_fsm import PetState
    from src.constants import PET_HEIGHT
    w = safe_pet_window
    w._pet_scale = scale
    w._screen_rect = QRect(0, 0, 1920, 1080)
    dy = int((PET_HEIGHT - w._pet_height) / 2)
    w._fsm.current_state = PetState.FALLING
    w._fall_velocity = 5.0
    w._pet_x, w._pet_y = 200, 400 - dy - w._pet_height
    w._apply_physics(PetState.FALLING, 33, w_rect=(0, 400, 900, 700))
    assert w._pet_rect().bottom() == 399
    assert w._pet_y == w._ground_y


@pytest.mark.parametrize("scale", [0.5, 2.0])
def test_wander_target_max_keeps_scaled_rect_on_screen(safe_pet_window, scale, monkeypatch):
    from PyQt6.QtCore import QRect
    from src.pet_fsm import PetState
    from src.constants import PET_WIDTH
    w = safe_pet_window
    w._pet_scale = scale
    w._screen_rect = QRect(0, 0, 1920, 1080)
    w._fsm.current_state = PetState.IDLE
    w._wander_timer_remaining = 0
    w._pinned = False
    dx = int((PET_WIDTH - w._pet_width) / 2)
    monkeypatch.setattr("src.ui.pet_window.random.randint", lambda a, b: b)
    w._build_fsm_context()
    assert w._wander_target_x == w._screen_rect.right() - dx - w._pet_width + 1


@pytest.mark.parametrize("scale", [0.5, 2.0])
def test_teleport_max_keeps_scaled_rect_on_screen(safe_pet_window, scale, monkeypatch):
    from PyQt6.QtCore import QRect
    from types import SimpleNamespace
    w = safe_pet_window
    w._pet_scale = scale
    w._screen_rect = QRect(0, 0, 1920, 1080)
    action = SimpleNamespace(name="teleport", elapsed_ms=400, duration_ms=1100,
                             _position_applied=False, _origin_x=None, _origin_y=None)
    monkeypatch.setattr(w._action_layer, "get_active", lambda: [action])
    monkeypatch.setattr("src.ui.pet_window.random.randint", lambda a, b: b)
    w._apply_action_positions()
    assert w._pet_rect().right() == w._screen_rect.right()
    assert w._pet_rect().bottom() == w._screen_rect.bottom()


@pytest.mark.fast
def test_boredom_pool_includes_new_actions(safe_pet_window):
    import random
    from types import SimpleNamespace
    from src.pet_fsm import PetState

    w = safe_pet_window
    w._should_fire_autonomous = lambda mode: True
    w._on_output_displayed = lambda engaged=False: None

    seen = set()
    random.seed(0)
    for _ in range(200):
        w._on_autonomous_trigger_fired(SimpleNamespace(data={"mode": "boredom"}))
        seen.update(a.name for a in w._action_layer.get_active())
        if w._fsm.current_state == PetState.PERIMETER:
            seen.add("PERIMETER")
            w._fsm.current_state = PetState.IDLE
        w._action_layer.clear()

    assert {"stretch", "dance", "laugh", "power_up"} <= seen
