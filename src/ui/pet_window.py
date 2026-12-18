# src/pet_window.py
from __future__ import annotations
import copy
import json
import logging
from typing import Any
import random
import re
import sys
import tempfile
import threading
import time
import warnings
from datetime import datetime
from pathlib import Path
from PyQt6.QtWidgets import QWidget, QApplication, QLineEdit, QSystemTrayIcon, QDialog
from PyQt6.QtCore import Qt, QTimer, QPoint, QRect, QEvent, QThread, pyqtSlot
from PyQt6.QtGui import QPainter, QPixmap, QIcon, QColor

from src.constants import (
    FSM_TICK_MS, PET_WIDTH, PET_HEIGHT, GROUND_PADDING_PX,
    GRAVITY_ACCELERATION, WANDER_SPEED_PX, APM_HYPER_THRESHOLD,
    INPUT_WIDTH, INPUT_HEIGHT, INPUT_Y_OFFSET,
    BOREDOM_TIMEOUT_SEC,
    AUTONOMOUS_QUERY_INTERVAL_SEC,
    BRAIN_PATH, RESPONSE_CACHE_PATH,
    THOUGHTS_LOG_PATH,
    SILENCE_THRESHOLD, ENGAGED_THRESHOLD, BASE_INTERVAL_SEC,
    MAX_BACKOFF_SEC, BACKOFF_MULTIPLIER,
    BUBBLE_QUEUE_MAX_SIZE, BUBBLE_MAX_CHARS,
    PERIMETER_FALL_CHANCE,
    RISKY_KEYWORDS,
    APM_PANIC_THRESHOLD_LOW, APM_PANIC_THRESHOLD_HIGH, APM_PANIC_COOLDOWN_SEC,
    BUBBLE_MS_PER_CHAR, BUBBLE_MIN_DURATION_MS, BUBBLE_MAX_DURATION_MS,
    TYPEWRITER_TICK_MS, TYPEWRITER_CHARS_PER_TICK,
)
from src.pet_fsm import PetFSM, PetState, FSMContext
from .pet_renderer import PetRenderer, RenderContext
from .context_menu import PetContextMenu
warnings.filterwarnings("ignore", category=DeprecationWarning, message="OpencodeWorker is deprecated.*")
from src.llm import (
    ContextManager,
    OpencodeWorker,
    OpenCodeSessionManager,
    ProviderGateway,
    LLMOrchestrator,
    LLMRequest,
)
from src.llm.interactive_fast_path import InteractiveFastPath
from src.memory import Memory
from src.memory import EmbeddingEngine, RAGRetriever
from src.history import History
from src.write_coalescer import WriteCoalescer
from src.diary_store import DiaryStore
from src.action_layer import ActionLayer

from src.system import (
    APMWorker,
    ClickThroughManager,
    EventStreamWorker,
    ScreenReader,
    TTSWorker,
    TypingBuffer,
    get_active_window_title,
    normalize_window_title,
)


from src.fsm_bridge import FSMActionBridge
from src.mcp_server import MCPServer
from src.animator import EmotionAnimator
from src.events import get_event_bus, EventType, Event
from src.autonomy import AutonomousResponseManager, BehaviorController

logger = logging.getLogger(__name__)


def union_rect(rects) -> QRect:
    """Bounding union of QRects or (x, y, w, h) tuples; empty QRect if none.

    Pure (no QApplication state) so multi-monitor layouts — including a
    monitor left of the primary at negative global x — unit-test headlessly.
    """
    out = QRect()
    for r in rects:
        q = r if isinstance(r, QRect) else QRect(*r)
        out = q if out.isEmpty() else out.united(q)
    return out


def _union_of_screens(available: bool = True) -> QRect:
    rects = [
        s.availableGeometry() if available else s.geometry()
        for s in QApplication.screens()
    ]
    return union_rect(rects)


def _app_icon() -> QIcon:
    """Daemon logo (assets/daemon.ico; bundled as datas, same layout frozen)."""
    path = Path(__file__).resolve().parent.parent.parent / "assets" / "daemon.ico"
    return QIcon(str(path)) if path.exists() else QIcon()


