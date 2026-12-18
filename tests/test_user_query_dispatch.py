import pytest
from unittest.mock import MagicMock, patch
from src.ui.pet_window import PetWindow
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QWidget


class _FakeWorker(QThread):
    response_ready = pyqtSignal(list)
    error_occurred = pyqtSignal(str)
    partial_response = pyqtSignal(str)
    session_created = pyqtSignal(str)
    brain_update_ready = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._fake_running = True

    def isRunning(self):  # noqa: N802 - Qt API name
        return self._fake_running

    def start(self, *a, **kw):  # never actually runs a thread
        pass

    def abort(self):
        pass

    def quit(self):
        pass

pytestmark = pytest.mark.usefixtures("app")


class TestUserQueryDispatch:
    def setup_method(self):
        def mock_init(self, *a, **kw):
            QWidget.__init__(self)
        with patch.object(PetWindow, '__init__', mock_init):
            self.pw = PetWindow()
        self.pw._last_mode = "user_input"
        self.pw._current_user_input = "hi"
        self.pw._dispatch_structured = MagicMock()
        self.pw._response_manager = MagicMock()
        self.pw._response_manager.remaining.return_value = 10
        self.pw._response_manager.thought_pool = MagicMock()
        self.pw._response_manager.thought_pool._threshold = 5
        self.pw._opencode_worker = None
        self.pw._fire_deferred_trigger = MagicMock()
        self.pw._fsm = MagicMock()
        self.pw._fsm.current_state = "IDLE"
        self.pw._events = None
        self.pw._boredom_timer_ms = 0
        self.pw._on_brain_update = MagicMock()

    def test_on_response_ready_with_user_input(self):
        self.pw._on_response_ready([{"thought": "t", "dialogue": "d", "type": "idle_thought"}])
        self.pw._dispatch_structured.assert_called_once_with(
            {"thought": "t", "dialogue": "d", "type": "idle_thought"},
            force=True,
            user_input="hi",
        )
        assert self.pw._current_user_input == ""

    def test_on_response_ready_with_autonomous_input(self):
        self.pw._last_mode = "boredom"
        self.pw._current_user_input = ""
        self.pw._on_response_ready([{"thought": "t", "dialogue": "d", "type": "idle_thought"}])
        self.pw._dispatch_structured.assert_called_once_with(
            {"thought": "t", "dialogue": "d", "type": "idle_thought"},
            force=False,
            user_input="",
        )

    def test_on_response_ready_extracts_brain_update(self):
        items = [
            {"thought": "t", "dialogue": "d", "type": "idle_thought",
             "brain_update": {"user_habits": ["codes at night"]}},
        ]
        self.pw._on_response_ready(items)
        self.pw._on_brain_update.assert_called_once_with({"user_habits": ["codes at night"]})
        assert "brain_update" not in items[0]
        self.pw._dispatch_structured.assert_called_once()

    def test_on_response_ready_extracts_only_first_brain_update(self):
        items = [
            {"thought": "t1", "dialogue": "d1", "type": "idle_thought",
             "brain_update": {"user_habits": ["a"]}},
            {"thought": "t2", "dialogue": "d2", "type": "observation",
             "brain_update": {"pet_quirks": ["b"]}},
        ]
        self.pw._on_response_ready(items)
        self.pw._on_brain_update.assert_called_once_with({"user_habits": ["a"]})
        assert "brain_update" not in items[0]
        assert "brain_update" not in items[1]

    def test_on_response_ready_no_brain_update(self):
        items = [{"thought": "t", "dialogue": "d", "type": "idle_thought"}]
        self.pw._on_response_ready(items)
        self.pw._on_brain_update.assert_not_called()


def _make_dispatch_window(app):
    def mock_init(self, *a, **kw):
        QWidget.__init__(self)
    with patch.object(PetWindow, '__init__', mock_init):
        pw = PetWindow()
    from src.llm.orchestrator import LLMOrchestrator
    pw._llm_orchestrator = LLMOrchestrator(lambda req: _FakeWorker())
    pw._opencode_worker = pw._llm_orchestrator.submit(
        __import__("src.llm.orchestrator", fromlist=["LLMRequest"]).LLMRequest("first"))
    pw._context_manager = MagicMock()
    pw._context_manager.build_user_trigger.return_value = "prompt"
    pw._context_manager.build_autonomous_trigger.return_value = "prompt"
    pw._ide_mode = False
    pw._opencode_session_id = "s1"
    pw._autonomous_query_pending = True
    pw._deferred_trigger_params = {"mode": "x"}
    pw._on_response_ready = MagicMock()
    pw._on_partial_response = MagicMock()
    pw._on_session_created = MagicMock()
    pw._on_brain_update = MagicMock()
    return pw


class TestDispatchPreempt:
    def test_user_prompt_not_dropped_when_preempting(self, app):
        pw = _make_dispatch_window(app)
        first = pw._opencode_worker
        with patch("src.system.screen_reader.ScreenReader.get_foreground_text", return_value=""):
            pw._dispatch_trigger(mode="user_input", user_input="second", is_autonomous=False)
        assert pw._opencode_worker is not None
        assert pw._opencode_worker is not first

    def test_code_analysis_error_clears_pending(self, app):
        pw = _make_dispatch_window(app)
        pw._code_analysis_worker = MagicMock()
        pw._on_code_analysis_error("boom")
        assert pw._autonomous_query_pending is False
        assert pw._code_analysis_worker is None

    def test_dispatch_structured_survives_wrong_types(self, app):
        pw = _make_dispatch_window(app)
        pw._behavior = MagicMock()
        pw._fsm = MagicMock()
        pw._fsm.current_state = MagicMock()
        pw._show_bubble = MagicMock()
        pw._fsm_bridge = MagicMock()
        pw._history = MagicMock()
        pw._animator = MagicMock()
        pw._last_mode = "user_input"
        pw.interaction_count = 0
        # dialogue int + action list + thought int: must not raise
        pw._dispatch_structured({"dialogue": 123, "action": ["jump"], "thought": 5})
        # valid item still dispatches its bubble
        pw._dispatch_structured({"dialogue": "hello there", "action": "jump"})
        pw._show_bubble.assert_called_with("hello there")

    def test_master_tick_swallows_behavior_errors(self, app):
        # audit 14: re-raising in the timer slot crash-looped every tick.
        pw = _make_dispatch_window(app)
        pw._behavior = MagicMock()
        pw._behavior.tick.side_effect = RuntimeError("boom")
        pw._idle_seconds = 0.0
        pw._last_master_tick_time = 0.0
        pw._screen_time_tick = 0
        pw._master_tick()  # must not raise
        pw._master_tick()  # ...and again next tick

    def test_deferred_discard_clears_pending(self, app):
        pw = _make_dispatch_window(app)
        pw._deferred_trigger_params = {"mode": "active_chat", "is_autonomous": True}
        pw._current_apm = 999
        pw._gcd_expiry_timestamp = 0
        pw._fsm = MagicMock()
        pw._fire_deferred_trigger()
        assert pw._autonomous_query_pending is False