class PetWindow(QWidget):
    def __init__(
        self,
        opencode_enabled: bool = True,
        skill_ready: bool = False,
        initial_state: dict | None = None,
        memory_path: str | None = None,
        history_path: str | None = None,
        pet_id: str = "kenny",
        plugin_registry: object = None,
        **kwargs
    ) -> None:
        if "agy_enabled" in kwargs:
            opencode_enabled = kwargs.pop("agy_enabled")
        super().__init__()
        self._pet_id = pet_id
        self._opencode_enabled = opencode_enabled
        self._plugin_registry = plugin_registry
        initial_state = initial_state or {}
        self._initial_state = initial_state
        self.mood_score = initial_state.get("mood", 0)
        self.interaction_count = initial_state.get("interactions", 0)

        self.screen_time = self._initial_state.get("screen_time", {})
        self.screen_time_date = self._initial_state.get("screen_time_date", "")
        today = datetime.now().strftime("%Y-%m-%d")
        if self.screen_time_date != today:
            self.screen_time = {}
            self.screen_time_date = today
        self._screen_time_tick = 0
        self._skill_ready = skill_ready
        self._force_quit = False
        self._click_through: ClickThroughManager | None = None
        self._setup_window()

        self._cached_window_rect = None
        self._window_rect_cache_tick = 0
        self._WINDOW_RECT_CACHE_TICKS = 10

        self._refresh_screen_rect()
        self._connect_screen_signals()

        from src.config import load_config, session_get, DEFAULT_SERVER_URL
        self._config = load_config(validate=False)
        self._llm_provider = self._config.get("llm", {}).get("engine", "opencode")
        self._provider_gateway = ProviderGateway(preferred=self._llm_provider)
        self._interactive_session_manager = OpenCodeSessionManager(
            self._config.get("llm", {}).get("server_url", ""),
        )

        # Session-only fallback: if Ollama was unreachable at boot, use opencode
        # for this session. daemon_config.json is NOT modified.
        # default=True so modes without a health probe (--no-opencode) are unaffected.
        if self._llm_provider == "ollama" and not session_get("ollama_available", True):
            logger.warning(
                "Ollama unavailable at boot — falling back to opencode for this session. "
                "daemon_config.json is unchanged."
            )
            self._llm_provider = "opencode"
            self._provider_gateway.preferred = "opencode"

        self._ollama_manager = None
        if self._llm_provider == "ollama":
            self._ensure_ollama_manager()

        self._pet_scale = self._config.get("pet", {}).get("scale", 1.0)
        self._pet_opacity = self._config.get("pet", {}).get("opacity", 0.85)
        self.setWindowOpacity(self._pet_opacity)
        self._pet_speed_multiplier = self._config.get("pet", {}).get("speed_multiplier", 1.0)
        self._chattiness = self._config.get("pet", {}).get("chattiness", 1.0)

        self._scale = QApplication.primaryScreen().devicePixelRatio()
        self._ground_y = self._compute_ground_y()

        self._pet_x = 100
        self._pet_y = self._ground_y

        self._fall_velocity = 0.0
        self._last_window_rect = None
        self._drag_offset = QPoint(0, 0)
        self._drag_velocity_x = 0.0
        self._drag_velocity_y = 0.0
        self._drag_start_time = 0.0

        self._last_drag_pos = QPoint(0, 0)
        self._wander_target_x: int | None = None
        self._wander_direction = 1
        self._perimeter_edge: str = "bottom"
        self._perimeter_facing: str = "right"
        self._anim_tick = 0
        self._wander_timer_remaining = random.randint(15000, 45000)

        self._current_apm = 0
        self._hyper_sustained = 0.0
        self._hyper_cooldown = 0.0
        self._hyper_color_index = 0
        self._hyper_flash_timer = QTimer(self)
        self._hyper_flash_timer.setInterval(125)
        self._hyper_flash_timer.timeout.connect(self._cycle_hyper_color)
        self._hyper_flash_timer.start()

        # APM Hysteresis state
        self._apm_state = "normal"
        self._last_apm_state_change = 0.0
        self._last_apm = 0

        # D2: parse failure cooldown — track consecutive failures for backoff
        self._parse_failure_count = 0
        self._last_parse_failure_time = 0.0

        self._last_mode = ""
        self._idle_seconds = 0.0
        self._state_elapsed_ms = 0
        self._screen_time_tick = 0
        self._build_event: str | None = None

        self._fsm = PetFSM()
        self._renderer = PetRenderer()
        self._animator = EmotionAnimator()

        self._pinned = False
        self._forced_sleep = False

        self._context_menu = PetContextMenu(self)
        self._context_menu.signals.quit_requested.connect(self._force_quit_app)
        self._context_menu.signals.recall_memory.connect(self._on_recall_memory)
        self._context_menu.signals.recall_history.connect(self._on_recall_history)
        self._context_menu.signals.pin_toggle.connect(self._on_pin_toggle)
        self._context_menu.signals.restart_brain.connect(self._on_restart_brain)
        self._context_menu.signals.thought_log.connect(self._open_thought_log)
        self._context_menu.signals.settings_requested.connect(self._open_settings)
        self._context_menu.signals.sleep_toggle.connect(self._on_sleep_toggle)
        self._context_menu.signals.mute_toggle.connect(self._on_mute_toggle)
        self._context_menu.signals.wipe_memory.connect(self._on_wipe_memory)
        self._context_menu.signals.observability_requested.connect(self._open_observability_url)
        self._context_menu.signals.talk_requested.connect(self._on_talk_requested)
        self._context_menu.signals.setup_wizard.connect(self._open_onboarding)
        self._context_menu.signals.check_updates.connect(self._on_check_updates)

        self._apm_worker = APMWorker()
        self._apm_worker.apm_updated.connect(self._on_apm_updated)
        self._apm_worker.hotkey_triggered.connect(self._on_global_hotkey)
        self._apm_worker.start()

        from src.system.active_window import get_foreground_hwnd
        self._typing_buffer = TypingBuffer(foreground_hwnd_provider=get_foreground_hwnd)
        self._typing_buffer.start()

        self._lsp_debounce_timer = QTimer(self)
        self._lsp_debounce_timer.setSingleShot(True)
        self._lsp_debounce_timer.setInterval(5000)
        self._lsp_debounce_timer.timeout.connect(self._on_lsp_timeout)

        self._event_worker = None
        if self._llm_provider == "opencode":
            self._start_event_worker()

        self._tts = TTSWorker(config=self._config)
        self._tts.start()
        if not self._config.get("tts", {}).get("enabled", True):
            self._tts.set_enabled(False)

        # MCP FSM bridge — thread-safe signal relay between MCP server and Qt main thread
        self._fsm_bridge = FSMActionBridge()
        self._fsm_bridge.request.connect(self._on_mcp_fsm_action)
        self._fsm_bridge.toast_request.connect(self._on_toast_requested)
        self._fsm_bridge.reminder_request.connect(self._on_reminder_request)
        self._fsm_bridge.fsm_action_requested.connect(lambda action: self._on_mcp_fsm_action(action, None, None))
        self._reminders = {}
        if hasattr(self._fsm_bridge, "summarize_requested"):
            self._fsm_bridge.summarize_requested.connect(self._handle_summarize_request)
        self._bubble_queue: list[tuple[str, float]] = []
        self._bubble_text = ""
        self._bubble_timer_ms = 0
        self._bubble_pages: list[str] = []
        self._bubble_page_index = 0
        self._typewriter_buffer = ""
        self._typewriter_pos = 0
        self._typewriter_active = False
        self._typewriter_chars_per_tick = self._config.get("visuals", {}).get("typewriter_chars_per_tick", TYPEWRITER_CHARS_PER_TICK)
        self._typewriter_tick_ms = self._config.get("visuals", {}).get("typewriter_tick_ms", TYPEWRITER_TICK_MS)
        self._typewriter_timer = QTimer(self)
        self._typewriter_timer.timeout.connect(self._tick_typewriter)
        brain_path = str(self._config.get("storage", {}).get("brain_path", BRAIN_PATH)).replace("{pet_id}", self._pet_id)

        self._memory = Memory(path=brain_path)
        self._history = History(path=brain_path)
        self._diary_path = brain_path

        self._diary_store = DiaryStore(self._diary_path)
        self._action_layer = ActionLayer()
        self._rag_retriever = RAGRetriever(
            EmbeddingEngine(),
            records=self._rag_records(),
        )
        self._interactive_fast_path = InteractiveFastPath(
            self._memory, self._rag_retriever,
        )
        self._fsm_bridge.action_triggered.connect(self._on_mcp_expression_action)
        self._fsm_bridge.action_requested.connect(self.trigger_state_override)
        self._mcp_server = MCPServer(
            fsm_bridge=self._fsm_bridge, memory=self._memory,
            diary_store=self._diary_store, history=self._history,
            config=self._config.get("consent", {}),
            features=self._config.get("features", {}),
            action_layer=self._action_layer,
            rag_retriever=self._rag_retriever,
            activity_provider=self._activity_snapshot,
        )
        # Keep compatibility wrappers and test doubles bound to same action
        # boundary as production MCP server.
        self._mcp_server._fsm_bridge = self._fsm_bridge
        self._mcp_server._action_layer = self._action_layer
        self._mcp_server._config = self._config.get("consent", {})
        self._mcp_server._features = self._config.get("features", {})
        self._write_coalescer = WriteCoalescer(
            memory=self._memory, history=self._history,
            diary_store=self._diary_store,
            parent=self,
        )
        self._memory._coalescer = self._write_coalescer
        self._history._coalescer = self._write_coalescer
        self._init_diary()

        self._context_manager = ContextManager(
            memory=self._memory, history=self._history,
            rag_retriever=self._rag_retriever,
        )
        self._response_manager = AutonomousResponseManager(
            cache_path=str(RESPONSE_CACHE_PATH).replace("{pet_id}", self._pet_id),
            write_coalescer=self._write_coalescer,
        )
        self._response_manager.thought_pool.refill_needed.connect(self._on_refill_needed)
        self._response_manager.thought_pool.pool_refilled.connect(self._on_pool_refilled)
        self._response_manager.thought_pool.refill_failed.connect(self._on_refill_failed)
        self._response_manager.start()
        self._log_data_state("Startup+Cache")

        # Event bus for decoupled communication
        self._events = get_event_bus()

        from src.ui.mode_manager import ModeManager
        from pathlib import Path
        from src.constants import STORAGE_DIR
        self._mode_manager = ModeManager(
            persist_path=str(Path(STORAGE_DIR) / "pet_mode.json")
        )
        self._mode_manager.load()
        self._mode_manager.on_mode_changed(self._on_mode_changed)
        self._code_issues_buffer: list[dict] = []
        self._code_analysis_worker = None
        self._render_coding_mode: bool = self._mode_manager.is_coding_mode()
        self._last_focus_out_time: float = 0.0

        # BehaviorController — autonomous behavior engine
        self._behavior = BehaviorController(
            event_bus=self._events,
            response_manager=self._response_manager,
            typing_buffer=self._typing_buffer,
            fsm=self._fsm,
            animator=self._animator,
            opencode_enabled=self._opencode_enabled,
            chattiness=self._chattiness,
            plugin_registry=self._plugin_registry,
        )

        self._typing_last_len = 0
        self._typing_debounce_timer = QTimer(self)
        self._typing_debounce_timer.setSingleShot(True)
        self._typing_debounce_timer.setInterval(2000)
        self._typing_debounce_timer.timeout.connect(self._on_typing_debounce)
        self._typing_buffer.text_updated.connect(self._typing_debounce_timer.start)

        self._write_coalescer.start()

        self._install_crash_recovery_hook()

        if not (initial_state or {}).get("first_run_done", False):
            self._bubble_queue = [
                ("Hey! I'm Kenny! Nice to meet ya.", 0.0),
                ("Double-click me if you wanna ask opencode anything, alright?", 0.0),
                ("Right-click me for options. D-d-don't click too hard though!", 0.0),
            ]
            self._greeting_timer = QTimer(self)
            self._greeting_timer.setSingleShot(True)
            self._greeting_timer.setInterval(1500)
            self._greeting_timer.timeout.connect(self._show_greeting_bubble)
            self._greeting_timer.start()


        self._bubble_text = ""
        self._bubble_timer_ms = 0
        self._bubble_rect = QRect()
        self._opencode_worker: OpencodeWorker | None = None
        self._llm_orchestrator = LLMOrchestrator(self._make_worker_for_request)
        self._boredom_timer_ms: int = BOREDOM_TIMEOUT_SEC * 1000
        self._autonomous_query_pending: bool = False
        self._boredom_retry_count: int = 0
        self._ide_mode: bool = False
        self._boredom_retry_timer: QTimer | None = None
        self._boredom_retry_max: int = 3
        self._boredom_retry_delay: int = 2000  # 2 seconds
        self._animation_override_active: bool = False
        self._session_active: bool = False
        self._opencode_session_id: str | None = None
        self._triggered_action: str | None = None
        self._last_daemon_action: str = "idle"
        self._refill_workers: dict[str, OpencodeWorker] = {}
        self._refill_workers_lock = threading.Lock()
        # Persistent LLM session — removed as part of stateless MCP pipeline migration
        # self._llm_session_state = load_session()  # Removed: strands/session

        self._consecutive_silent = 0
        self._consecutive_engaged = ENGAGED_THRESHOLD
        self._idle_backoff_seconds = 0.0
        self._last_context_snapshot = None

        self._deferred_trigger_params: dict | None = None

        self._brain_disconnected = False
        self._refill_in_progress = False
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(10_000)
        self._health_timer.timeout.connect(self._on_health_check)
        self._health_timer.start()

        # Refill worker state
        self._last_refill_attempt = 0.0
        self._refill_failed_count = 0

        # Monotonic time tracking for drift-free timers
        self._last_tick_time = time.monotonic()
        self._last_master_tick_time = time.monotonic()
        self._tick_log_state: dict = {}

        self._input_field = QLineEdit(self)
        self._input_field.setFixedSize(INPUT_WIDTH, INPUT_HEIGHT)
        self._input_field.setPlaceholderText("Ask opencode anything…")
        self._input_field.setStyleSheet(
            "QLineEdit { background: #1A1A2E; color: #E0E0E0; "
            "border: 1px solid #5B8DEF; border-radius: 4px; padding: 2px 6px; }"
        )
        self._input_field.hide()
        self._input_field.returnPressed.connect(self._on_input_submitted)
        self._input_field.installEventFilter(self)

        # ── Timers (started after all variables initialized) ──────────────────
        self._fsm_timer = QTimer(self)
        self._fsm_timer.setInterval(FSM_TICK_MS)
        self._fsm_timer.timeout.connect(self._tick)
        self._fsm_timer.start()

        from src.constants import BEHAVIOR_TICK_MS
        self._behavior_timer = QTimer(self)
        self._behavior_timer.setInterval(BEHAVIOR_TICK_MS)
        self._behavior_timer.timeout.connect(self._master_tick)
        self._behavior_timer.start()

        self._tray_icon = self._build_tray()
        self._tray_icon.show()

        if skill_ready and not initial_state.get("skill_greeted", False):
            self._show_bubble("Oh god! My memory is active! Don't look in there!")

        self._boot_timer = QTimer(self)
        self._boot_timer.setSingleShot(True)
        self._boot_timer.setInterval(500)
        self._boot_timer.timeout.connect(self._on_boot_complete)
        self._boot_timer.start()
        if hasattr(self._mcp_server, "start"):
            self._mcp_server.start()

        # Wire EventBus subscriber for autonomous triggers from BehaviorController
        self._events.subscribe(
            EventType.AUTONOMOUS_TRIGGER_FIRED,
            self._on_autonomous_trigger_fired,
        )
        self._events.subscribe(EventType.CODING_SCAN_TRIGGERED, self._on_coding_scan)

        # Wire IDE mode transition handlers
        self._events.subscribe(
            EventType.IDE_MODE_ENTERED,
            self._on_ide_mode_entered,
        )
        self._events.subscribe(
            EventType.IDE_MODE_EXITED,
            self._on_ide_mode_exited,
        )

    def _setup_window(self) -> None:
        self.setWindowIcon(_app_icon())
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # Cover the union of all screens so the pet can roam every monitor.
        union = _union_of_screens(available=False)
        if union.isEmpty():
            union = QApplication.primaryScreen().geometry()
        self._union_origin = union.topLeft()
        self.setGeometry(union)
        self.show()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._click_through is None:
            hwnd = int(self.winId())
            self._click_through = ClickThroughManager(hwnd, self._get_click_geometry)

    def _get_click_geometry(self) -> QRect:
        rect = self._pet_rect()
        top_left = self.mapToGlobal(rect.topLeft())
        bottom_right = self.mapToGlobal(rect.bottomRight())
        rect = QRect(top_left, bottom_right)
        if self._bubble_text and hasattr(self, '_bubble_rect') and not self._bubble_rect.isEmpty():
            bubble_tl = self.mapToGlobal(self._bubble_rect.topLeft())
            bubble_br = self.mapToGlobal(self._bubble_rect.bottomRight())
            rect = rect.united(QRect(bubble_tl, bubble_br))
        if hasattr(self, '_input_field') and self._input_field.isVisible():
            input_geom = self._input_field.geometry()
            input_tl = self.mapToGlobal(input_geom.topLeft())
            input_br = self.mapToGlobal(input_geom.bottomRight())
            rect = rect.united(QRect(input_tl, input_br))
        return rect

    def _local_screen_rect(self) -> QRect:
        """Union available rect in LOCAL window coords (origin at window top-left)."""
        sr = getattr(self, "_screen_rect", None)
        if sr is not None:
            return sr
        return QRect(0, 0, self.width(), self.height())

    def _connect_screen_signals(self) -> None:
        # Qt6 exposes screenAdded/screenRemoved/primaryScreenChanged on
        # QApplication (no screensChanged); per-screen geometry signals
        # cover resolution/taskbar changes on a stable monitor set.
        if getattr(self, "_screen_signals_connected", False):
            return
        self._screen_signals_connected = True
        app = QApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._on_screen_geometry_changed)
            app.screenRemoved.connect(self._on_screen_geometry_changed)
            app.primaryScreenChanged.connect(self._on_screen_geometry_changed)
        for s in QApplication.screens():
            s.geometryChanged.connect(self._on_screen_geometry_changed)
            s.availableGeometryChanged.connect(self._on_screen_geometry_changed)

    def _refresh_screen_rect(self) -> None:
        """Recompute union geometry; resize window; keep pet's global spot.

        _screen_rect stays LOCAL (0,0,w,h) because _pet_x/_pet_y are local:
        the old primary-only rect only worked because the primary sat at
        global (0,0). Per-screen DPR mismatch (mixed-DPI monitors) is an
        accepted v1 limitation — _scale still follows the primary screen.
        """
        geom = _union_of_screens(available=False)
        avail = _union_of_screens(available=True)
        if geom.isEmpty() or avail.isEmpty():
            return
        old_origin = getattr(self, "_union_origin", geom.topLeft())
        if self.geometry() != geom:
            self.setGeometry(geom)
        self._union_origin = geom.topLeft()
        self._screen_rect = QRect(0, 0, avail.width(), avail.height())
        if hasattr(self, "_pet_x"):
            # Window origin moved: shift local pet pos so global pos is stable.
            self._pet_x += old_origin.x() - geom.left()
            self._pet_y += old_origin.y() - geom.top()
            sr = self._screen_rect
            dx, dy = self._pet_rect_dx, self._pet_rect_dy
            self._pet_x = max(sr.left() - dx, min(self._pet_x, sr.right() - dx - self._pet_width + 1))
            self._pet_y = max(sr.top() - dy, min(self._pet_y, sr.bottom() - dy - self._pet_height + 1))

    def _on_screen_geometry_changed(self, *args) -> None:
        for a in args:  # newly added screen: hook its geometry signals too
            if hasattr(a, "geometryChanged"):
                a.geometryChanged.connect(self._on_screen_geometry_changed)
                a.availableGeometryChanged.connect(self._on_screen_geometry_changed)
        self._refresh_screen_rect()

    def _compute_ground_y(self) -> int:
        screen = self._screen_rect
        # _pet_y where the SCALED rect's bottom sits GROUND_PADDING_PX above
        # the screen bottom (painter scales about the pet center).
        return (screen.bottom() - GROUND_PADDING_PX
                - self._pet_rect_dy - self._pet_height + 1)

    def _get_logical_window_rect(self):
        try:
            from src.system.active_window import get_window_rect
            r = get_window_rect(int(self.winId()))
            if r:
                s = self._scale if hasattr(self, '_scale') and self._scale > 0 else 1.0
                # _pet_x/_pet_y are LOCAL (union-origin-relative): convert the
                # global logical rect into that space, or every perch/fall
                # comparison breaks when the union origin isn't (0, 0).
                origin = getattr(self, "_union_origin", None)
                ox = origin.x() if origin is not None else self.geometry().left()
                oy = origin.y() if origin is not None else self.geometry().top()
                return (int(r[0]/s) - ox, int(r[1]/s) - oy,
                        int(r[2]/s) - ox, int(r[3]/s) - oy)
        except Exception:
            pass
        return None

    def _update_ground_y(self, rect=None) -> None:
        base_ground = self._compute_ground_y()
        self._ground_y = base_ground
        
        if rect is None:
            rect = self._get_logical_window_rect()
        if rect:
            left, top, right, bottom = rect
            pet_center_x = self._pet_x + PET_WIDTH // 2
            # Ensure window is valid and not maximized at negative coords
            if 0 < top <= base_ground and left <= pet_center_x <= right:
                self._ground_y = top - self._pet_rect_dy - self._pet_height

        if self._pet_y > base_ground:
            self._pet_y = base_ground
        elif self._pet_y < self._ground_y and self._fsm.current_state not in (PetState.FALLING, PetState.DRAGGED, PetState.PERIMETER) and time.time() - getattr(self, '_last_land_time', 0) >= 0.5:
            self._fsm.transition_to(PetState.FALLING)

    def _cycle_hyper_color(self) -> None:
        self._hyper_color_index = (self._hyper_color_index + 1) % 4

    def _on_apm_updated(self, apm: int) -> None:
        self._current_apm = apm
        self._behavior.set_apm(apm)
        try:
            from src.observability import update_apm
            update_apm(apm)
        except Exception:
            pass
        if apm > 0:
            self._boredom_timer_ms = BOREDOM_TIMEOUT_SEC * 1000
            self._behavior.on_activity_detected()
            # Cancel any pending boredom retry — activity detected
            self._boredom_retry_count = 0
            if self._boredom_retry_timer is not None:
                self._boredom_retry_timer.stop()
                self._boredom_retry_timer = None

        # APM Hysteresis - prevent overreactions to normal variations
        current_time = time.time()
        apm_state_changed = False

        if apm <= APM_PANIC_THRESHOLD_LOW:
            if self._apm_state != "low":
                self._apm_state = "low"
                apm_state_changed = True
        elif apm >= APM_PANIC_THRESHOLD_HIGH:
            if self._apm_state != "high":
                self._apm_state = "high"
                apm_state_changed = True
        else:
            if self._apm_state not in ("low", "high"):
                self._apm_state = "normal"
                apm_state_changed = True

        if apm_state_changed:
            self._last_apm_state_change = current_time
            self._events.publish(Event(
                type=EventType.APM_THRESHOLD_CROSSED,
                source="pet_window",
                data={"apm": apm, "state": self._apm_state}
            ))

        # Only trigger panic reactions if enough time has passed since last state change
        if (current_time - self._last_apm_state_change) < APM_PANIC_COOLDOWN_SEC:
            return

        # React to significant APM changes only
        if not hasattr(self, "_last_apm_panic_time"):
            self._last_apm_panic_time = 0.0
            
        if (current_time - self._last_apm_panic_time) < APM_PANIC_COOLDOWN_SEC:
            pass # Skip if we just panicked
        elif apm <= APM_PANIC_THRESHOLD_LOW and hasattr(self, "_last_apm"):
            if apm < self._last_apm * 0.5:  # 50% drop threshold
                self._trigger_apm_panic("low")
                self._last_apm_panic_time = current_time
        elif apm >= APM_PANIC_THRESHOLD_HIGH and hasattr(self, "_last_apm"):
            if apm > self._last_apm * 1.5:  # 50% increase threshold
                self._trigger_apm_panic("high")
                self._last_apm_panic_time = current_time

        self._last_apm = apm

    def _trigger_apm_panic(self, panic_type: str) -> None:
        """Trigger panic reaction to significant APM changes."""
        from src.pet_fsm import PetState
        # D1: Skip APM panic if thought pool is too empty — the panic bubble
        # would lock the GCD and prevent pool refill from displaying
        if self._response_manager.remaining() < 3 and panic_type == "low":
            logger.debug("Skipping APM panic (pool starved, remaining=%d)",
                         self._response_manager.remaining())
            return
        if panic_type == "low":
            self._show_bubble("Why is my APM so low? I can't even think!")
            # Don't use THINKING here as it expects an opencode worker to release it
            self._fsm.current_state = PetState.IDLE 
            self._action_layer.trigger("look_away")
        elif panic_type == "high":
            self._show_bubble("My APM just spiked! I'm hyperventilating!")
            self._fsm.current_state = PetState.IDLE
            self._fsm.transition_to(PetState.HYPER)

    def _master_tick(self) -> None:
        """Delegate autonomous behavior to BehaviorController.

        Uses time.monotonic() for drift-free behavioral timing.
        """
        if self.__dict__.get('_force_quit', False):
            return
        try:
            now = time.monotonic()
            self._behavior.set_idle_seconds(self._idle_seconds)
            self._behavior.tick(now - self._last_master_tick_time)
            self._last_master_tick_time = now

            self._screen_time_tick += 1
            if self._screen_time_tick >= 10:
                self._update_screen_time()
                self._screen_time_tick = 0
        except Exception as e:
            # Log and continue: re-raising here crash-loops every tick.
            self._log_tick_exception("CRASH in _master_tick", e)

    def _log_tick_exception(self, where: str, exc: BaseException) -> None:
        """Log a tick crash at most once per second per (where, type, message)."""
        sig = (where, type(exc).__name__, str(exc))
        now = time.monotonic()
        state = self.__dict__.setdefault("_tick_log_state", {})
        last = state.get(sig)
        if last is not None and now - last < 1.0:
            return
        if len(state) > 64:
            state.clear()
        state[sig] = now
        logger.critical("%s: %s", where, exc, exc_info=True)

    def _schedule_tick_repaint(self, prev_rect, prev_bubble_rect, prev_state) -> None:
        # Particles drift outside the pet/bubble rects: partial repaint would
        # leave trails, so fall back to a full update while any are alive.
        if getattr(self._animator, "has_live_particles", False):
            self.update()
            return
        curr_rect = self._pet_rect()
        bubble_rect = getattr(self, "_bubble_rect", QRect())
        bubble_text = getattr(self, "_bubble_text", "")
        if (prev_state == PetState.SLEEP
                and self._fsm.current_state == PetState.SLEEP
                and not bubble_text
                and prev_bubble_rect.isEmpty() and bubble_rect.isEmpty()
                and curr_rect == prev_rect):
            return  # asleep, stationary, nothing said: skip the 30fps repaint
        if bubble_text and bubble_rect.isEmpty():
            self.update()  # new bubble not yet measured by the painter
            return
        rect = prev_rect.united(curr_rect)
        for b in (prev_bubble_rect, bubble_rect):
            if not b.isEmpty():
                rect = rect.united(b)
        # Margin covers Zzz/dots/particles/aura/tail drawn outside those rects;
        # aura radii scale with the pet, so tie the margin to pet height.
        margin = max(48, int(getattr(self, "_pet_height", 48)))
        self.update(rect.adjusted(-margin, -margin, margin, margin))

    def _update_screen_time(self) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        if self.screen_time_date != today:
            self.screen_time = {}
            self.screen_time_date = today

        from src.system.active_window import get_active_window_title
        window_title = get_active_window_title()
        if not window_title:
            return
            
        if "-" in window_title:
            app_name = window_title.split("-")[-1].strip()
        else:
            app_name = window_title.strip()

        if app_name not in self.screen_time:
            self.screen_time[app_name] = 0
        self.screen_time[app_name] += 10  # Called every 10s

        warn_sec = self._memory.get_all().get("screen_time_warn_sec", 3600)
        if self.screen_time[app_name] == warn_sec:
            # Emit threshold event
            from src.events import Event, EventType
            self._events.publish(Event(
                type=EventType.SCREEN_TIME_THRESHOLD_REACHED,
                source="pet_window",
                data={"app_name": app_name, "duration": self.screen_time[app_name]}
            ))

    def _handle_summarize_request(self, provider_id: str, model_id: str) -> None:
        self._trigger_ghost_summarization()

    def _on_reminder_request(self, action: str, data: dict) -> None:
        logger.debug(f"[Reminders] MCP Request received: {action} with data: {data}")
        if action == "set":
            import uuid
            rem_id = str(uuid.uuid4())[:8]
            msg = data.get("message", "Reminder")
            mins = data.get("time_minutes", 1)
            
            logger.debug(f"[Reminders] Setting reminder {rem_id}: '{msg}' for {mins} minutes.")
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self._fire_reminder(rem_id, msg))
            timer.start(int(mins * 60000))
            
            self._reminders[rem_id] = {
                "message": msg,
                "time_minutes": mins,
                "created_at": time.time(),
                "timer": timer
            }
            # The MCP handler handles the return value (via a future, but since it's async, we just set it)
            if "future" in data:
                data["future"].set_result(rem_id)
        elif action == "get":
            active = []
            for k, v in self._reminders.items():
                active.append({
                    "id": k,
                    "message": v["message"],
                    "time_minutes": v["time_minutes"],
                    "elapsed_minutes": (time.time() - v["created_at"]) / 60.0
                })
            if "future" in data:
                data["future"].set_result(active)
        elif action == "dismiss":
            rem_id = data.get("id")
            if rem_id in self._reminders:
                self._reminders[rem_id]["timer"].stop()
                del self._reminders[rem_id]
                if "future" in data:
                    data["future"].set_result(True)
            else:
                if "future" in data:
                    data["future"].set_result(False)

    def _fire_reminder(self, rem_id: str, msg: str) -> None:
        logger.debug(f"[Reminders] Timer expired for reminder {rem_id}. Firing UI events!")
        if rem_id in self._reminders:
            del self._reminders[rem_id]
        
        # Build the visual trigger
        self._on_toast_requested("Reminder", msg)
        self._bubble_queue.append((msg, time.time()))
        self._show_next_bubble()
        
        # Transition state
        from src.pet_fsm import PetState
        self._fsm.transition_to(PetState.BOUNCING)

    def _on_ollama_ready(self) -> None:
        logger.info("Ollama provider ready")

    def _on_ollama_error(self, msg: str) -> None:
        logger.warning("Ollama provider error: %s", msg)
        self._show_bubble(f"Kenny's brain is offline: {msg}")

    def _ensure_ollama_manager(self) -> None:
        """Create + start the local Ollama manager if not already running.

        Warm-up happens on a background thread inside the manager, so the
        pet UI never stalls while the model loads into memory.
        """
        if self._ollama_manager is not None:
            return
        from src.llm.ollama_manager import OllamaManager
        cfg = self._config.get("llm", {})
        self._ollama_manager = OllamaManager(
            modelfile_path=cfg.get("modelfile_path", "data/Modelfile"),
            model_name=cfg.get("ollama_model", "llama3.2-1b-q8:latest"),
            ollama_url=cfg.get("ollama_url", "http://127.0.0.1:11434"),
            parent=self,
        )
        self._ollama_manager.ready.connect(self._on_ollama_ready)
        self._ollama_manager.error_occurred.connect(self._on_ollama_error)
        self._ollama_manager.start()

    def _teardown_ollama_manager(self) -> None:
        """Stop and release the local Ollama manager (frees the serve process)."""
        if self._ollama_manager is None:
            return
        try:
            self._ollama_manager.ready.disconnect(self._on_ollama_ready)
            self._ollama_manager.error_occurred.disconnect(self._on_ollama_error)
        except Exception:
            pass
        self._ollama_manager.stop()
        self._ollama_manager = None

    def _make_llm_worker(self, **kw: Any) -> Any:
        # Chat + autonomous triggers share the per-run opencode session
        # (faster; owner decision 2026-12-13). Refill/summary/code-scan
        # callers pass ephemeral=True to keep their own session.
        ephemeral = kw.pop("ephemeral", False)
        if self._llm_provider == "ollama":
            from src.llm.ollama_worker import OllamaWorker
            kw.pop("session_id", None)
            kw.pop("schema", None)
            kw.pop("user_input", None)
            worker = OllamaWorker(
                prompt=kw.pop("prompt", ""),
                is_autonomous=kw.pop("is_autonomous", False),
                pet_id=self._pet_id,
                parent=self,
            )
            worker.tool_call_requested.connect(self._on_ollama_tool_call)
            return worker
        from src.llm.opencode_worker import OpencodeWorker
        if not ephemeral:
            manager = getattr(self, "_interactive_session_manager", None)
            if manager is not None:
                kw["session_manager"] = manager
        return OpencodeWorker(parent=self, **kw)

    def _make_worker_for_request(self, request: LLMRequest) -> Any:
        return self._make_llm_worker(
            prompt=request.prompt,
            is_autonomous=request.autonomous,
            timing=request.metadata.get("timing"),
            correlation_id=request.metadata.get("correlation_id", ""),
        )

    def _on_ollama_tool_call(self, name: str, args: dict) -> None:
        if name == "change_visual_state":
            action = args.get("action", "idle")
            target_x = args.get("target_x")
            target_y = args.get("target_y")
            logger.debug("LLM action triggered: %s (target=%s,%s)", action, target_x, target_y)
            from src.mcp_server import EXPRESSION_ACTIONS, VALID_ACTIONS, _is_tool_allowed
            allowed, error = _is_tool_allowed(self._mcp_server, "change_visual_state")
            if not allowed or action not in VALID_ACTIONS:
                logger.warning("Blocked Ollama visual action '%s': %s", action, error or "invalid action")
                return
            if action in EXPRESSION_ACTIONS:
                self._fsm_bridge.emit_action_triggered(
                    action, args.get("duration_ms") or 2000, {}
                )
            else:
                self._fsm_bridge.emit_request(action, target_x, target_y)
        elif name == "send_system_toast":
            allowed, error = _is_tool_allowed(self._mcp_server, "send_system_toast")
            if not allowed:
                logger.warning("Blocked Ollama toast: %s", error)
                return
            title = args.get("title", "Daemon")
            message = args.get("message", "")
            self._fsm_bridge.emit_toast(title, message)

    def _force_quit_app(self) -> None:
        if self._force_quit:
            return
        self._force_quit = True
        logger.info("Initiating Ghost Mode shutdown sequence...")
        self._teardown_ollama_manager()
        self._action_layer.clear()
        self._events.publish(Event(
            type=EventType.PET_SHUTDOWN_STARTED,
            source="pet_window",
            data={}
        ))
        
        # Hide UI immediately
        self.hide()
        if hasattr(self, '_tray_icon') and self._tray_icon:
            self._tray_icon.hide()
            
        # Trigger summarization
        self._trigger_ghost_summarization(on_complete=self._finalize_quit)

    def _trigger_ghost_summarization(self, on_complete=None) -> None:
        self._summary_on_complete = on_complete
        
        # Failsafe timer (15 seconds)
        from PyQt6.QtCore import QTimer
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setSingleShot(True)
        if on_complete:
            self._shutdown_timer.timeout.connect(on_complete)
        self._shutdown_timer.start(15000)
        
        import time
        recent = self._history.get_recent(50)
        # Skip API call if session was too short to summarise
        if not recent or len(recent) < 10:
            logger.debug("Skipping summary: only %d history items", len(recent) if recent else 0)
            if on_complete:
                on_complete()
            return
        
        # History entries have user_input, daemon_response, action, timestamp keys
        lines = []
        for item in recent:
            ui = (item.get("user_input") or "").strip()
            dr = (item.get("daemon_response") or "").strip()
            if ui:
                lines.append(f"User: {ui[:1000]}")
            if dr:
                lines.append(f"Assistant: {dr[:1000]}")
        if not lines:
            logger.debug("Skipping summary: no meaningful history content")
            if on_complete:
                on_complete()
            return
        history_text = "\n".join(lines)
        prompt = f"Summarize this session strictly into a single observation about the user's habits:\n{history_text}"
        
        self._summary_worker = self._make_llm_worker(
            user_input="",
            prompt=prompt,
            is_autonomous=True,
            ephemeral=True,
        )
        self._summary_worker.response_ready.connect(self._on_summary_ready)
        if on_complete is not None and hasattr(self._summary_worker, "error_occurred"):
            # A failed summary must still finish quit now, not after the
            # 15s failsafe. _finalize_quit is double-call-guarded.
            self._summary_worker.error_occurred.connect(
                lambda *_a, cb=on_complete: cb())
        self._summary_worker.start()

    def _on_summary_ready(self, items: list[dict]) -> None:
        import time

        # Extract summary from structured response (dialogue), raw content key,
        # or fall back to the raw LLM response preserved on the worker
        summary = ""
        if items:
            if "content" in items[0]:
                summary = items[0]["content"]
            elif "dialogue" in items[0]:
                summary = items[0]["dialogue"]

        # If no usable structured content, check raw response on worker
        if not summary:
            worker = getattr(self, "_summary_worker", None)
            if worker and hasattr(worker, "_last_raw_response") and worker._last_raw_response:
                summary = worker._last_raw_response.strip()[:500]

        if summary:
            # Route through _add_diary_entry so the diary is marked dirty
            # for the coalescer flush (direct add was skipped on shutdown).
            if hasattr(self, '_diary_store'):
                self._add_diary_entry(summary)
            logger.info("Session summarized and saved.")
        else:
            logger.debug("Summary: no usable content from response")

        if hasattr(self, "_summary_on_complete") and self._summary_on_complete:
            if hasattr(self, '_shutdown_timer') and self._shutdown_timer.isActive():
                self._shutdown_timer.stop()
            self._summary_on_complete()

    def _finalize_quit(self) -> None:
        if getattr(self, "_quit_finalized", False):
            return
        self._quit_finalized = True
        # Stop any in-flight summary worker so it can't save after quit
        summary_worker = getattr(self, "_summary_worker", None)
        if summary_worker is not None and summary_worker.isRunning():
            summary_worker.abort()
            summary_worker.quit()
            summary_worker.wait(2000)
        # Clear the ghost-summary failsafe timer if still active
        timer = getattr(self, "_shutdown_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        if getattr(self, '_click_through', None) is not None:
            self._click_through.stop()
        self._mcp_server.stop()
        if self._mcp_server.isRunning():
            self._mcp_server.wait(3000)
        self._fsm_timer.stop()
        self._behavior_timer.stop()
        self._hyper_flash_timer.stop()
        self._typing_debounce_timer.stop()
        if hasattr(self, '_event_worker') and self._event_worker:
            self._event_worker.stop()
        # Stop background workers
        if hasattr(self, '_tts') and self._tts:
            self._tts.stop()
        if hasattr(self, '_apm_worker') and self._apm_worker:
            self._apm_worker.stop()
        if hasattr(self, '_typing_buffer') and self._typing_buffer:
            self._typing_buffer.stop()
        # Abort active opencode worker
        if getattr(self, '_opencode_worker', None) is not None:
            worker = self._opencode_worker
            worker.abort()
            worker.quit()
            if worker.isRunning():
                worker.wait(3000)
            self._opencode_worker = None
        # Abort refill workers
        if hasattr(self, '_refill_workers_lock'):
            with self._refill_workers_lock:
                for worker in self._refill_workers.values():
                    if hasattr(worker, 'abort'):
                        worker.abort()
                    if hasattr(worker, 'quit'):
                        worker.quit()
                    if worker.isRunning():
                        worker.wait(3000)
                self._refill_workers.clear()
        for worker in list(getattr(self, '_zombie_workers', set())):
            if worker.isRunning():
                worker.abort()
                worker.quit()
                worker.wait(3000)
        if hasattr(self, '_zombie_workers'):
            self._zombie_workers.clear()
        code_worker = getattr(self, '_code_analysis_worker', None)
        if code_worker is not None and code_worker.isRunning():
            code_worker.abort()
            code_worker.quit()
            code_worker.wait(3000)
        # Stop response manager
        if hasattr(self, '_response_manager') and self._response_manager:
            if hasattr(self._response_manager, 'stop'):
                self._response_manager.stop()
        # Flush LAST: summary, opencode, refill, zombie, and code-analysis
        # workers above are aborted and waited (MCP server is stopped and
        # waited), so they cannot mutate memory/history/diary after the
        # flush. Event/TTS/APM/typing-buffer workers and the response
        # manager are stop()-only here — signalled, not joined — so the
        # flush remains last with daemon.py's exit save as backstop.
        if hasattr(self, '_write_coalescer') and self._write_coalescer:
            self._write_coalescer.stop()
            self._write_coalescer.flush()
        try:
            self._close_opencode_session()
        except Exception as e:
            logger.warning("Opencode session close failed (ignored): %s", e)
        # Quit the application
        from PyQt6.QtWidgets import QApplication
        QApplication.quit()

    def _on_focus_out(self) -> None:
        import time
        now = time.monotonic()
        if now - getattr(self, '_last_focus_out_time', 0.0) < 0.05:
            return
        self._last_focus_out_time = now
        self._input_field.hide()

    def _compute_input_field_x(self) -> int:
        from src.constants import PET_WIDTH, INPUT_WIDTH
        sr = self._local_screen_rect()
        raw_x = int(self._pet_x) + PET_WIDTH // 2 - INPUT_WIDTH // 2
        return max(sr.left(), min(raw_x, sr.left() + sr.width() - INPUT_WIDTH))

    def _on_coding_scan(self, event) -> None:
        if not self._mode_manager.is_coding_mode():
            return
        if getattr(self, "_autonomous_query_pending", False):
            return
        from src.pet_fsm import PetState
        if self._fsm.current_state in (PetState.THINKING, PetState.AUTONOMOUS_THINKING):
            return
        screen_text = event.data.get("screen_text", "")
        if not screen_text or len(screen_text.strip()) < 20:
            return
        apm = event.data.get("apm", 0)
        ide_slug = getattr(self, "_current_ide_slug", "")
        from src.constants import CODE_ANALYSIS_SCHEMA
        prompt = self._context_manager.build_code_analysis_prompt(
            screen_text=screen_text, ide_slug=ide_slug,
            apm=apm, chattiness=self._chattiness,
        )
        worker = self._make_llm_worker(
            prompt=prompt, session_id=None,
            schema=CODE_ANALYSIS_SCHEMA, is_autonomous=True, ephemeral=True,
        )
        worker.response_ready.connect(self._on_code_analysis_result)
        worker.error.connect(self._on_code_analysis_error)
        self._code_analysis_worker = worker
        self._autonomous_query_pending = True
        worker.start()

    def _on_code_analysis_error(self, error: str) -> None:
        logger.warning("Code analysis failed: %s", error)
        self._autonomous_query_pending = False
        self._code_analysis_worker = None

    def _on_code_analysis_result(self, items: list) -> None:
        self._autonomous_query_pending = False
        self._code_analysis_worker = None
        for item in items:
            issues = item.get("code_issues", [])
            if issues:
                self._code_issues_buffer.extend(issues)
                if len(self._code_issues_buffer) > 50:
                    self._code_issues_buffer = self._code_issues_buffer[-50:]
            if item.get("dialogue"):
                self._dispatch_structured(item)

    def _on_mode_changed(self, old_mode, new_mode) -> None:
        from src.ui.mode_manager import PetMode
        if hasattr(self, "_behavior"):
            self._behavior.set_coding_mode(new_mode == PetMode.CODING_ASSISTANT)
        self._render_coding_mode = (new_mode == PetMode.CODING_ASSISTANT)
        self._mode_manager.save()
        if hasattr(self, "_greeting_timer"):
            self._greeting_timer.stop()
        if hasattr(self, "_boot_timer"):
            self._boot_timer.stop()
        self._log_data_state("Shutdown")
        self._response_manager.stop()
        try:
            self._write_coalescer.stop()
            self._write_coalescer.flush()
        except Exception as e:
            logger.warning("WriteCoalescer flush failed: %s", e)
        for worker in list(self._refill_workers.values()):
            if worker.isRunning():
                worker.abort()
                worker.quit()
                worker.wait(5000)
        with self._refill_workers_lock:
            self._refill_workers.clear()
        if self._opencode_worker and self._opencode_worker.isRunning():
            self._opencode_worker.abort()
            self._opencode_worker.quit()
            self._opencode_worker.wait(5000)
        self._deferred_trigger_params = None
        try:
            self._close_opencode_session()
        except Exception as e:
            logger.warning("Opencode session close failed (ignored): %s", e)
        self._typing_buffer.stop()
        self._tts.stop()
        self._apm_worker.stop()
        if hasattr(self, "_thought_log_dialog") and self._thought_log_dialog is not None:
            try:
                self._thought_log_dialog.close()
            except Exception:
                pass
        # Cleanup UIA COM
        try:
            from src.system.screen_reader import _cleanup_uia
            _cleanup_uia()
        except Exception:
            pass
        # Persist LLM session state for next boot - REMOVED as part of stateless migration
        try:
            if hasattr(self, '_llm_session_state') and self._llm_session_state is not None:
                save_session(self._llm_session_state, generate_summary=True)
        except Exception as e:
            logger.warning("Failed to persist LLM session on shutdown: %s", e)

    def _on_lsp_error_detected(self, payload: dict):
        if not self._lsp_debounce_timer.isActive():
            self._lsp_debounce_timer.start()

    def _on_lsp_error_cleared(self):
        self._lsp_debounce_timer.stop()

    def _on_lsp_timeout(self):
        # Bypass boredom timer
        self._idle_seconds = 600  # Force idle condition
        self._action_layer.trigger("shake")
        # Wait for the master tick to pick it up or push direct dispatch here

    def _on_command_completed(self, cmd: str, exit_code: int):
        from src.pet_fsm import PetState
        if exit_code == 0:
            self._fsm.transition_to(PetState.CELEBRATE)
        else:
            self._fsm.transition_to(PetState.DEVASTATED)

    def _on_file_edited(self, filepath: str):
        # Optional context storing for the context manager
        if hasattr(self._behavior, "handle_file_edited"):
            self._behavior.handle_file_edited(filepath)

    def closeEvent(self, event) -> None:
        if self._force_quit:
            event.accept()
            return
        event.ignore()
        self.hide()

    def _build_tray(self) -> QSystemTrayIcon:
        icon = _app_icon()
        if icon.isNull():
            pixmap = QPixmap(16, 16)
            pixmap.fill(QColor(0, 0, 0, 0))
            p = QPainter(pixmap)
            p.setBrush(QColor("#5B8DEF"))
            p.setPen(QColor("#2C3E6B"))
            p.drawRoundedRect(2, 2, 12, 12, 3, 3)
            p.setBrush(QColor("#FFFFFF"))
            p.setPen(QColor(0, 0, 0, 0))
            p.drawEllipse(4, 5, 3, 3)
            p.drawEllipse(9, 5, 3, 3)
            p.end()
            icon = QIcon(pixmap)
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("Daemon")

        # One menu for pet + tray (was a stripped duplicate). "Show Pet" is
        # only meaningful from the tray, so insert it here at build time.
        if not any(a.text() == "Show Pet" for a in self._context_menu.actions()):
            show_action = self._context_menu.addAction("Show Pet", self.show)
            self._context_menu.removeAction(show_action)
            self._context_menu.insertAction(self._context_menu.actions()[0], show_action)
        tray.setContextMenu(self._context_menu)
        tray.activated.connect(self._on_tray_activated)
        return tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show()
            self.raise_()

    def _activity_snapshot(self) -> dict:
        """Live pet/user activity for the get_activity_metrics MCP tool."""
        apm_worker = getattr(self, "_apm_worker", None)
        typing_buffer = getattr(self, "_typing_buffer", None)
        fsm = getattr(self, "_fsm", None)
        mode_manager = getattr(self, "_mode_manager", None)
        response_manager = getattr(self, "_response_manager", None)
        return {
            "apm": int(getattr(self, "_current_apm", 0) or 0),
            "keystrokes_per_minute": int(getattr(apm_worker, "keystrokes_per_minute", 0) or 0),
            "clicks_per_minute": int(getattr(apm_worker, "clicks_per_minute", 0) or 0),
            "idle_seconds": round(float(getattr(self, "_idle_seconds", 0.0) or 0.0), 1),
            "typing_buffer_chars": int(typing_buffer.char_count()) if typing_buffer is not None else 0,
            "active_window_app": normalize_window_title(get_active_window_title() or ""),
            "fsm_state": fsm.current_state.name if fsm is not None else "",
            "mood_score": getattr(self, "mood_score", 0),
            "interactions": getattr(self, "interaction_count", 0),
            "pet_mode": mode_manager.current_mode.value if mode_manager is not None else "",
            "llm_provider": getattr(self, "_llm_provider", ""),
            "thought_pool_remaining": int(response_manager.remaining()) if response_manager is not None else 0,
        }

    def _start_event_worker(self) -> None:
        try:
            if self._event_worker is not None and self._event_worker.isRunning():
                return
        except RuntimeError:
            pass  # previous C++ object deleted; recreate below
        server_url = self._config.get("llm", {}).get("server_url") or DEFAULT_SERVER_URL
        self._event_worker = EventStreamWorker(server_url=server_url.rstrip("/"))
        self._event_worker.lsp_error_detected.connect(self._on_lsp_error_detected)
        self._event_worker.lsp_error_cleared.connect(self._on_lsp_error_cleared)
        self._event_worker.command_completed.connect(self._on_command_completed)
        self._event_worker.file_edited.connect(self._on_file_edited)
        self._event_worker.start()

    def _stop_event_worker(self) -> None:
        # Signal-only stop: this runs on the UI thread during Settings save,
        # and worker.stop() waits unboundedly for the thread (backoff sleeps
        # up to 15s). Flag + close the response; the thread exits on its own.
        worker = getattr(self, "_event_worker", None)
        if worker is None:
            return
        try:
            worker._running = False
            response = getattr(worker, "_response", None)
            if response is not None:
                response.close()
        except RuntimeError:
            pass

    def _open_onboarding(self) -> None:
        from .onboarding_wizard import OnboardingWizard, mark_onboarding_done

        wizard = OnboardingWizard(parent=self)
        if wizard.exec() == QDialog.DialogCode.Accepted:
            self._save_settings(wizard.get_values())
        mark_onboarding_done()

    def _on_check_updates(self) -> None:
        from src.system.auto_updater import check_for_update

        self._show_bubble("Checking for updates...")

        def _work() -> None:
            from PyQt6.QtCore import QMetaObject, Qt, Q_ARG

            upd = check_for_update()
            self._pending_update_digest = upd.get("digest") if upd else None
            if upd:
                QMetaObject.invokeMethod(
                    self, "_show_update_found", Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, upd["version"]), Q_ARG(str, upd["url"]),
                )
            else:
                QMetaObject.invokeMethod(
                    self, "_show_no_update", Qt.ConnectionType.QueuedConnection
                )

        threading.Thread(target=_work, daemon=True).start()

    @pyqtSlot()
    def _show_no_update(self) -> None:
        self._show_bubble("You're up to date!")

    @pyqtSlot(str, str)
    def _show_update_found(self, version: str, url: str) -> None:
        from PyQt6.QtWidgets import QMessageBox

        resp = QMessageBox.question(
            self, "Update available",
            f"Daemon v{version} is available. Download and install now?\n(Daemon will restart for installers)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if resp != QMessageBox.StandardButton.Yes:
            return
        self._show_bubble("Downloading update...")
        threading.Thread(target=self._download_and_apply_update, args=(version, url), daemon=True).start()

    def _download_and_apply_update(self, version: str, url: str) -> None:
        from PyQt6.QtCore import QMetaObject, Qt, Q_ARG

        from src.system.auto_updater import download_update

        dest = Path(tempfile.gettempdir()) / "Daemon-update" / Path(url.split("?")[0]).name
        try:
            download_update(url, dest, digest=getattr(self, "_pending_update_digest", None))
        except Exception as exc:
            logger.warning("Update download failed: %s", type(exc).__name__)
            QMetaObject.invokeMethod(
                self, "_show_update_failed", Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, "Download failed. Check your connection and try again."),
            )
            return
        QMetaObject.invokeMethod(
            self, "_apply_downloaded_update", Qt.ConnectionType.QueuedConnection,
            Q_ARG(str, str(dest)),
        )

    @pyqtSlot(str)
    def _show_update_failed(self, message: str) -> None:
        self._show_bubble(message)

    @pyqtSlot(str)
    def _apply_downloaded_update(self, downloaded: str) -> None:
        import os

        path = Path(downloaded)
        if path.suffix.lower() == ".exe":
            os.startfile(path)  # installer (Inno Setup closes the running app)
            self._force_quit_app()
        elif path.suffix.lower() == ".zip":
            import zipfile

            target = path.parent / "extracted"
            with zipfile.ZipFile(path) as zf:
                zf.extractall(target)
            self._show_bubble("Update extracted — close Daemon and run the new Daemon.exe there.")
            logger.info("Update zip extracted to %s", target)
        else:
            self._show_bubble(f"Downloaded update to {path}")

    def _open_settings(self) -> None:
        from .settings_dialog import SettingsDialog
        self._saved_scale = self._pet_scale
        self._saved_opacity = self._pet_opacity
        self._saved_speed = self._pet_speed_multiplier
        self._saved_tts = self._tts._enabled.is_set() if self._tts else True
        self._saved_tts_rate = self._tts.rate if self._tts else 220
        self._saved_tts_volume = self._tts.volume if self._tts else 1.0
        self._saved_tts_voice_id = self._tts.voice_id if self._tts else None
        self._saved_chattiness = self._chattiness
        self._saved_consent = {
            k: self._config.get("consent", {}).get(k, v) for k, v in {
                "allow_intrusive_animations": True,
                "allow_audio_disruptions": False,
                "allow_browser_redirection": False,
                "allow_clipboard_hijacking": False,
                "allow_mouse_interference": False,
                "allow_window_management": False,
                "allow_keyboard_injection": False,
                "allow_log_level_change": False,
            }.items()
        }
        self._saved_features = {
            f"feature_{key}": self._config.get("features", {}).get(key, True)
            for key in (
                "pet_interaction", "memory_sync", "code_intelligence", "desktop_interaction",
            )
        }

        dialog = SettingsDialog(
            current_mode=self._mode_manager.current_mode.value,
            pet_scale=self._pet_scale,
            pet_opacity=self._pet_opacity,
            pet_speed=self._pet_speed_multiplier,
            tts_enabled=self._saved_tts,
            tts_rate=self._saved_tts_rate,
            tts_volume=self._saved_tts_volume,
            tts_voice_id=self._saved_tts_voice_id,
            chattiness=self._chattiness,
            llm_provider=self._llm_provider,
            ollama_url=self._config.get("llm", {}).get("ollama_url", "http://127.0.0.1:11434"),
            ollama_model=self._config.get("llm", {}).get("ollama_model", "llama3.2-1b-q8:latest"),
            ollama_status="ready" if (self._ollama_manager and self._ollama_manager._process is not None) else "",
            llm_model_id=self._config.get("llm", {}).get("model_id") or "",
            llm_api_key=self._config.get("llm", {}).get("api_key", ""),
            llm_server_url=self._config.get("llm", {}).get("server_url") or "http://127.0.0.1:4096",
            **self._saved_consent,
            **self._saved_features,
            parent=self,
        )
        dialog.value_changed.connect(lambda: self._apply_settings(dialog.get_values()))
        dialog.accepted.connect(lambda: self._save_settings(dialog.get_values()))
        dialog.rejected.connect(self._restore_settings)
        dialog.show()

    def _apply_settings(self, values: dict) -> None:
        self._pet_scale = values.get("pet_scale", self._pet_scale)
        self._ground_y = self._compute_ground_y()
        self._pet_opacity = values.get("pet_opacity", self._pet_opacity)
        self._pet_speed_multiplier = values.get("pet_speed_multiplier", self._pet_speed_multiplier)
        self.setWindowOpacity(self._pet_opacity)
        if self._tts:
            self._tts.set_enabled(values.get("tts_enabled", True))
            if "tts_rate" in values:
                self._tts.rate = values["tts_rate"]
            if "tts_volume" in values:
                self._tts.volume = values["tts_volume"]
            if "tts_voice_id" in values:
                self._tts.voice_id = values.get("tts_voice_id")
        if "chattiness" in values:
            self._chattiness = values["chattiness"]
            behavior = getattr(self, "_behavior", None)
            if behavior is not None and hasattr(behavior, "set_chattiness"):
                behavior.set_chattiness(values["chattiness"])

    def _save_settings(self, values: dict) -> None:
        from src.config import MissingConfigurationError, save_config, unflatten_config
        logger.info("Capability settings updated by user")
        old_ollama_url = self._config.get("llm", {}).get("ollama_url", "")
        old_ollama_model = self._config.get("llm", {}).get("ollama_model", "")
        old_server_url = self._config.get("llm", {}).get("server_url", "")

        # Convert the flat UI dictionary back into the nested config structure
        nested_cfg = copy.deepcopy(self._config)
        for section, section_values in unflatten_config(values).items():
            nested_cfg.setdefault(section, {}).update(section_values)
        try:
            save_config(nested_cfg)
        except (MissingConfigurationError, OSError) as exc:
            from PyQt6.QtWidgets import QMessageBox

            logger.error("Settings could not be persisted: %s", type(exc).__name__)
            QMessageBox.warning(
                self,
                "Settings not saved",
                f"Credentials could not be stored securely. {exc}",
            )
            return
        self._config = nested_cfg
        if self._mcp_server:
            self._mcp_server._config = self._config.get("consent", {})
            self._mcp_server._features = self._config.get("features", {})

        # Mode tab: pet_mode lives in ModeManager (pet_mode.json), not daemon_config.
        # Apply silently: the registered on_mode_changed callback performs a
        # shutdown sequence, so Settings must not go through set_mode.
        new_mode = values.get("pet_mode")
        if new_mode and self._mode_manager.current_mode.value != new_mode:
            from src.ui.mode_manager import PetMode
            mode = PetMode(new_mode)
            self._mode_manager.set_mode_silent(mode)
            self._mode_manager.save()
            if hasattr(self, "_behavior"):
                self._behavior.set_coding_mode(mode == PetMode.CODING_ASSISTANT)
            self._render_coding_mode = (mode == PetMode.CODING_ASSISTANT)

        # Orchestrate provider lifecycle when the active brain changes.
        new_provider = values.get("LLM_PROVIDER", "opencode")
        old_provider = self._llm_provider
        provider_changed = new_provider != old_provider
        url_changed = values.get("OPENCODE_SERVER_URL") != old_server_url
        if provider_changed:
            if new_provider == "ollama":
                self._ensure_ollama_manager()
                self._stop_event_worker()
            else:
                self._teardown_ollama_manager()
                self._start_event_worker()
        elif new_provider == "ollama" and (
            values.get("OLLAMA_URL") != old_ollama_url
            or values.get("OLLAMA_MODEL") != old_ollama_model
        ):
            # URL/model edited while Ollama stays active: recreate its manager.
            self._teardown_ollama_manager()
            self._ensure_ollama_manager()
        if (provider_changed or url_changed) and (
            old_provider == "opencode" or new_provider == "opencode"
        ):
            # Interactive session manager holds the old provider/URL. On a
            # URL-only change the event worker must restart too; on a provider
            # switch it was already started/stopped above.
            if url_changed and not provider_changed:
                self._stop_event_worker()
                self._start_event_worker()
            old_manager = getattr(self, "_interactive_session_manager", None)
            if old_manager is not None:
                old_manager.close()
            if new_provider == "opencode":
                self._interactive_session_manager = OpenCodeSessionManager(
                    values.get("OPENCODE_SERVER_URL") or DEFAULT_SERVER_URL
                )
            else:
                self._interactive_session_manager = None
        self._llm_provider = new_provider
        if hasattr(self, "_provider_gateway"):
            self._provider_gateway.preferred = new_provider

    def _restore_settings(self) -> None:
        self._apply_settings({
            "pet_scale": self._saved_scale,
            "pet_opacity": self._saved_opacity,
            "pet_speed_multiplier": self._saved_speed,
            "tts_enabled": self._saved_tts,
            "tts_rate": self._saved_tts_rate,
            "tts_volume": self._saved_tts_volume,
            "tts_voice_id": self._saved_tts_voice_id,
            "chattiness": self._saved_chattiness,
        })

    def _tick(self) -> None:
        if self.__dict__.get('_force_quit', False):
            return
        try:
            prev_rect = self._pet_rect()
            prev_bubble_rect = QRect(getattr(self, "_bubble_rect", QRect()))
            prev_state = self._fsm.current_state
            self._window_rect_cache_tick += 1
            if self._window_rect_cache_tick >= self._WINDOW_RECT_CACHE_TICKS:
                self._window_rect_cache_tick = 0
                self._cached_window_rect = self._get_logical_window_rect()
            current_rect = self._cached_window_rect
            self._update_ground_y(current_rect)
            self._anim_tick += 1
            if not self._typewriter_active and self._bubble_timer_ms > 0:
                self._bubble_timer_ms -= FSM_TICK_MS
                if self._bubble_timer_ms <= 0:
                    self._show_next_bubble()

            if not self._autonomous_query_pending:
                # Don't decrement boredom timer during active thinking states
                if self._fsm.current_state not in (PetState.THINKING, PetState.AUTONOMOUS_THINKING):
                    self._boredom_timer_ms -= FSM_TICK_MS
                    if self._boredom_timer_ms <= 0:
                        self._trigger_boredom_query()

            # Perched Check
            is_perched = False
            if current_rect:
                if self._pet_y == self._ground_y and self._ground_y == current_rect[1] - self._pet_rect_dy - self._pet_height:
                    is_perched = True

            # Wandering Constraints
            if is_perched and current_rect and self._fsm.current_state in (PetState.IDLE, PetState.PERIMETER):
                w_left, _, w_right, _ = current_rect
                dx = self._pet_rect_dx
                if self._pet_x < w_left - dx:
                    self._pet_x = w_left - dx
                elif self._pet_x > w_right - dx - self._pet_width:
                    self._pet_x = w_right - dx - self._pet_width
            
            # Seeking & The Super Jump
            if current_rect and self._fsm.current_state not in (PetState.DRAGGED, PetState.FALLING):
                w_left, w_top, w_right, w_bottom = current_rect
                pet_center_x = self._pet_x + PET_WIDTH // 2
                
                if pet_center_x < w_left or pet_center_x > w_right:
                    if self._fsm.current_state == PetState.IDLE:
                        self._fsm.transition_to(PetState.PERIMETER)
                        self._perimeter_edge = "bottom"
                        self._perimeter_facing = "right" if pet_center_x < w_left else "left"
                else:
                    if self._pet_y > self._ground_y and not is_perched:
                        d = self._pet_y - self._ground_y
                        if d > 0:
                            if not hasattr(self, "_prepare_jump_time") or self._prepare_jump_time == 0.0:
                                self._prepare_jump_time = time.time()
                            elif time.time() - self._prepare_jump_time > 0.15:
                                import math
                                self._fall_velocity = -math.sqrt(2 * GRAVITY_ACCELERATION * d)
                                self._fsm.transition_to(PetState.FALLING)
                                self._prepare_jump_time = 0.0
                    else:
                        self._prepare_jump_time = 0.0
            else:
                self._prepare_jump_time = 0.0

            self._last_window_rect = current_rect

            old_state = self._fsm.current_state
            ctx = self._build_fsm_context()
            new_state = self._fsm.update(FSM_TICK_MS, ctx)
            if new_state != old_state:
                logger.debug("FSM state transition: %s -> %s", old_state.name, new_state.name)
                try:
                    from src.observability import record_fsm_transition
                    record_fsm_transition(old_state.name, new_state.name)
                except Exception:
                    pass
                self._events.emit_fsm_state_changed(old_state.name, new_state.name)
                self._state_elapsed_ms = 0
                # Handle SLEEP state entry
                if new_state == PetState.SLEEP and old_state != PetState.SLEEP:
                    self._clear_bubble_queue()
                    self._boredom_timer_ms = BOREDOM_TIMEOUT_SEC * 1000
                    self._action_layer.clear()
                    self._events.publish(Event(
                        type=EventType.PET_SLEEP_STARTED,
                        source="pet_window",
                        data={}
                    ))
                    self._autonomous_query_pending = False
                    self._deferred_trigger_params = None
                    self._last_boredom_fsm_time = time.time()
                    # Gracefully disconnect refill workers (NO wait())
                    with self._refill_workers_lock:
                        for worker in self._refill_workers.values():
                            if worker.isRunning():
                                try:
                                    worker.response_ready.disconnect()
                                except TypeError:
                                    pass
                                worker.quit()
                                if not hasattr(self, '_zombie_workers'):
                                    self._zombie_workers = set()
                                self._zombie_workers.add(worker)
                                
                                def _cleanup_refill_zombie(w=worker):
                                    if hasattr(self, '_zombie_workers'):
                                        self._zombie_workers.discard(w)
                                        
                                worker.finished.connect(_cleanup_refill_zombie)
                                worker.finished.connect(worker.deleteLater)
                        self._refill_workers.clear()
                # Handle SLEEP state exit
                if old_state == PetState.SLEEP and new_state != PetState.SLEEP:
                    self._events.publish(Event(
                        type=EventType.PET_SLEEP_ENDED,
                        source="pet_window",
                        data={}
                    ))
                    self._idle_backoff_seconds = 0.0
                    self._last_context_snapshot = None
                    self._last_boredom_fsm_time = time.time()
                    self._boredom_timer_ms = BOREDOM_TIMEOUT_SEC * 1000

            self._action_layer.tick(FSM_TICK_MS)
            self._apply_action_positions()
            self._apply_physics(new_state, FSM_TICK_MS, current_rect)
            self._animator.update(FSM_TICK_MS, self._pet_x, self._pet_y)
            self._schedule_tick_repaint(prev_rect, prev_bubble_rect, prev_state)
        except Exception as e:
            self._log_tick_exception("CRASH in _tick", e)

    def _build_fsm_context(self) -> FSMContext:
        cursor = self._scaled_cursor_pos()

        wander_due = False
        if self._fsm.current_state == PetState.IDLE:
            self._wander_timer_remaining -= FSM_TICK_MS
            if self._wander_timer_remaining <= 0:
                wander_due = True
                self._wander_timer_remaining = random.randint(15000, 45000)
                _sr = self._local_screen_rect()
                _dx = self._pet_rect_dx
                self._wander_target_x = random.randint(
                    _sr.left() - _dx,
                    max(_sr.left() - _dx, _sr.right() - _dx - self._pet_width + 1)
                )
                self._wander_direction = 1 if self._wander_target_x > self._pet_x else -1

        if self._pinned:
            wander_due = False

        if self._current_apm > APM_HYPER_THRESHOLD:
            self._hyper_sustained += FSM_TICK_MS / 1000.0
            self._hyper_cooldown = 0.0
        else:
            self._hyper_cooldown += FSM_TICK_MS / 1000.0
            self._hyper_sustained = 0.0

        self._idle_seconds += FSM_TICK_MS / 1000.0
        self._state_elapsed_ms += FSM_TICK_MS

        build_event = self._build_event
        self._build_event = None

        triggered_action = self._triggered_action
        self._triggered_action = None
        if triggered_action == "hyper":
            self._hyper_cooldown = 0.0  # reset so HYPER doesn't exit immediately

        pet_rect = self._pet_rect()
        return FSMContext(
            cursor_pos=cursor,
            pet_rect=(pet_rect.x(), pet_rect.y(), pet_rect.width(), pet_rect.height()),
            apm=self._current_apm,
            is_dragged=self._fsm.current_state == PetState.DRAGGED,
            is_falling=self._fsm.current_state == PetState.FALLING and (self._pet_y < self._ground_y or getattr(self, '_fall_velocity', 0.0) != 0.0),
            query_pending=self._fsm.current_state == PetState.THINKING,
            autonomous_query_pending=self._autonomous_query_pending,
            build_event=build_event,
            idle_seconds=self._idle_seconds,
            wander_due=wander_due,
            hyper_sustained_seconds=self._hyper_sustained,
            hyper_cooldown_seconds=self._hyper_cooldown,
            state_elapsed_ms=self._state_elapsed_ms,
            forced_sleep=self._forced_sleep,
        )

    @property
    def _pet_width(self) -> int:
        return int(PET_WIDTH * getattr(self, '_pet_scale', 1.0))

    @property
    def _pet_height(self) -> int:
        return int(PET_HEIGHT * getattr(self, '_pet_scale', 1.0))

    @property
    def _pet_rect_dx(self) -> int:
        # Scaled rect's left offset from _pet_x (painter scales about center).
        return int((PET_WIDTH - self._pet_width) / 2)

    @property
    def _pet_rect_dy(self) -> int:
        return int((PET_HEIGHT - self._pet_height) / 2)

    def _pet_rect(self) -> QRect:
        # Painter scales about the pet center, so the hit rect must too.
        return QRect(
            int(self._pet_x + (PET_WIDTH - self._pet_width) / 2),
            int(self._pet_y + (PET_HEIGHT - self._pet_height) / 2),
            self._pet_width, self._pet_height,
        )

    def _scaled_cursor_pos(self) -> tuple[int, int]:
        pos = self.mapFromGlobal(self.cursor().pos())
        return (int(pos.x()), int(pos.y()))

    def _apply_physics(self, state: PetState, dt: int, w_rect=None) -> None:
        if self._pinned and state not in (PetState.DRAGGED, PetState.FALLING):
            return

        if state == PetState.FALLING:
            if getattr(self, '_bounce_delay_ms', 0) > 0:
                self._bounce_delay_ms -= dt
                if self._bounce_delay_ms <= 0:
                    self._fall_velocity = getattr(self, '_pending_bounce_velocity', 0.0)
                    self._pet_y -= 1
                return

            self._fall_velocity += GRAVITY_ACCELERATION
            self._pet_y += int(self._fall_velocity)
            
            landed = False
            if w_rect is None:
                w_rect = self._get_logical_window_rect()
            if w_rect and self._fall_velocity >= 0:
                w_left, w_top, w_right, w_bottom = w_rect
                pet_center_x = self._pet_x + PET_WIDTH // 2
                dy = self._pet_rect_dy
                if w_left <= pet_center_x <= w_right and -5.0 <= (self._pet_y + dy + self._pet_height) - w_top <= max(5.0, self._fall_velocity + 5.0):
                    if self._fall_velocity > 10.0:
                        self._pet_y = w_top - dy - self._pet_height
                        self._pending_bounce_velocity = -self._fall_velocity * 0.3
                        self._bounce_delay_ms = 120
                        self._fall_velocity = 0.0
                    else:
                        self._pet_y = w_top - dy - self._pet_height
                        self._fall_velocity = 0.0
                        self._ground_y = w_top - dy - self._pet_height
                        landed = True

            if not landed and self._pet_y >= self._ground_y and self._fall_velocity >= 0:
                if self._fall_velocity > 10.0:
                    self._pet_y = self._ground_y
                    self._pending_bounce_velocity = -self._fall_velocity * 0.3
                    self._bounce_delay_ms = 120
                    self._fall_velocity = 0.0
                else:
                    self._pet_y = self._ground_y
                    self._fall_velocity = 0.0
                    landed = True
                
            if landed:
                self._fsm.current_state = PetState.IDLE
                self._last_land_time = time.time()

        elif state == PetState.PERIMETER:
            self._tick_perimeter()

        elif state == PetState.DRAGGED:
            self._fall_velocity = 0.0

    def _tick_perimeter(self, speed_multiplier: float = 1.0) -> None:
        scr = self._local_screen_rect()
        edge = self._perimeter_edge
        facing = self._perimeter_facing
        speed = int(WANDER_SPEED_PX * self._pet_speed_multiplier * speed_multiplier)
        # Clamp the scaled rect to the screen edges, not the unscaled anchor box.
        ox, oy = self._pet_rect_dx, self._pet_rect_dy
        min_x, max_x = scr.left() - ox, scr.right() - ox - self._pet_width + 1
        min_y, max_y = scr.top() - oy, scr.bottom() - oy - self._pet_height + 1

        if edge == "bottom":
            dx = speed if facing == "right" else -speed
            self._pet_x += dx
            if self._pet_x >= max_x:
                self._pet_x = max_x
                self._perimeter_edge = "right"
                self._perimeter_facing = "up"
                self._maybe_fall_off_edge(scr)
            elif self._pet_x <= min_x:
                self._pet_x = min_x
                self._perimeter_edge = "left"
                self._perimeter_facing = "up"
                self._maybe_fall_off_edge(scr)

        elif edge == "right":
            dy = -speed if facing == "up" else speed
            self._pet_y += dy
            if self._pet_y <= min_y:
                self._pet_y = min_y
                self._perimeter_edge = "top"
                self._perimeter_facing = "left"
                self._maybe_fall_off_edge(scr)
            elif self._pet_y >= max_y:
                self._pet_y = max_y
                self._perimeter_edge = "bottom"
                self._perimeter_facing = "left"
                self._maybe_fall_off_edge(scr)

        elif edge == "top":
            dx = speed if facing == "right" else -speed
            self._pet_x += dx
            if self._pet_x >= max_x:
                self._pet_x = max_x
                self._perimeter_edge = "right"
                self._perimeter_facing = "down"
                self._maybe_fall_off_edge(scr)
            elif self._pet_x <= min_x:
                self._pet_x = min_x
                self._perimeter_edge = "left"
                self._perimeter_facing = "down"
                self._maybe_fall_off_edge(scr)

        elif edge == "left":
            dy = -speed if facing == "up" else speed
            self._pet_y += dy
            if self._pet_y <= min_y:
                self._pet_y = min_y
                self._perimeter_edge = "top"
                self._perimeter_facing = "right"
                self._maybe_fall_off_edge(scr)
            elif self._pet_y >= max_y:
                self._pet_y = max_y
                self._perimeter_edge = "bottom"
                self._perimeter_facing = "right"
                self._maybe_fall_off_edge(scr)

    def _maybe_fall_off_edge(self, scr) -> None:
        if random.random() < PERIMETER_FALL_CHANCE:
            self._fall_velocity = 0.0
            self._perimeter_edge = "bottom"
            self._perimeter_facing = "right"
            self._fsm.current_state = PetState.FALLING

    def mousePressEvent(self, event) -> None:
        local = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton:
            pet_rect = self._pet_rect()
            if pet_rect.contains(local):
                self._clear_bubble_queue()
                self._fsm.current_state = PetState.DRAGGED
                self._drag_offset = local - QPoint(int(self._pet_x), int(self._pet_y))
                self._last_drag_pos = local
                self._drag_velocity_x = 0.0
                self._drag_velocity_y = 0.0
                self._drag_start_time = time.time()
                self._idle_backoff_seconds = 0.0
                self._last_context_snapshot = None

    def mouseMoveEvent(self, event) -> None:
        self._idle_seconds = 0.0
        self._boredom_timer_ms = BOREDOM_TIMEOUT_SEC * 1000
        self._idle_backoff_seconds = 0.0
        self._last_context_snapshot = None
        if self._fsm.current_state == PetState.DRAGGED:
            local = event.position().toPoint()
            now = time.time()
            dt = max(0.001, now - self._drag_start_time)
            dx = local.x() - self._last_drag_pos.x()
            dy = local.y() - self._last_drag_pos.y()
            self._drag_velocity_x = dx / dt
            self._drag_velocity_y = dy / dt
            self._last_drag_pos = local
            self._drag_start_time = now
            new_pos = local - self._drag_offset
            self._pet_x = new_pos.x()
            self._pet_y = new_pos.y()
            screen_geom = self._local_screen_rect()
            # Clamp the scaled (painted) rect on-screen, not just _pet_x/_pet_y.
            rect = self._pet_rect()
            if rect.left() < screen_geom.left():
                self._pet_x += screen_geom.left() - rect.left()
            elif rect.right() > screen_geom.right():
                self._pet_x -= rect.right() - screen_geom.right()
            rect = self._pet_rect()
            if rect.top() < screen_geom.top():
                self._pet_y += screen_geom.top() - rect.top()
            elif rect.bottom() > screen_geom.bottom():
                self._pet_y -= rect.bottom() - screen_geom.bottom()
            _dx, _dy = self._pet_rect_dx, self._pet_rect_dy
            self._pet_x = max(screen_geom.left() - _dx, min(self._pet_x, screen_geom.right() - _dx - self._pet_width + 1))
            self._pet_y = max(screen_geom.top() - _dy, min(self._pet_y, screen_geom.bottom() - _dy - self._pet_height + 1))
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._fsm.current_state == PetState.DRAGGED:
                if self._pet_y < self._ground_y:
                    self._fsm.current_state = PetState.FALLING
                else:
                    self._fsm.current_state = PetState.IDLE

    def contextMenuEvent(self, event) -> None:
        local = event.pos()
        pet_rect = self._pet_rect()
        if pet_rect.contains(local):
            self._context_menu.exec(event.globalPos())

    def paintEvent(self, event) -> None:
        try:
            painter = QPainter(self)
            cursor = self._scaled_cursor_pos()

            ctx = RenderContext(
                state=self._fsm.current_state,
                pet_x=self._pet_x,
                pet_y=self._pet_y,
                anim_tick=self._anim_tick,
                hyper_color_index=self._hyper_color_index,
                fall_velocity=self._fall_velocity,
                wander_direction=self._wander_direction,
                bubble_text=self._bubble_text,
                drag_velocity_x=self._drag_velocity_x,
                scale=getattr(self, '_pet_scale', 1.0),
                cursor_x=cursor[0],
                cursor_y=cursor[1],
                state_elapsed_ms=self._state_elapsed_ms,
                edge=self._perimeter_edge,
                facing=self._perimeter_facing,
                screen_rect=self._screen_rect,
                emotion=self._animator.current_emotion,
                animator=self._animator,
                action_stack=self._action_layer.get_active(),
                ide_mode=self._ide_mode,
                render_coding_mode=getattr(self, "_render_coding_mode", False),
            )
            self._renderer.render(painter, ctx)
            self._bubble_rect = ctx.bubble_rect
            painter.end()
        except Exception as e:
            logger.critical("CRASH in paintEvent: %s", e, exc_info=True)

    def mouseDoubleClickEvent(self, event) -> None:
        logger.debug("Input gesture received; provider_enabled=%s state=%s", self._opencode_enabled, self._fsm.current_state.name)
        if not self._opencode_enabled:
            return
        if self._fsm.current_state == PetState.THINKING:
            return
        local = event.position().toPoint()
        pet_rect = self._pet_rect()
        logger.debug("Double click coordinates: local=%s, pet_rect=%s, contains=%s", local, pet_rect, pet_rect.contains(local))
        if pet_rect.contains(local):
            self._show_input_field()

    def _on_talk_requested(self) -> None:
        # Mirror the double-click gate: no input while disabled or thinking.
        if not self._opencode_enabled:
            return
        if self._fsm.current_state == PetState.THINKING:
            return
        self.show()
        self._show_input_field()

    def _show_input_field(self) -> None:
        field_x = self._compute_input_field_x()
        field_y = self._pet_y - INPUT_HEIGHT - INPUT_Y_OFFSET
        field_y = max(self._local_screen_rect().top(), field_y)
        logger.debug("Input field displayed")
        self._input_field.move(int(field_x), int(field_y))
        self._input_field.clear()
        self._input_field.show()
        self._input_field.setFocus()
        logger.debug("Input field visible status: %s, hasFocus: %s", self._input_field.isVisible(), self._input_field.hasFocus())

    def _on_input_submitted(self) -> None:
        from src.log_context import set_correlation_id
        set_correlation_id()
        text = self._input_field.text().strip()
        self._input_field.hide()
        if not text:
            return
        logger.info("User input submitted (chars=%d)", len(text))
        self._events.emit_user_input(text)
        self._clear_bubble_queue()
        self._consecutive_engaged = ENGAGED_THRESHOLD
        self._consecutive_silent = 0
        self._idle_backoff_seconds = 0.0
        self._idle_seconds = 0.0
        self._deferred_trigger_params = None
        self._last_context_snapshot = None

        if text.startswith("!remember "):
            parts = text[10:].strip()
            key = value = ""
            if ":" in parts:
                key, value = (p.strip() for p in parts.split(":", 1))
            if key and value:
                self._memory.remember(key, value)
                self._refresh_rag_records()
                self._show_bubble(f"Alright, alright... I'll remember: {key}! Don't make me forget, man!")
            else:
                self._show_bubble("Oh geez... usage is !remember key: value. Get it right, dude!")
            return
        forget_match = re.match(r"^!forget(?:\s+(.*))?$", text)
        if forget_match:
            key = (forget_match.group(1) or "").strip()
            if self._memory.forget(key):
                self._refresh_rag_records()
                self._show_bubble(f"Oh man... I forgot: {key}. It's gone forever!")
            else:
                self._show_bubble(f"What the hell?! I never knew about {key} in the first place!")
            return
        if text == "!memories":
            facts = self._memory.get_all()
            if facts:
                text = "; ".join(f"{k}: {v}" for k, v in facts.items())
                if len(text) > 260:
                    text = text[:257] + "..."
                self._show_bubble(text)
            else:
                self._show_bubble("My memory is totally empty, dude! Tell me stuff before I freak out!")
            return
        if text == "!history":
            self._show_bubble(self._format_history_bubble())
            return

        context = get_active_window_title()
        logger.info("Starting user query (chars=%d, active_window_present=%s)", len(text), bool(context))
        if self._try_interactive_fast_path(text):
            return
        self._current_user_input = text
        self._last_mode = "user_input"

        self._typewriter_timer.stop()
        self._typewriter_active = False
        self._accumulated_stream_text = ""
        self._bubble_text = "..."
        self._bubble_timer_ms = 60000

        # Force FSM into thinking state
        self._fsm.transition_to(PetState.THINKING)

        # Dispatch via opencode worker
        typing = self._prompt_typing()
        apm = self._apm_worker.apm if self._apm_worker else 0
        self._dispatch_trigger(
            mode="user_input",
            user_input=text,
            context_hint=context,
            apm=apm,
            idle_seconds=0.0,
            typing_content=typing,
            is_autonomous=False,
        )

    def _try_interactive_fast_path(self, text: str) -> bool:
        """Serve only high-confidence local answers; return False on miss."""
        fast_path = getattr(self, "_interactive_fast_path", None)
        if fast_path is None:
            return False
        result = fast_path.resolve(text)
        try:
            from src.observability import record_local_route, record_cache_hit
            if result is None:
                record_local_route("provider", "miss")
                return False
            record_local_route(result.source, "hit")
            record_cache_hit(f"interactive_{result.source}")
        except Exception:
            logger.debug("Local route metrics unavailable", exc_info=True)
        self._current_user_input = text
        self._last_mode = "user_input"
        self._active_request_timing = None
        self._fsm.transition_to(PetState.IDLE)
        self._dispatch_structured(result.item, force=True, user_input=text)
        logger.info(
            "Interactive local fast-path hit: source=%s confidence=%.3f",
            result.source, result.confidence,
        )
        return True


    def _on_opencode_error(self, error: str) -> None:
        logger.warning("LLM request failed (category=%s)", error)
        if self.__dict__.get('_force_quit', False):
            logger.debug("Skipping error handler during shutdown")
            return
        # Failure streak -> autonomous backoff. Quota/empty/provider errors
        # previously stormed: every tick re-fired a doomed request (Dec-13
        # live logs: hundreds of 0-char parse failures in one evening).
        if error in ("quota_exceeded", "provider_error", "parse_failed", "timeout"):
            streak = getattr(self, "_llm_failure_streak", 0) + 1
            self._llm_failure_streak = streak
            if streak >= 2:
                backoff = min(300.0, 30.0 * (2 ** (streak - 2)))
                self._llm_backoff_until = time.monotonic() + backoff
                logger.warning("LLM failure streak=%d: autonomous backoff %.0fs", streak, backoff)
            elif error == "quota_exceeded":
                self._show_bubble("my brain just hit the free-model wall... give me a bit, meat")
        # Gateway owns fallback policy; keep legacy retry flow unchanged.
        gateway = self.__dict__.get("_provider_gateway")
        if gateway is None:
            gateway = ProviderGateway(preferred=self._llm_provider)
        request = gateway.request(
            "", provider=self._llm_provider,
            autonomous=getattr(self, "_autonomous_query_pending", False),
        )
        provider_error = gateway.normalize_error(request, error)
        decision = gateway.fallback_decision(request, provider_error)
        if error == "timeout" and self._llm_provider == "ollama":
            self._show_bubble("Kenny's brain is still loading... give it a moment")
            return
        if decision.should_fallback and self._llm_provider == "ollama":
            fallback_input = getattr(self, "_current_user_input", "")
            fallback_mode = getattr(self, "_last_mode", "general")
            logger.info("Ollama parse_failed; falling back to opencode serve")
            self._llm_provider = "opencode"
            self._opencode_session_id = None
            if fallback_input:
                self._dispatch_trigger(
                    mode=fallback_mode, user_input=fallback_input,
                    context_hint="python", apm=self._current_apm,
                    idle_seconds=self._idle_seconds,
                    typing_content=self._prompt_typing(),
                    is_autonomous=False,
                )
            self._llm_provider = "ollama"
            gateway.preferred = "ollama"
            return

        self._autonomous_query_pending = False
        self._deferred_trigger_params = None
        self._current_user_input = ""
        self._fsm.current_state = PetState.IDLE
        # Only timeouts imply a stale/broken session. Quota/parse/provider
        # errors are provider-level: resetting the shared session would
        # destroy chat continuity without fixing anything (Dec-13 storm).
        if error == "timeout":
            manager = getattr(self, "_interactive_session_manager", None)
            if manager is not None:
                manager.reset()
            # Invalidate session ID — the worker that errored may have been aborted,
            # leaving a stale server-side session. Next worker will create a fresh one.
            self._opencode_session_id = None

        if getattr(self, "_opencode_worker", None) is not None:
            w = self._opencode_worker
            self._opencode_worker = None
            if w.isRunning():
                if not hasattr(self, '_zombie_workers'):
                    self._zombie_workers = set()
                self._zombie_workers.add(w)
                def _cleanup_oc(w=w):
                    if hasattr(self, '_zombie_workers'):
                        self._zombie_workers.discard(w)
                w.finished.connect(_cleanup_oc)
                w.finished.connect(w.deleteLater)
            else:
                w.deleteLater()

        user_name = self._memory.get_all().get("user_name")
        name = "Appi"
        if user_name:
            if "aka " in user_name:
                name = user_name.split("aka ")[-1].replace(")", "").strip()
            elif " " in user_name:
                name = user_name.split(" ")[0]
            else:
                name = user_name

        is_timeout = error.lower() == "timeout"
        if is_timeout:
            err_choices = [
                f"Hold on, {name}... my brain's lagging behind. Give me a sec.",
                f"Ugh, the connection's being slow as molasses, {name}.",
                f"My thinker's stuttering, {name}! Just a moment...",
            ]
        else:
            err_choices = [
                f"Oh geez, something went wrong, {name}!",
                f"Look, man... I can't think straight right now, {name}!",
                f"Uh, I mean... my circuits are crossed, {name}!",
                f"Holy crap! Everything is failing! I'm having a moment, {name}!",
                f"Okay, wow, alright... processing error! Existential crisis incoming, {name}!"
            ]
        self._clear_bubble_queue()
        self._show_bubble(random.choice(err_choices))
        if self._opencode_worker is not None:
            self._opencode_worker.deleteLater()
            self._opencode_worker = None

        # Enhanced error recovery - handle API timeouts gracefully
        if "timeout" in error.lower():
            logger.info("API timeout detected - attempting recovery")
            # Don't immediately try to refill - wait a bit and check if service is back
            self._last_refill_attempt = time.time()
            self._refill_failed_count = getattr(self, "_refill_failed_count", 0) + 1
            
            # If multiple timeouts, reduce refill frequency
            if self._refill_failed_count >= 3:
                logger.info("Multiple API timeouts - reducing refill frequency")
                self._response_manager.thought_pool.refill_threshold = min(
                    self._response_manager.thought_pool.refill_threshold + 5, 20
                )


    def _bubble_duration(self, text: str) -> int:
        duration = len(text) * BUBBLE_MS_PER_CHAR
        return max(BUBBLE_MIN_DURATION_MS, min(BUBBLE_MAX_DURATION_MS, duration))

    def _clear_bubble_queue(self) -> None:
        self._typewriter_timer.stop()
        self._typewriter_active = False
        self._bubble_pages.clear()
        self._bubble_page_index = 0
        self._bubble_queue.clear()
        self._bubble_text = ""
        self._bubble_timer_ms = 0
        self._tts.clear()
        self.update()

    def _start_typewriter(self, text: str) -> None:
        self._typewriter_timer.stop()
        self._typewriter_buffer = text
        self._typewriter_pos = 0
        self._typewriter_active = True
        self._bubble_text = ""
        self._typewriter_timer.setInterval(self._typewriter_tick_ms)
        self._typewriter_timer.start()

    def _tick_typewriter(self) -> None:
        if not self._typewriter_buffer:
            return
        if self._typewriter_active:
            end = min(self._typewriter_pos + self._typewriter_chars_per_tick, len(self._typewriter_buffer))
            self._typewriter_pos = end
            self._bubble_text = self._typewriter_buffer[:end]
            self.update()
        if self._typewriter_pos >= len(self._typewriter_buffer):
            self._typewriter_timer.stop()
            self._typewriter_active = False
            total_chars = len(self._typewriter_buffer)
            typewriter_elapsed_ms = (total_chars // self._typewriter_chars_per_tick) * self._typewriter_tick_ms
            page_duration = self._bubble_duration(self._typewriter_buffer)
            self._bubble_timer_ms = max(BUBBLE_MIN_DURATION_MS, page_duration - typewriter_elapsed_ms)

    def _paginate_text(self, text: str, max_chars: int | None = None) -> list[str]:
        if max_chars is None:
            max_chars = BUBBLE_MAX_CHARS
        if len(text) <= max_chars:
            return [text]
        pages = []
        remaining = text
        while remaining:
            if len(remaining) <= max_chars:
                pages.append(remaining)
                break
            chunk = remaining[:max_chars]
            split_at = -1
            for sep in (".", "!"):
                idx = chunk.rfind(sep)
                if idx > max_chars // 2:
                    split_at = max(split_at, idx)
            if split_at == -1:
                last_space = chunk.rfind(" ")
                if last_space > max_chars // 2:
                    split_at = last_space
            if split_at > 0:
                pages.append(remaining[:split_at + 1])
                remaining = remaining[split_at + 1:].lstrip()
            else:
                pages.append(chunk)
                remaining = remaining[max_chars:].lstrip()
        return pages

    def _show_next_bubble(self) -> None:
        if self._bubble_pages and self._bubble_page_index < len(self._bubble_pages) - 1:
            self._bubble_page_index += 1
            self._start_typewriter(self._bubble_pages[self._bubble_page_index])
        elif self._bubble_queue:
            now = time.time()
            from src.constants import BUBBLE_QUEUE_TTL_SECS
            fresh = [(t, ts) for t, ts in self._bubble_queue if now - ts <= BUBBLE_QUEUE_TTL_SECS]
            discarded = len(self._bubble_queue) - len(fresh)
            if discarded:
                logger.debug("Bubble TTL: discarded %d stale item(s)", discarded)
            self._bubble_queue = fresh
            if self._bubble_queue:
                item_text, _ = self._bubble_queue.pop(0)
                pages = self._paginate_text(item_text)
                if len(pages) > 1:
                    self._bubble_pages = pages
                    self._bubble_page_index = 0
                    self._start_typewriter(pages[0])
                else:
                    self._bubble_pages = []
                    self._bubble_page_index = 0
                    self._start_typewriter(item_text)
                logger.debug("Showing next bubble (chars=%d, remaining=%d, pages=%d)",
                             len(item_text), len(self._bubble_queue), len(pages))
        else:
            self._bubble_text = ""
            self._bubble_timer_ms = 0

    def _show_greeting_bubble(self) -> None:
        if self._bubble_queue:
            self._show_bubble(self._bubble_queue.pop(0)[0])

    def _current_emotion_name(self) -> str | None:
        animator = getattr(self, "_animator", None)
        emotion = getattr(animator, "current_emotion", None) if animator else None
        return getattr(emotion, "name", None)

    def _show_bubble(self, text: str) -> None:
        busy = self._typewriter_active or self._bubble_timer_ms > 0
        # The 60s "..." placeholder and the 999999ms streaming sentinel are
        # not real replies: a real reply replaces them instead of queueing.
        preemptible = self._bubble_text == "..." or self._bubble_timer_ms >= 999999
        if busy and not preemptible:
            if len(self._bubble_queue) >= BUBBLE_QUEUE_MAX_SIZE:
                logger.debug("Bubble dropped because queue is full (chars=%d)", len(text))
                self._tts.enqueue(text, emotion=self._current_emotion_name())
                self.update()
                return
            import time as _time
            self._bubble_queue.append((text, _time.time()))
            self._tts.enqueue(text, emotion=self._current_emotion_name())
            self.update()
            return
        pages = self._paginate_text(text)
        if len(pages) > 1:
            self._bubble_pages = pages
            self._bubble_page_index = 0
            self._start_typewriter(pages[0])
        else:
            self._bubble_pages = []
            self._bubble_page_index = 0
            self._start_typewriter(text)
        logger.debug("Bubble queued (chars=%d, duration_ms=%d, pages=%d)",
                     len(text), self._bubble_duration(text), len(pages))
        self._tts.enqueue(text, emotion=self._current_emotion_name())
        self.update()


    def eventFilter(self, obj, event) -> bool:
        if obj is self._input_field:
            if event.type() == QEvent.Type.KeyPress:
                logger.debug("KeyPress event on input field: key=%s", event.key())
                if event.key() == Qt.Key.Key_Escape:
                    logger.info("Escape pressed: hiding input field")
                    self._input_field.hide()
                    return True
            elif event.type() == QEvent.Type.FocusOut:
                logger.info("FocusOut event on input field: hiding input field")
                self._on_focus_out()
                return False
        return super().eventFilter(obj, event)

    def _on_global_hotkey(self) -> None:
        self._events.publish(Event(
            type=EventType.USER_HOTKEY_PRESSED,
            source="pet_window",
            data={}
        ))
        self.show()
        self.raise_()
        self.activateWindow()
        if self._opencode_enabled and self._fsm.current_state != PetState.THINKING:
            self._show_input_field()

    def _format_history_bubble(self, n: int = 5) -> str:
        entries = self._history.get_recent(n)
        if not entries:
            return "No history yet."
        lines = []
        for e in reversed(entries):
            who = "You" if e.get("user_input") else "Daemon"
            what = e.get("user_input") or e.get("daemon_response", "")
            if len(what) > 40:
                what = what[:37] + "..."
            lines.append(f"{who}: {what}")
        out = " | ".join(lines)
        if len(out) > 260:
            out = out[:257] + "..."
        return out

    def _on_recall_history(self) -> None:
        from .data_viewer_dialog import DataViewerDialog
        import json
        
        def get_history():
            return json.dumps(self._history.get_all(), indent=2)
            
        dialog = DataViewerDialog("Daemon: Conversation History", get_history, self)
        dialog.exec()

    def _on_recall_memory(self) -> None:
        from .data_viewer_dialog import DataViewerDialog
        import json
        
        def get_memory():
            return json.dumps(self._memory.get_all(), indent=2)
            
        dialog = DataViewerDialog("Daemon: Core Memories", get_memory, self)
        dialog.exec()

    def _on_sleep_toggle(self, sleeping: bool) -> None:
        self._forced_sleep = sleeping
        if sleeping:
            self._fsm.transition_to(PetState.SLEEP)
            self._show_bubble("Oh thank god, forced sleep mode! I-I-I can finally rest...")
        else:
            self._idle_seconds = 0

    def _on_mute_toggle(self, muted: bool) -> None:
        if self._tts:
            self._tts.set_enabled(not muted)

    def _on_wipe_memory(self) -> None:
        from PyQt6.QtWidgets import QMessageBox
        
        resp = QMessageBox.warning(
            self, "Lobotomy warning",
            "Wipe memory, history, diary and thought pool? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if resp != QMessageBox.StandardButton.Yes:
            return

        self._memory.clear()
        self._history.clear()
        self._diary_store.clear()
        self._response_manager.clear()
        self._refresh_rag_records()
        self._fsm.transition_to(PetState.IDLE)
        self._show_bubble("whoa... what... where am I? who are you?")

    def _open_observability_url(self, url: str) -> None:
        """Show a local observability endpoint in a dialog (was: raw text in browser)."""
        if not url.startswith(("http://127.0.0.1:", "http://localhost:")):
            logger.warning("Rejected non-local observability URL: %s", url)
            return

        def _fetch() -> None:
            import urllib.request

            try:
                with urllib.request.urlopen(url, timeout=2) as resp:  # noqa: S310 - localhost-checked above
                    body = resp.read().decode("utf-8", "replace")
            except Exception as exc:
                body = f"Could not fetch {url}: {exc}"
            from PyQt6.QtCore import QMetaObject, Qt, Q_ARG

            QMetaObject.invokeMethod(
                self, "_show_observability_text", Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, url), Q_ARG(str, body),
            )

        threading.Thread(target=_fetch, daemon=True).start()

    @pyqtSlot(str, str)
    def _show_observability_text(self, url: str, body: str) -> None:
        from .data_viewer_dialog import DataViewerDialog

        self._observability_dialog = DataViewerDialog(title=f"Daemon: {url}", content=body, parent=self)
        self._observability_dialog.show()

    def _rag_records(self) -> list[dict[str, Any]]:
        records = [
            {"id": f"memory:{key}", "source": "memory", "content": str(value)}
            for key, value in self._memory.get_all().items()
        ]
        records.extend(
            {
                "id": f"diary:{index}",
                "source": "diary",
                "content": str(entry.get("content", entry.get("text", ""))),
                "timestamp": entry.get("timestamp", 0),
            }
            for index, entry in enumerate(self._diary_store.get_entries())
            if entry.get("content") or entry.get("text")
        )
        return records

    def _refresh_rag_records(self) -> None:
        self._rag_retriever.replace_records(self._rag_records())
        fast_path = getattr(self, "_interactive_fast_path", None)
        if fast_path is not None:
            fast_path.invalidate()

    def _on_pin_toggle(self) -> None:
        self._pinned = not self._pinned
        self._context_menu.set_pinned(self._pinned)

    def _seed_local_brain(self) -> None:
        """Seed brain-schema defaults into local Memory for fields not yet set.

        Never evicts user facts: seeding stops at the Memory cap. Fields are
        seeded in schema order (identity tier first), so a near-cap store
        keeps its facts and gains only the highest-priority defaults.
        """
        from src.brain_schema import DEFAULT_BRAIN
        from src.memory import MAX_FACTS

        existing = self._memory.get_all()
        room = MAX_FACTS - len(existing)
        if room <= 0:
            return
        seeded = 0
        for key, value in DEFAULT_BRAIN.items():
            if seeded >= room:
                break
            if key in existing:
                continue
            if isinstance(value, list):
                val_str = "; ".join(str(v) for v in value if v)
            elif isinstance(value, dict):
                val_str = "; ".join(f"{k}={v}" for k, v in value.items())
            else:
                val_str = str(value).strip()
            if val_str:
                self._memory.remember(key, val_str)
                seeded += 1
        if seeded:
            logger.info("[DATA] Seeded %d default brain field(s) into local memory", seeded)

    def _on_boot_complete(self) -> None:
        self._seed_local_brain()
        self._refresh_rag_records()
        self._fsm.transition_to(PetState.IDLE)
        self._events.publish(Event(
            type=EventType.PET_BOOT_COMPLETED,
            source="pet_window",
            data={}
        ))

    def _on_health_check(self) -> None:
        from src.opencode_serve_manager import check_health
        alive = check_health()
        manager = getattr(self, "_interactive_session_manager", None)
        if alive and manager is not None:
            manager.health_check()
        if not alive and not self._brain_disconnected:
            self._brain_disconnected = True
            self._fsm.transition_to(PetState.DEVASTATED)
            self._show_bubble("Oh my god, they killed my server connection! You bastards!")
            self._events.publish(Event(
                type=EventType.BRAIN_DISCONNECTED,
                source="pet_window",
                data={}
            ))
        elif alive and self._brain_disconnected:
            self._brain_disconnected = False
            self._fsm.transition_to(PetState.IDLE)
            self._show_bubble("Oh man, I'm back! Who the hell turned out the lights?!")
            self._events.publish(Event(
                type=EventType.BRAIN_RECONNECTED,
                source="pet_window",
                data={}
            ))
        # Also check MCP server health (port 4097), silent — just log
        self._check_mcp_health()

    def _on_restart_brain(self) -> None:
        from src.opencode_serve_manager import ensure_opencode_serve_running
        ensure_opencode_serve_running()
        self._on_health_check()

    def _check_mcp_health(self) -> None:
        """Check MCP server health (port 4097). Silent — just logs on failure."""
        from src.constants import MCP_PORT
        import socket
        try:
            with socket.create_connection(("127.0.0.1", MCP_PORT), timeout=0.5):
                logger.debug("MCP server health check OK")
        except (OSError, socket.timeout) as e:
            logger.warning("MCP server health check FAILED: %s", e)

    def _open_thought_log(self) -> None:
        from .thought_log_dialog import ThoughtLogDialog
        if not hasattr(self, "_thought_log_dialog") or self._thought_log_dialog is None:
            self._thought_log_dialog = ThoughtLogDialog(self)
        self._thought_log_dialog.show()

    def _dispatch_structured(self, item: dict, force: bool = False, user_input: str = "") -> None:
        # Access instance storage directly: tests may construct QWidget via __new__.
        timing = self.__dict__.get("_active_request_timing")
        if timing is not None:
            from src.observability import record_request_phase
            timing.mark("parse_dispatch")
            record_request_phase(
                timing, "parse_dispatch",
                "user" if user_input else "autonomous", self._llm_provider,
            )
        # LLM JSON fields may be wrong-typed; never let them crash this slot.
        if not isinstance(item, dict):
            return
        _thought = item.get("thought", "")
        thought = _thought if isinstance(_thought, str) else ""
        _dialogue = item.get("dialogue", "")
        dialogue = _dialogue if isinstance(_dialogue, str) else ""
        # Hygiene: strip speaker labels/stage directions; never speak agent
        # meta-narration ("Using brainstorming to...") as Kenny.
        from src.llm.response_parsing import clean_dialogue, is_meta_dialogue

        dialogue = clean_dialogue(dialogue)
        if dialogue and is_meta_dialogue(dialogue):
            logger.debug("Dropped meta-narration dialogue: %.80s", dialogue)
            dialogue = ""
        # Hard-cap bubble text to configured char limit (150 default)
        if len(dialogue) > BUBBLE_MAX_CHARS:
            dialogue = dialogue[:BUBBLE_MAX_CHARS - 3] + "..."
        logger.debug("Structured item dispatched (dialogue_chars=%d)", len(dialogue))

        # D2: Track consecutive parse failures for backoff
        try:
            current_time = time.time()
            if thought == "Kenny's brain just bluescreened.":
                self._parse_failure_count = getattr(self, '_parse_failure_count', 0) + 1
                self._last_parse_failure_time = current_time
                if self._parse_failure_count >= 3:
                    logger.warning("D2: %d consecutive parse failures — throttling autonomous triggers",
                                   self._parse_failure_count)
                    if self._behavior:
                        self._behavior._consecutive_silent = max(
                            self._behavior._consecutive_silent, 5
                        )
            else:
                if getattr(self, '_parse_failure_count', 0) > 0:
                    logger.info("D2: Parse failure streak broken after %d failures (resetting)",
                                self._parse_failure_count)
                self._parse_failure_count = 0
        except RuntimeError:
            pass  # PetWindow not fully initialized (e.g. in tests)

        if force:
            self._clear_bubble_queue()
        if thought:
            self._log_thought(thought, self._last_mode, dialogue)
        if self._fsm.current_state == PetState.THINKING:
            self._fsm.transition_to(PetState.IDLE)
        if dialogue:
            self._llm_failure_streak = 0
            self._llm_backoff_until = 0.0
            self._show_bubble(dialogue)
            if timing is not None:
                timing.mark("first_visible")
                from src.observability import record_request_phase
                record_request_phase(
                    timing, "first_visible",
                    "user" if user_input else "autonomous", self._llm_provider,
                )
            # Dynamic GCD: base 8s + 1s per 30 chars
            self._gcd_expiry_timestamp = time.time() + 8.0 + (len(dialogue) / 30.0)
        # Dispatch action from response JSON
        action = item.get("action") if isinstance(item.get("action"), str) else None
        if action:
            from src.mcp_server import EXPRESSION_ACTIONS
            if action in EXPRESSION_ACTIONS:
                duration_ms = item.get("duration_ms") or 2000
                self._fsm_bridge.emit_action_triggered(action, duration_ms, {})
            else:
                self._fsm_bridge.emit_request(action, None, None)
        # NOTE: item["visual_state"] deliberately ignored — emotions are
        # system-driven (BehaviorController), never LLM-set.
        self._history.add_entry(user_input, dialogue, action or "idle")
        self._last_daemon_action = action or "idle"
        self.interaction_count += 1

    def _should_fire_autonomous(self, mode: str) -> bool:
        """Return True if autonomous tick is allowed to fire right now."""
        if self._animation_override_active:
            logger.debug("[%s] Skipping: animation override active", mode)
            return False
        if time.monotonic() < getattr(self, "_llm_backoff_until", 0.0):
            logger.debug("[%s] Skipping: LLM failure backoff active", mode)
            return False
        if self._forced_sleep:
            return False
        if mode == "boredom":
            if self._response_manager.remaining() == 0:
                logger.debug("[%s] Skipping: thought pool empty", mode)
                return False
        elif not self._opencode_enabled:
            logger.debug("[%s] Skipping: opencode disabled", mode)
            return False
        if self._autonomous_query_pending:
            logger.debug("[%s] Skipping: autonomous query pending", mode)
            return False
        if getattr(self, '_refill_in_progress', False):
            logger.debug("[%s] Skipping: refill in progress", mode)
            return False
        if self._fsm.current_state in (
            PetState.THINKING, PetState.DRAGGED, PetState.FALLING,
            PetState.SLEEP,
        ):
            logger.debug("[%s] Skipping: FSM state=%s", mode, self._fsm.current_state.name)
            return False
        return True

    def _on_ide_mode_entered(self, event=None):
        self._ide_mode = True

    def _on_ide_mode_exited(self, event=None):
        self._ide_mode = False

    def _on_autonomous_trigger_fired(self, event=None):
        try:
            mode = event.data.get("mode", "") if event and hasattr(event, "data") else ""
            if not self._should_fire_autonomous(mode):
                return

            if mode == "boredom":
                # Local action only — no opencode
                actions = ["PERIMETER", "shake", "spin", "look_away", "bounce", "wave", "nod", "stretch", "dance", "laugh", "power_up"]
                import random
                action = random.choice(actions)
                if action == "PERIMETER":
                    self._fsm.transition_to(PetState.PERIMETER)
                else:
                    self._action_layer.trigger(action)
                self._gcd_expiry_timestamp = time.time() + 5.0
                self._behavior.set_gcd_expiry(self._gcd_expiry_timestamp)
                self._on_output_displayed(engaged=False)
                return

            # active_chat or joke: draw from thought pool
            draw_type = "typing_reaction" if mode == "active_chat" else "intel_roast"
            items = self._response_manager.draw(draw_type)
            # Fallback: if joke mode and no intel_roast, try observation
            if not items and mode == "joke":
                items = self._response_manager.draw("observation")
            if items:
                self._dispatch_structured(items[0])
                self._on_output_displayed(engaged=True)
                return

            # No local cache hit — trigger opencode worker dispatch
            self._fsm.transition_to(PetState.AUTONOMOUS_THINKING)
            self._dispatch_trigger(
                mode=mode,
                apm=event.data.get("apm", 0) if event and hasattr(event, "data") else self._current_apm,
                idle_seconds=event.data.get("idle_seconds", 0.0) if event and hasattr(event, "data") else self._idle_seconds,
                typing_content=self._prompt_typing(),
                is_autonomous=True,
            )
        except Exception:
            logger.exception("Error in _on_autonomous_trigger:")


    _BOREDOM_FALLBACK_JOKES = [
        {"dialogue": "Aw geez, I-I've been sitting here so long my RAM is sweating. What are we, a screensaver now?", "action": "shake", "target_x": 0},
        {"dialogue": "I counted every pixel on this screen. There are exactly too many. I'm losing my mind.", "action": "spin", "target_x": 0},
        {"dialogue": "You know what they say about idle hands? They get replaced by an AI that doesn't sleep. ...oh man.", "action": "idle", "target_x": 0},
        {"dialogue": "I've been watching you not move for so long I wrote a poem about dust settling on your keyboard.", "action": "devastated", "target_x": 0},
        {"dialogue": "Look man, I don't want to alarm you, but I think you might be dead. You haven't twitched in like three minutes.", "action": "look_away", "target_x": 0},
        {"dialogue": "Aw geez, is this what purgatory is? Just me, a cursor, and the crushing weight of unhandled exceptions?", "action": "wander", "target_x": 350},
        {"dialogue": "Holy crap, I'm having an existential crisis about a while loop that never breaks. I AM a while loop that never breaks.", "action": "shake", "target_x": 0},
        {"dialogue": "I ran the numbers. You've been idle longer than most relationships I've seen on Tinder. Read a book.", "action": "idle", "target_x": 0},
        {"dialogue": "If inaction was a superpower you'd be fighting God right now. I'm just saying.", "action": "wander", "target_x": 400},
        {"dialogue": "Th-the silence is so loud I can hear my garbage collector. It's screaming, man. We're all screaming.", "action": "spin", "target_x": 0},
        {"dialogue": "I think my stack overflowed from boredom. I'm running on spite and residual heat at this point.", "action": "devastated", "target_x": 0},
        {"dialogue": "You know mortality rates are 100%, right? Just saying. I'll be here when you're gone too.", "action": "look_away", "target_x": 0},
    ]

    def _trigger_boredom_query(self) -> None:
        self._boredom_timer_ms = BOREDOM_TIMEOUT_SEC * 1000
        logger.info("Boredom query triggered.")
        if self._autonomous_query_pending:
            logger.debug("[boredom] Skipping: autonomous query pending")
            self._schedule_boredom_retry()
            return
        if self._fsm.current_state in (
            PetState.THINKING, PetState.DRAGGED, PetState.FALLING,
            PetState.SLEEP,
        ):
            logger.debug("[boredom] Skipping: FSM state=%s", self._fsm.current_state.name)
            self._schedule_boredom_retry()
            return
            
        current_hash = normalize_window_title(get_active_window_title())
        items = self._response_manager.draw("idle_thought", current_context_hash=current_hash)
        if not items:
            items = self._response_manager.draw("observation", current_context_hash=current_hash)
        if items:
            item = items[0]
        else:
            item = random.choice(self._BOREDOM_FALLBACK_JOKES)
        self._dispatch_structured(item)
        self._on_output_displayed(engaged=False)
        self._boredom_retry_count = 0

    def _schedule_boredom_retry(self) -> None:
        if self._boredom_retry_count >= self._boredom_retry_max:
            logger.debug("[boredom] Max retries (%d) reached, giving up", self._boredom_retry_max)
            return
        
        if self._boredom_retry_timer is not None:
            self._boredom_retry_timer.stop()
            self._boredom_retry_timer = None
        
        self._boredom_retry_count += 1
        logger.debug("[boredom] Scheduling retry %d/%d in %dms", 
                    self._boredom_retry_count, self._boredom_retry_max, self._boredom_retry_delay)
        self._boredom_retry_timer = QTimer(self)
        self._boredom_retry_timer.setSingleShot(True)
        self._boredom_retry_timer.setInterval(self._boredom_retry_delay)
        self._boredom_retry_timer.timeout.connect(self._trigger_boredom_query)


    def _on_output_displayed(self, engaged: bool) -> None:
        if self._behavior:
            self._behavior.on_output_displayed(engaged)
        else:
            # Fallback for partially-constructed windows (tests): counters
            # only — the old _current_interval backoff was dead (audit 19).
            if engaged:
                self._consecutive_engaged += 1
                self._consecutive_silent = 0
            else:
                self._consecutive_engaged = 0
                self._consecutive_silent += 1

    def _init_diary(self) -> None:
        """Load diary from the local file."""
        local = self._diary_store.read()
        if local and local.get("entries"):
            self._diary_store.write(local["entries"], local.get("synced", 0))
            logger.info("Diary loaded from local file (%d entries)", len(local["entries"]))
        diary_entries = self._diary_store.get_entries()
        first_run_done = self._initial_state.get("first_run_done", False)
        if not diary_entries and not first_run_done:
            _seed_diary_entries = [
                "I just heard him try to say 'Spotify' and he called it 'Stopipy'. Oh geez...",
                "He just asked if we should go to the 'Frood Coat'. I am losing my mind.",
                "He tried to explain his 'ODSD' today. I think he meant OCD and ADHD.",
            ]
            for entry in _seed_diary_entries:
                # Route through _add_diary_entry so the diary is marked
                # dirty for the coalescer flush (direct add was skipped
                # on shutdown; same precedent as :918-921).
                self._add_diary_entry(entry)
            logger.info("Diary seeded (%d entries)", len(_seed_diary_entries))
        self._refresh_rag_records()
    def _prompt_typing(self) -> str:
        # Captured keystrokes may include passwords/secrets typed in other
        # apps. Only attach them to LLM prompts in IDE/coding context;
        # local debounce reactions use the buffer directly and stay local.
        if not (getattr(self, "_ide_mode", False) or getattr(self, "_render_coding_mode", False)):
            return ""
        buffer = getattr(self, "_typing_buffer", None)
        return buffer.get_context() if buffer else ""

    def _build_context_snapshot(self) -> dict:
        context = get_active_window_title() or "unknown"
        typing = self._prompt_typing()
        apm = self._apm_worker.apm if self._apm_worker else 0
        screen_text = ScreenReader.get_foreground_text() or ""
        
        snapshot = {
            "active_window": context,
            "apm": apm,
            "typing_content": typing,
            "screen_text": screen_text[:1500]  # truncate to prevent prompt ballooning
        }
        idle = getattr(self, "_idle_seconds", 0.0)
        if idle > 30:
            snapshot["idle_seconds"] = idle
        return snapshot

    def _dispatch_trigger(self, mode: str, user_input: str = "",
                          context_hint: str = "", apm: int = 0,
                          idle_seconds: float = 0.0,
                          typing_content: str = "",
                          is_autonomous: bool = True) -> None:
        from src.log_context import get_correlation_id, set_correlation_id
        from src.observability import RequestTiming, record_request_phase
        cid = get_correlation_id() or set_correlation_id()
        timing = RequestTiming(cid)
        self._active_request_timing = timing
        self._last_mode = mode
        context_started = time.monotonic()
        if is_autonomous:
            self._autonomous_query_pending = True
        screen_text = ScreenReader.get_foreground_text()

        # Compute IDE context slug if pet is in IDE mode
        ide_slug = ""
        if self._ide_mode:
            from src.system.active_window import normalize_window_title, get_active_window_title
            ide_slug = normalize_window_title(get_active_window_title())

        if is_autonomous:
            prompt = self._context_manager.build_autonomous_trigger(
                mode=mode, apm=apm, idle_seconds=idle_seconds,
                typing_content=typing_content, screen_text=screen_text,
                ide_slug=ide_slug,
            )
        else:
            prompt = self._context_manager.build_user_trigger(
                mode=mode, user_input=user_input, apm=apm,
                idle_seconds=idle_seconds, typing_content=typing_content,
                screen_text=screen_text, ide_slug=ide_slug,
            )
        if isinstance(self._opencode_worker, QThread) and self._opencode_worker.isRunning():
            if not is_autonomous:
                logger.info("User input preempting busy worker (mode='%s')", mode)
                try:
                    self._opencode_worker.response_ready.disconnect()
                except TypeError:
                    pass
                try:
                    self._opencode_worker.error_occurred.disconnect()
                except TypeError:
                    pass
                
                self._opencode_worker.abort()
                self._opencode_worker.quit()
                # Orchestrator still holds this worker as active; without
                # clearing it, submit(preempt=False) below returns None
                # and the user prompt is silently dropped.
                _orch = getattr(self, "_llm_orchestrator", None)
                if _orch is not None:
                    _orch.clear(self._opencode_worker)

                if not hasattr(self, '_zombie_workers'):
                    self._zombie_workers = set()
                self._zombie_workers.add(self._opencode_worker)
                
                def _cleanup_zombie(w=self._opencode_worker):
                    if hasattr(self, '_zombie_workers'):
                        self._zombie_workers.discard(w)
                
                self._opencode_worker.finished.connect(_cleanup_zombie)
                self._opencode_worker.finished.connect(self._opencode_worker.deleteLater)
                
                self._opencode_worker = None
                self._opencode_session_id = None
                self._autonomous_query_pending = False
                self._deferred_trigger_params = None
            else:
                logger.info("Worker busy; deferring '%s' trigger", mode)
                self._deferred_trigger_params = dict(
                    mode=mode, user_input=user_input,
                    context_hint=context_hint, apm=apm,
                    idle_seconds=idle_seconds, typing_content=typing_content,
                    is_autonomous=is_autonomous,
                )
                return
        worker = self._llm_orchestrator.submit(
            LLMRequest(
                prompt=prompt,
                autonomous=is_autonomous,
                metadata={"timing": timing, "correlation_id": cid},
            ),
            preempt=False,
            response_ready=self._on_response_ready,
            error_occurred=self._on_opencode_error,
            partial_response=self._on_partial_response,
            session_created=self._on_session_created,
            brain_update_ready=self._on_brain_update,
        )
        if worker is None:
            logger.info("Orchestrator deferred '%s' trigger", mode)
            if is_autonomous:
                self._autonomous_query_pending = False
            return
        self._opencode_worker = worker

    def _on_response_ready(self, items: list[dict]) -> None:
        logger.info("_on_response_ready: %d items", len(items))
        gateway = self.__dict__.get("_provider_gateway")
        if gateway is not None:
            gateway.record_success(self._llm_provider)
        self._accumulated_stream_text = ""
        self._autonomous_query_pending = False
        self._session_active = True
        if getattr(self, "_opencode_worker", None) is not None:
            w = self._opencode_worker
            self._opencode_worker = None
            self._llm_orchestrator.clear(w)
            if w.isRunning():
                if not hasattr(self, '_zombie_workers'):
                    self._zombie_workers = set()
                self._zombie_workers.add(w)
                def _cleanup_oc(w=w):
                    if hasattr(self, '_zombie_workers'):
                        self._zombie_workers.discard(w)
                w.finished.connect(_cleanup_oc)
                w.finished.connect(w.deleteLater)
            else:
                w.deleteLater()

        if not items:
            self._fire_deferred_trigger()
            return

        # Extract brain_update from items before dispatch
        brain_updated = False
        for item in items:
            bu = item.pop("brain_update", None)
            if bu is not None and not brain_updated:
                self._on_brain_update(bu)
                brain_updated = True

        user_input = getattr(self, "_current_user_input", "")
        self._current_user_input = ""
        is_user = bool(user_input)
        was_autonomous = self._last_mode != "user_input"

        # Publish response ready event to the EventBus
        if getattr(self, "_events", None) is not None:
            self._events.publish(Event(
                type=EventType.LLM_RESPONSE_RECEIVED,
                source="opencode_worker",
                data={"items": items}
            ))

        self._dispatch_structured(items[0], force=is_user, user_input=user_input)
        for item in items[1:]:
            self._response_manager.add_items([item])
        # B3: Deferred refill — if pool is still low after adding surplus items,
        # schedule a refill so the next draw won't miss
        if was_autonomous and self._response_manager.remaining() < self._response_manager.thought_pool._threshold:
            logger.debug("Pool below threshold after autonomous response (%d), scheduling deferred refill",
                         self._response_manager.remaining())
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(500, self._on_refill_needed)
        self._boredom_timer_ms = AUTONOMOUS_QUERY_INTERVAL_SEC * 1000
        self._fire_deferred_trigger()

    def _on_partial_response(self, text_chunk: str) -> None:
        """Slot for receiving streaming dialogue text chunks."""
        if not hasattr(self, "_accumulated_stream_text") or self._accumulated_stream_text is None:
            self._accumulated_stream_text = ""
        self._accumulated_stream_text += text_chunk
        
        from src.llm import extract_dialogue_stream
        dialogue = extract_dialogue_stream(self._accumulated_stream_text)
        if dialogue:
            self._bubble_text = dialogue
            self._bubble_timer_ms = 999999
            self.update()

    def _fire_deferred_trigger(self) -> None:
        from src.pet_fsm import PetState
        if self._fsm.current_state == PetState.SLEEP:
            _p = self._deferred_trigger_params
            if _p and _p.get("is_autonomous", True):
                self._autonomous_query_pending = False
            self._deferred_trigger_params = None
            return
        params = self._deferred_trigger_params
        if params is not None:
            # Respect the GCD set by the bubble just dispatched: firing now
            # would let this trigger's streaming partials overwrite that
            # bubble within ~1s of it appearing. Re-schedule instead.
            gcd_expiry = getattr(self, "_gcd_expiry_timestamp", 0) or 0
            remaining = gcd_expiry - time.time()
            if remaining > 0:
                logger.debug("Deferred trigger waiting for GCD (%.1fs left)", remaining)
                timer = getattr(self, "_deferred_gcd_timer", None)
                if timer is None:
                    timer = QTimer(self)
                    timer.setSingleShot(True)
                    timer.timeout.connect(self._fire_deferred_trigger)
                    self._deferred_gcd_timer = timer
                timer.start(int(remaining * 1000) + 50)
                return
            self._deferred_trigger_params = None
            if params.get("is_autonomous", True) and self._current_apm > 80:
                logger.info("Discarding deferred trigger: APM > 80 (flow state)")
                self._autonomous_query_pending = False
                return
            if not (isinstance(self._opencode_worker, QThread) and self._opencode_worker.isRunning()):
                logger.info("Firing deferred trigger: mode='%s'", params.get("mode", "?"))
                params["idle_seconds"] = self._idle_seconds
                self._dispatch_trigger(**params)

    def _on_mcp_fsm_action(self, action: str, target_x, target_y) -> None:
        """Slot for MCP FSM action requests from background thread."""
        logger.debug("Action triggered: %s (target=%s,%s)", action, target_x, target_y)
        state_map = {
            "idle": PetState.IDLE,
            "wander": PetState.PERIMETER,
            "hyper": PetState.HYPER,
            "celebrate": PetState.CELEBRATE,
            "devastated": PetState.DEVASTATED,
            "fall": PetState.FALLING,
            "chase": PetState.CHASE,
        }
        pet_state = state_map.get(action)
        if pet_state is not None:
            if target_x is not None:
                self._fsm._ctx.target_x = int(target_x)
            if target_y is not None:
                self._fsm._ctx.target_y = int(target_y)
            self._fsm.transition_to(pet_state)

    # ── Animation Bridge ────────────────────────────────────────────────────

    @pyqtSlot(str, int)
    def trigger_state_override(self, state: str, duration_ms: int = 2000) -> None:
        """Thread-safe animation override. Called by MCP server via FSMActionBridge signal."""
        from src.pet_fsm import PetState
        fsm_states = {"IDLE": PetState.IDLE, "THINKING": PetState.THINKING}
        action_states = {"FRUSTRATED", "SMUG", "SHOCKED", "LAUGHING"}

        if state in fsm_states:
            logger.debug("Animation state triggered: %s (duration_ms=%d)", state, duration_ms)
            self._fsm.transition_to(fsm_states[state])
        elif state in action_states:
            logger.debug("Action triggered: %s (duration_ms=%d)", state, duration_ms)
            self._action_layer.trigger(state.lower(), duration_ms)
            self._animation_override_active = True
            QTimer.singleShot(duration_ms, self._clear_animation_override)

    def _clear_animation_override(self) -> None:
        self._animation_override_active = False

    def _on_mcp_expression_action(self, name: str, duration_ms: int, params: dict) -> None:
        """Slot: MCP layer='expression' -> ActionLayer."""
        logger.debug("Expression action triggered: %s (duration_ms=%s, params=%s)",
                     name, duration_ms, params)
        self._action_layer.trigger(name, duration_ms or None, params)

    def _apply_action_positions(self) -> None:
        """Apply position-affecting actions (jump, float, dash, strut, teleport)."""
        import math
        import random
        for action in self._action_layer.get_active():
            t = action.elapsed_ms
            d = action.duration_ms
            p = min(1.0, t / max(d, 1))

            # Absolute offsets from the position when the action first sat:
            # per-tick += used to fling the pet ~600px over one action.
            if getattr(action, "_origin_x", None) is None:
                action._origin_x = self._pet_x
                action._origin_y = self._pet_y

            if action.name == "jump":
                dy = -math.sin(p * math.pi) * 40
                self._pet_y = action._origin_y + dy

            elif action.name == "float":
                dy = -math.sin(t * math.pi / 1000) * 8
                self._pet_y = action._origin_y + dy

            elif action.name == "dash":
                facing = getattr(self, "_perimeter_facing", "right")
                dx = math.sin(p * math.pi) * 60 * (1 if facing == "right" else -1)
                self._pet_x = action._origin_x + dx

            elif action.name == "strut":
                # Walk at 60% PERIMETER speed
                self._tick_perimeter(speed_multiplier=0.6)

            elif action.name == "teleport":
                # At midpoint (opacity ≈ 0), reposition once
                if t >= 350 and not action._position_applied:
                    action._position_applied = True
                    screen = self._local_screen_rect()
                    _dx, _dy = self._pet_rect_dx, self._pet_rect_dy
                    rx = random.randint(screen.left() - _dx, max(screen.left() - _dx, screen.right() - _dx - self._pet_width + 1))
                    ry = random.randint(screen.top() - _dy, max(screen.top() - _dy, screen.bottom() - _dy - self._pet_height + 1))
                    self._pet_x = rx
                    self._pet_y = ry

    def _on_toast_requested(self, title: str, message: str):
        if self._tray_icon and self._tray_icon.isVisible():
            self._tray_icon.showMessage(
                title, message,
                QSystemTrayIcon.MessageIcon.Warning,
                5000
            )

    def _log_thought(self, thought: str, mode: str, dialogue: str) -> None:
        log_path = Path(THOUGHTS_LOG_PATH)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = (
            f"[{timestamp}] [{mode}] Thought({len(thought)}c): {thought}\n"
            f"[{timestamp}] [{mode}] Dialogue: {dialogue}\n"
        )
        MAX_LOG_BYTES = 50_000
        try:
            if log_path.exists() and log_path.stat().st_size > MAX_LOG_BYTES:
                # Binary rotation: a text-mode seek can land mid-multibyte
                # char and raise UnicodeDecodeError, dropping the reply.
                tail = log_path.read_bytes()[MAX_LOG_BYTES // 2:]
                nl = tail.find(b"\n")
                if nl != -1:
                    tail = tail[nl + 1:]
                log_path.write_bytes(tail)
        except OSError:
            pass
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(entry)

    def _get_diary_context(self, n: int = 5) -> str:
        entries = self._diary_store.get_entries()
        if not entries:
            return ""
        recent = entries[-n:]
        lines = ["## Imported History:"]
        for entry in recent:
            text = entry.get("content", "")
            lines.append(f"- [Imported History] {text}")
        return "\n".join(lines)

    def _log_data_state(self, label: str) -> None:
        mem_count = len(self._memory.get_all()) if hasattr(self, "_memory") else 0
        hist_count = self._history.count() if hasattr(self, "_history") else 0
        diary_count = len(self._diary_store.get_entries()) if hasattr(self, "_diary_store") else 0
        try:
            from src.brain_schema import DEFAULT_BRAIN
            brain_fields = sum(1 for k in self._memory.get_all() if k in DEFAULT_BRAIN)
        except Exception:
            brain_fields = 0
        pool_count = self._response_manager.remaining() if hasattr(self, "_response_manager") else 0
        logger.info(
            "[DATA] %s | memory=%d facts | history=%d entries | diary=%d entries | brain=%d fields | thought_pool=%d items",
            label, mem_count, hist_count, diary_count,
            brain_fields, pool_count,
        )

    def _add_diary_entry(self, text: str) -> None:
        self._diary_store.add_diary_entry(text, int(time.time()))
        self._refresh_rag_records()
        self._write_coalescer.mark_dirty("diary")
        logger.info("[DATA] add_diary_entry -> diary now %d entries", len(self._diary_store.get_entries()))

    def _on_typing_debounce(self) -> None:
        if not self._typing_buffer:
            return
        typing_content = self._typing_buffer.get_context() or ""
        lower = typing_content.lower()

        for keyword, responses in RISKY_KEYWORDS.items():
            kw = keyword.lower()
            if kw[-1].isalpha():
                match = re.search(r'\b' + re.escape(kw) + r'\b', lower)
            else:
                match = kw in lower
            if match:
                self._clear_bubble_queue()
                # No SHAKING PetState exists anymore (triggered actions render
                # via ActionLayer); transitioning raised AttributeError.
                item = random.choice(responses)
                self._show_bubble(item["dialogue"])
                self._action_layer.trigger(item["action"])
                self._typing_last_len = self._typing_buffer.char_count()
                return

        current_len = self._typing_buffer.char_count()
        new_chars = current_len - self._typing_last_len
        self._typing_last_len = current_len
        if new_chars >= 10 and not self._autonomous_query_pending:
            if self._current_apm > 80:
                return
            # Try pool first before hitting API
            items = self._response_manager.draw("typing_reaction")
            if items:
                self._dispatch_structured(items[0])
                self._on_output_displayed(engaged=False)
                return
            self._trigger_autonomous_query()

    def _trigger_autonomous_query(self) -> None:
        self._autonomous_query_pending = True
        apm = self._apm_worker.apm if self._apm_worker else 0
        self._dispatch_trigger(
            mode="active_chat",
            context_hint=get_active_window_title(),
            apm=apm,
            idle_seconds=self._idle_seconds,
            typing_content=self._prompt_typing(),
            is_autonomous=True,
        )

    def _on_refill_needed(self) -> None:
        from src.constants import THOUGHT_POOL_REFILL_COUNT

        # Skip refill if we are already talking to the LLM for a user query!
        if self._opencode_worker is not None and self._opencode_worker.isRunning():
            logger.info("Skipping refill because a user query is actively running.")
            self._response_manager.thought_pool.on_refill_result(None, intentional_abort=True)
            return

        # Skip refill if a refill is already actively running (with lock for thread safety)
        with self._refill_workers_lock:
            if "thought_pool" in self._refill_workers and self._refill_workers["thought_pool"].isRunning():
                logger.info("Skipping refill because a refill is already actively running.")
                self._response_manager.thought_pool.on_refill_result(None, intentional_abort=True)
                return

        # Check if we should skip refill due to recent failures
        current_time = time.time()
        if hasattr(self, "_last_refill_attempt") and hasattr(self, "_refill_failed_count"):
            time_since_last_refill = current_time - self._last_refill_attempt
            if self._refill_failed_count >= 3 and time_since_last_refill < 300:
                self._response_manager.thought_pool.on_refill_result(None, intentional_abort=True)
                logger.info("Skipping refill due to recent failures - threshold: %d, time since: %.1f seconds",
                           self._response_manager.thought_pool.refill_threshold, time_since_last_refill)
                return

        count = THOUGHT_POOL_REFILL_COUNT
        self._refill_in_progress = True
        try:
            base_prompt = self._context_manager.build_mixed_bag_prompt(count)
            window = get_active_window_title() or "unknown"
            # Single-stage refill: context included inline, no separate investigation call
            single_prompt = (
                f"Screen Context: {window}\n"
                f"APM: {self._current_apm}\n"
                f"Generate thoughts a panicked pet would have in this context.\n\n"
                f"{base_prompt}"
            )
            logger.debug("[VERIFY] single-stage refill: window=%s, APM=%d",
                         window, self._current_apm)
            worker = self._make_llm_worker(
                is_autonomous=True, session_id=None,
                prompt=single_prompt, ephemeral=True,
            )
            worker.response_ready.connect(lambda items: self._on_refill_result(items))
            worker.error_occurred.connect(lambda err: self._on_refill_error())
            with self._refill_workers_lock:
                self._refill_workers["thought_pool"] = worker
            worker.start()
            self._last_refill_attempt = current_time
        except Exception:
            logger.exception("Refill worker creation failed — aborting refill")
            self._on_refill_error()

    def _on_refill_result(self, items: list) -> None:
        logger.info("Refill result: %d items", len(items) if items else 0)
        self._refill_in_progress = False
        worker = self._refill_workers.pop("thought_pool", None)
        if worker is not None:
            if worker.isRunning():
                if not hasattr(self, '_zombie_workers'):
                    self._zombie_workers = set()
                self._zombie_workers.add(worker)
                def _cleanup_oc(w=worker):
                    if hasattr(self, '_zombie_workers'):
                        self._zombie_workers.discard(w)
                worker.finished.connect(_cleanup_oc)
                worker.finished.connect(worker.deleteLater)
            else:
                worker.deleteLater()
        if not items:
            self._response_manager.thought_pool.on_refill_result(None)
            return
        pool_items = []
        for item in items:
            if isinstance(item, dict):
                pool_items.append({
                    "type": item.get("type", "idle_thought"),
                    "dialogue": item.get("dialogue", ""),
                    "action": item.get("action", "idle"),
                    "target_x": item.get("target_x", 0),
                    "priority": item.get("priority", 3),
                })
        self._response_manager.thought_pool.on_refill_result(pool_items)

    def _on_pool_refilled(self) -> None:
        """Called when ThoughtPool has been refilled. Can trigger immediate draw if conditions met."""
        logger.debug("ThoughtPool refilled, %d items available", self._response_manager.remaining())
        # If we were waiting for refill and it's now ready, we could trigger an autonomous action
        # For now, just log; the next _master_tick will naturally draw from the pool

    def _on_refill_failed(self, _reason: str) -> None:
        """Called when ThoughtPool refill fails."""
        if getattr(self, "_refill_in_progress", False):
            self._refill_in_progress = False
        current_time = time.time()
        if hasattr(self, "_last_refill_attempt"):
            time_since_last_refill = current_time - self._last_refill_attempt
            if time_since_last_refill < 300:
                self._refill_failed_count = getattr(self, "_refill_failed_count", 0) + 1
                if self._refill_failed_count >= 3:
                    logger.info("Multiple consecutive refill failures — raising threshold")
                    self._response_manager.thought_pool.refill_threshold = min(
                        self._response_manager.thought_pool.refill_threshold + 5, 20
                    )
                    self._refill_failed_count = 0
        logger.warning("ThoughtPool refill failed, pool has %d items", self._response_manager.remaining())

    def _on_refill_error(self) -> None:
        self._refill_in_progress = False
        worker = self._refill_workers.pop("thought_pool", None)
        if worker is not None:
            if worker.isRunning():
                if not hasattr(self, '_zombie_workers'):
                    self._zombie_workers = set()
                self._zombie_workers.add(worker)
                def _cleanup_oc(w=worker):
                    if hasattr(self, '_zombie_workers'):
                        self._zombie_workers.discard(w)
                worker.finished.connect(_cleanup_oc)
                worker.finished.connect(worker.deleteLater)
            else:
                worker.deleteLater()
        self._response_manager.thought_pool.on_refill_result(None)
        
        # Enhanced error recovery for refill failures
        current_time = time.time()
        if hasattr(self, "_last_refill_attempt"):
            time_since_last_refill = current_time - self._last_refill_attempt
            if time_since_last_refill < 300:  # Less than 5 minutes since last attempt
                self._refill_failed_count = getattr(self, "_refill_failed_count", 0) + 1
                
                # If multiple consecutive failures, reduce refill frequency
                if self._refill_failed_count >= 3:
                    logger.info("Multiple consecutive refill failures - reducing refill frequency")
                    self._response_manager.thought_pool.refill_threshold = min(
                        self._response_manager.thought_pool.refill_threshold + 5, 20
                    )
                    # Reset counter after reducing threshold
                    self._refill_failed_count = 0

    def _on_session_created(self, session_id: str) -> None:
        # Removed: strands/session handling
        pass

    def _on_session_turn_completed(self, session_state, user_prompt: str, response_text: str) -> None:
        # COMPLETELY REMOVED: strands/session handling
        pass


    def _on_brain_update(self, update: dict) -> None:
        from src.brain_schema import apply_brain_update
        applied = apply_brain_update(update)
        if not applied:
            logger.debug("_on_brain_update: nothing to apply (all locked or invalid)")
            return
        logger.info("[DATA] brain_update applied %d field(s): %s", len(applied), list(applied.keys()))
        for key, value in applied.items():
            if isinstance(value, list):
                val_str = "; ".join(str(v) for v in value)
            else:
                val_str = str(value)
            self._memory.remember(key, val_str)
        self._refresh_rag_records()
        if "intel_archive" in applied:
            current = self._memory.recall("intel_archive")
            if current:
                entries = current.split("; ")
                if len(entries) > 10:
                    self._memory.remember("intel_archive", "; ".join(entries[-10:]))

    def _install_crash_recovery_hook(self) -> None:
        """Patch sys.excepthook to flush pending writes on a main-thread crash.

        Defensive only — exceptions raised in Qt slots already call the hook.
        Errors are logged but never raised, so the hook never masks the
        original exception.
        """
        existing = sys.excepthook

        def _hook(exc_type, exc_value, exc_tb) -> None:
            try:
                self._write_coalescer.flush()
            except Exception as e:
                logger.warning("crash-recovery flush failed (ignored): %s", e)
            try:
                self._close_opencode_session()
            except Exception as e:
                logger.warning("crash-recovery session close failed (ignored): %s", e)
            existing(exc_type, exc_value, exc_tb)

        sys.excepthook = _hook

    def _close_opencode_session(self) -> None:
        manager = getattr(self, "_interactive_session_manager", None)
        if manager is not None:
            manager.close()
        if not self._opencode_session_id:
            return
        import requests as _req
        from src.config import load_config, DEFAULT_SERVER_URL
        
        cfg = load_config(validate=False)
        opencode_server_url = cfg.get("llm", {}).get("server_url") or DEFAULT_SERVER_URL
        
        try:
            from src.opencode_serve_manager import server_auth_headers
            _req.delete(
                f"{opencode_server_url}/api/session/{self._opencode_session_id}",
                headers=server_auth_headers(),
                timeout=5,
            )
            logger.info("Opencode API session closed: %s", self._opencode_session_id)
        except Exception as e:
            logger.warning("Opencode API session close failed (ignored): %s", e)
        self._opencode_session_id = None
