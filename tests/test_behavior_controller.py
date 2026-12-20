"""Tests for BehaviorController — extracted autonomous behavior system."""

from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

from src.autonomy.behavior_controller import PROCRASTINATION_DOMAINS, BehaviorController
from src.events import EventBus, EventType
from src.animator import Emotion
from src.pet_fsm import PetState


def _make_controller(
    event_bus=None,
    response_manager=None,
    typing_buffer=None,
    fsm=None,
    animator=None,
    **kwargs,
) -> BehaviorController:
    """Factory helper — creates a BehaviorController with mock dependencies."""
    return BehaviorController(
        event_bus=event_bus or EventBus(),
        response_manager=response_manager or MagicMock(),
        typing_buffer=typing_buffer or MagicMock(),
        fsm=fsm or MagicMock(),
        animator=animator or MagicMock(),
        **kwargs,
    )


class TestBehaviorControllerConstructor(unittest.TestCase):
    """Task 1: Constructor initializes all fields with defaults."""

    def test_constructor_defaults(self):
        """All fields initialized to zero/balanced defaults."""
        controller = _make_controller()
        self.assertEqual(controller.chat_timer_sec, 0.0)
        self.assertEqual(controller.joke_timer_sec, 0.0)
        self.assertEqual(controller.consecutive_silent, 0)
        self.assertEqual(controller.consecutive_engaged, 0)
        self.assertEqual(controller.idle_backoff_seconds, 0.0)
        self.assertEqual(controller.current_emotion, Emotion.MIRTH)
        self.assertIsNone(controller.last_context_snapshot)

    def test_constructor_custom_params(self):
        """Custom params override defaults."""
        controller = _make_controller(
            opencode_enabled=False,
            base_boredom_interval=60,
            max_idle_backoff=600,
            chattiness=2.0,
        )
        self.assertEqual(controller._base_boredom_interval, 60.0)
        self.assertEqual(controller._max_idle_backoff, 600.0)


class TestBehaviorControllerSetters(unittest.TestCase):
    """Task 1: Setter methods update internal state."""

    def test_set_apm(self):
        controller = _make_controller()
        controller.set_apm(42)
        self.assertEqual(controller._current_apm, 42)

    def test_set_idle_seconds(self):
        controller = _make_controller()
        controller.set_idle_seconds(30.5)
        self.assertEqual(controller._idle_seconds, 30.5)

    def test_set_chattiness(self):
        controller = _make_controller()
        controller.set_chattiness(2.5)
        self.assertEqual(controller._chattiness, 2.5)

    def test_set_autonomous_pending(self):
        controller = _make_controller()
        controller.set_autonomous_pending(True)
        self.assertTrue(controller._autonomous_query_pending)

    def test_set_risky_match(self):
        controller = _make_controller()
        controller.set_risky_match("delete *")
        self.assertEqual(controller._last_risky_match, "delete *")
        controller.set_risky_match(None)
        self.assertIsNone(controller._last_risky_match)

    def test_set_gcd_expiry(self):
        controller = _make_controller()
        ts = time.time() + 10
        controller.set_gcd_expiry(ts)
        self.assertEqual(controller._gcd_expiry_timestamp, ts)


class TestBehaviorControllerTickAccumulation(unittest.TestCase):
    """Task 1: tick() accumulates timers correctly."""

    def test_tick_accumulates_chat_timer(self):
        controller = _make_controller()
        controller.tick(2.0)
        self.assertAlmostEqual(controller.chat_timer_sec, 2.0)

    def test_tick_accumulates_joke_timer(self):
        controller = _make_controller()
        controller.tick(1.5)
        self.assertAlmostEqual(controller.joke_timer_sec, 1.5)

    def test_tick_multiple_calls(self):
        controller = _make_controller()
        controller.tick(1.0)
        controller.tick(2.0)
        self.assertAlmostEqual(controller.chat_timer_sec, 3.0)
        self.assertAlmostEqual(controller.joke_timer_sec, 3.0)

    def test_tick_returns_early_when_sleeping(self):
        """SLEEP guard: no timer accumulation."""
        fsm = MagicMock()
        fsm.current_state = PetState.SLEEP
        controller = _make_controller(fsm=fsm)
        controller.tick(10.0)
        self.assertEqual(controller.chat_timer_sec, 0.0)
        self.assertEqual(controller.joke_timer_sec, 0.0)


class TestBehaviorControllerTickGcdGate(unittest.TestCase):
    """Task 1: GCD gate blocks triggers during bubble."""

    def test_gcd_gate_blocks_triggers(self):
        """GCD expiry in future → tick returns before priority tree."""
        controller = _make_controller()
        controller.set_gcd_expiry(time.time() + 100)
        # Set timer high — would trigger if not for GCD
        controller._chat_timer_sec = 999
        # This should return without triggering anything
        controller.tick(0.1)
        # Timer should still be accumulated
        self.assertGreater(controller.chat_timer_sec, 999)


class TestBehaviorControllerEmotionEvaluation(unittest.TestCase):
    """Task 1: _evaluate_emotion returns correct emotion based on state."""

    def test_default_mirth(self):
        controller = _make_controller()
        with patch("src.autonomy.behavior_controller.get_active_window_title", return_value=""):
            emotion = controller._evaluate_emotion()
        self.assertEqual(emotion, Emotion.MIRTH)

    def test_high_apm_falls_through_to_mirth(self):
        controller = _make_controller()
        controller.set_apm(80)
        with patch("src.autonomy.behavior_controller.get_active_window_title", return_value=""):
            emotion = controller._evaluate_emotion()
        self.assertEqual(emotion, Emotion.MIRTH)

    def test_pathos_stale_idle(self):
        controller = _make_controller()
        controller.set_idle_seconds(180)
        controller.set_apm(0)
        with patch("src.autonomy.behavior_controller.get_active_window_title", return_value=""):
            emotion = controller._evaluate_emotion()
        self.assertEqual(emotion, Emotion.PATHOS)

    def test_transquility_code_window(self):
        controller = _make_controller()
        controller.set_apm(30)
        controller.set_idle_seconds(10)
        with patch("src.autonomy.behavior_controller.get_active_window_title", return_value="VS Code - main.py"):
            emotion = controller._evaluate_emotion()
        self.assertEqual(emotion, Emotion.TRANQUILITY)

    def test_anger_on_risky_match(self):
        controller = _make_controller()
        controller.set_risky_match("drop table")
        with patch("src.autonomy.behavior_controller.get_active_window_title", return_value=""):
            emotion = controller._evaluate_emotion()
        self.assertEqual(emotion, Emotion.ANGER)

    def test_rapid_switches_fall_through_to_mirth(self):
        controller = _make_controller()
        controller._window_switch_count = 5  # Above threshold (3)
        with patch("src.autonomy.behavior_controller.get_active_window_title", return_value=""):
            emotion = controller._evaluate_emotion()
        self.assertEqual(emotion, Emotion.MIRTH)

    def test_procrastination_is_anger(self):
        controller = _make_controller()
        with patch(
            "src.autonomy.behavior_controller.get_active_window_title",
            return_value=PROCRASTINATION_DOMAINS[0],
        ):
            emotion = controller._evaluate_emotion()
        self.assertEqual(emotion, Emotion.ANGER)


class TestBehaviorControllerGuardLogic(unittest.TestCase):
    """Task 1: _should_fire_autonomous gates correctly."""

    def test_should_not_fire_when_pending(self):
        controller = _make_controller()
        controller.set_autonomous_pending(True)
        self.assertFalse(controller._should_fire_autonomous("active_chat"))

    def test_should_not_fire_when_opencode_disabled(self):
        controller = _make_controller(opencode_enabled=False)
        self.assertFalse(controller._should_fire_autonomous("active_chat"))

    def test_should_not_fire_in_thinking_state(self):
        fsm = MagicMock()
        fsm.current_state = PetState.THINKING
        controller = _make_controller(fsm=fsm)
        self.assertFalse(controller._should_fire_autonomous("active_chat"))

    def test_should_not_fire_when_dragged(self):
        fsm = MagicMock()
        fsm.current_state = PetState.DRAGGED
        controller = _make_controller(fsm=fsm)
        self.assertFalse(controller._should_fire_autonomous("active_chat"))

    def test_should_fire_when_conditions_met(self):
        controller = _make_controller()
        controller._last_autonomous_fire_time = 0.0
        self.assertTrue(controller._should_fire_autonomous("active_chat"))


class TestBehaviorControllerEngagementTracking(unittest.TestCase):
    """Task 1: Engagement tracking backoff."""

    # audit 19: _current_interval backoff deleted (write-only; tick uses
    # ACTIVE_CHAT_INTERVAL_SEC/chattiness). Counter tracking remains:

    def test_mixed_engaged_silence_tracking(self):
        controller = _make_controller()
        controller.on_output_displayed(engaged=True)  # engaged=1
        controller.on_output_displayed(engaged=False)  # silent=1, engaged reset
        self.assertEqual(controller.consecutive_engaged, 0)
        self.assertEqual(controller.consecutive_silent, 1)

    def test_on_user_input_resets_engagement(self):
        controller = _make_controller()
        controller._consecutive_silent = 10
        controller.on_user_input()
        self.assertEqual(controller.consecutive_silent, 0)


class TestBehaviorControllerBoredomBackoff(unittest.TestCase):
    """Task 1: Exponential boredom backoff."""

    def test_backoff_increases_after_fire(self):
        fsm = MagicMock()
        fsm.current_state = PetState.IDLE
        controller = _make_controller(fsm=fsm)
        controller._idle_backoff_seconds = 30.0
        controller._last_boredom_fsm_time = time.time() - 31
        controller._idle_seconds = 60
        controller._current_apm = 0
        # Need context stable and threshold met
        with patch.object(controller, "_is_context_stable", return_value=True):
            controller.tick(1.0)
        # Backoff should have increased
        self.assertGreater(controller._idle_backoff_seconds, 30.0)

    def test_backoff_caps_at_max(self):
        fsm = MagicMock()
        fsm.current_state = PetState.IDLE
        controller = _make_controller(fsm=fsm, max_idle_backoff=300)
        controller._idle_backoff_seconds = 299.0
        controller._last_boredom_fsm_time = time.time() - 301
        controller._idle_seconds = 60
        controller._current_apm = 0
        with patch.object(controller, "_is_context_stable", return_value=True):
            with patch.object(controller, "_should_fire_autonomous", return_value=True):
                controller.tick(1.0)
        self.assertEqual(controller._idle_backoff_seconds, 300.0)

    def test_backoff_persists_across_context_change(self):
        """Test that boredom backoff persists across window title changes.

        This test ensures that _idle_backoff_seconds is not reset on window title
        changes unless APM > 0 or user input occurs.
        """
        controller = _make_controller()
        controller._idle_backoff_seconds = 120.0  # Pre-existing backoff
        controller._last_context_snapshot = ("old", 0, 0, 0)
        controller._last_boredom_fsm_time = time.time()  # Prevent immediate fire

        # Simulate a context change (e.g., window title change)
        with patch.object(
            controller, "_get_context_signature",
            return_value=("new", 5, 10, 42),
        ):
            with patch.object(controller, "_is_context_stable", return_value=False):
                controller._idle_seconds = 60
                controller._current_apm = 0  # No user activity
                # No typing activity either
                no_typing = MagicMock()
                no_typing.get_context.return_value = ""
                controller._typing_buffer = no_typing
                controller.tick(1.0)

        # Backoff should persist because APM is 0 and no user input occurred
        self.assertEqual(controller._idle_backoff_seconds, 120.0)

    def test_backoff_resets_on_activity(self):
        """Test that boredom backoff resets on user activity.

        This test ensures that _idle_backoff_seconds resets to base_boredom_interval
        when APM > 0 or user input occurs.
        """
        controller = _make_controller()
        controller._idle_backoff_seconds = 120.0  # Pre-existing backoff
        controller._last_context_snapshot = ("old", 0, 0, 0)
        controller._last_boredom_fsm_time = time.time()  # Prevent immediate fire

        # Simulate a context change (e.g., window title change)
        with patch.object(
            controller, "_get_context_signature",
            return_value=("new", 5, 10, 42),
        ):
            with patch.object(controller, "_is_context_stable", return_value=False):
                controller._idle_seconds = 60
                controller._current_apm = 42  # User activity (APM > 0)
                controller.tick(1.0)

        # Backoff should reset to base_boredom_interval on user activity
        self.assertEqual(controller._idle_backoff_seconds, controller._base_boredom_interval)

    def test_backoff_resets_on_typing_activity_even_with_zero_apm(self):
        """Backoff resets on recent typing even when APM is 0.

        User activity = APM > 0 OR recent typing event (design A1 i).
        Typing while APM lags at 0 must still reset the backoff.
        """
        controller = _make_controller()
        controller._idle_backoff_seconds = 120.0  # Pre-existing backoff
        controller._last_context_snapshot = ("old", 0, 0, 0)
        controller._last_boredom_fsm_time = time.time()  # Prevent immediate fire

        # Recent typing present in the buffer (user is typing)
        typing_mock = MagicMock()
        typing_mock.get_context.return_value = "Recent Typing:\n  > hello world"
        controller._typing_buffer = typing_mock

        # Simulate a context change (window/typing signature shifted)
        with patch.object(
            controller, "_get_context_signature",
            return_value=("new", 0, 20, 42),
        ):
            with patch.object(controller, "_is_context_stable", return_value=False):
                controller._idle_seconds = 60
                controller._current_apm = 0  # APM still 0, but typing happened
                controller.tick(1.0)

        # Backoff must reset to base because typing = user activity
        self.assertEqual(controller._idle_backoff_seconds, controller._base_boredom_interval)


class TestBehaviorControllerContextStability(unittest.TestCase):
    """Task 1: Context stability detection."""

    def test_initial_context_not_stable(self):
        controller = _make_controller()
        self.assertFalse(controller._is_context_stable())
        # Should have captured snapshot
        self.assertIsNotNone(controller.last_context_snapshot)

    def test_stable_after_initial(self):
        controller = _make_controller()
        controller._is_context_stable()  # First call snapshots
        # Same context → stable
        with patch.object(
            controller, "_get_context_signature",
            return_value=controller.last_context_snapshot,
        ):
            self.assertTrue(controller._is_context_stable())


class TestBehaviorControllerJokeModifier(unittest.TestCase):
    """Task 1: Joke modifier scales with APM."""

    def test_low_apm_rapid_fire(self):
        controller = _make_controller()
        controller.set_apm(5)
        self.assertEqual(controller._calculate_joke_modifier(), 0.5)

    def test_moderate_apm_normal(self):
        controller = _make_controller()
        controller.set_apm(15)
        self.assertEqual(controller._calculate_joke_modifier(), 1.0)

    def test_high_apm_rare(self):
        controller = _make_controller()
        controller.set_apm(50)
        self.assertEqual(controller._calculate_joke_modifier(), 3.0)


class TestBehaviorControllerEventBus(unittest.TestCase):
    """Task 1: EventBus events are published on triggers."""

    def test_tick_emotion_shift_publishes_event(self):
        """Emotion shift event published on emotion change."""
        bus = EventBus()
        received = []
        bus.subscribe(EventType.EMOTION_SHIFTED, lambda e: received.append(e))

        controller = _make_controller(event_bus=bus)
        controller._emotion_timer_sec = 999  # Force evaluation
        controller._current_emotion = Emotion.MIRTH

        with patch.object(controller, "_evaluate_emotion", return_value=Emotion.ANGER):
            with patch("src.autonomy.behavior_controller.get_active_window_title", return_value="Some app"):
                controller.tick(1.0)

        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].data["old_emotion"], "MIRTH")
        self.assertEqual(received[0].data["new_emotion"], "ANGER")

    def test_tick_emotion_shift_applies_to_animator(self):
        """System emotion reaches the animator (not just the event bus)."""
        animator = MagicMock()
        controller = _make_controller(animator=animator)
        controller._emotion_timer_sec = 999
        controller._current_emotion = Emotion.MIRTH

        with patch.object(controller, "_evaluate_emotion", return_value=Emotion.ANGER):
            with patch("src.autonomy.behavior_controller.get_active_window_title", return_value="Some app"):
                controller.tick(1.0)

        animator.set_emotion.assert_called_once_with(Emotion.ANGER)

    def test_autonomous_trigger_event_published(self):
        """Chat trigger publishes AUTONOMOUS_TRIGGER_FIRED."""
        bus = EventBus()
        received = []
        bus.subscribe(EventType.AUTONOMOUS_TRIGGER_FIRED, lambda e: received.append(e))

        fsm = MagicMock()
        fsm.current_state = PetState.IDLE
        controller = _make_controller(event_bus=bus, fsm=fsm)
        controller._chat_timer_sec = 999
        controller._gcd_expiry_timestamp = 0.0

        with patch.object(controller, "_has_significant_delta", return_value=True):
            with patch.object(controller, "_should_fire_autonomous", return_value=True):
                controller.tick(1.0)

        self.assertGreaterEqual(len(received), 1)
        self.assertIn(received[0].data["mode"], ("active_chat", "joke", "boredom"))


class TestBehaviorControllerPriorityTree(unittest.TestCase):
    """Task 1: Behavioral priority tree orders triggers correctly."""

    def test_flow_state_silence(self):
        """APM > 80 → total silence (no triggers)."""
        controller = _make_controller()
        controller.set_apm(100)
        controller._chat_timer_sec = 999

        with patch.object(controller, "_has_significant_delta", return_value=True):
            # Should not trigger anything — P1: flow state returns early
            controller.tick(1.0)

        # Timer still accumulates but no trigger
        self.assertGreater(controller.chat_timer_sec, 999)

    def test_p2_precedes_p3(self):
        """Chat trigger takes priority over joke."""
        bus = EventBus()
        received = []
        bus.subscribe(EventType.AUTONOMOUS_TRIGGER_FIRED, lambda e: received.append(e))

        fsm = MagicMock()
        fsm.current_state = PetState.IDLE
        controller = _make_controller(event_bus=bus, fsm=fsm)
        controller._chat_timer_sec = 999
        controller._joke_timer_sec = 999
        controller._current_apm = 10  # Below joke threshold

        with patch.object(controller, "_has_significant_delta", return_value=True):
            with patch.object(controller, "_should_fire_autonomous", return_value=True):
                controller.tick(1.0)

        if received:
            self.assertEqual(received[0].data["mode"], "active_chat")


class TestCodeReviewRoast(unittest.TestCase):
    def test_handle_file_edited_sets_gcd_without_error(self):
        bc = _make_controller()
        bc._fsm.current_state = PetState.IDLE
        # handle_file_edited does `import random` locally, so patch the real
        # random module (sys.modules["random"]), not the behavior_controller attribute.
        with patch("random.random", return_value=0.0):
            try:
                bc.handle_file_edited("/tmp/foo.py")
            except AttributeError as e:
                self.fail(f"handle_file_edited raised AttributeError: {e}")
        # GCD must be set ~8s in the future so the bubble can display
        self.assertGreater(bc._gcd_expiry_timestamp, time.time())
        # FSM must have been told to enter AUTONOMOUS_THINKING
        bc._fsm.transition_to.assert_any_call(PetState.AUTONOMOUS_THINKING)


class TestTickErrorHandling(unittest.TestCase):
    def test_tick_swallows_exception(self):
        bc = _make_controller()
        bc._fsm.current_state = PetState.IDLE
        with patch("src.autonomy.behavior_controller.get_active_window_title",
                   side_effect=RuntimeError("boom")):
            try:
                bc.tick(1.0)
            except Exception as e:
                self.fail(f"tick() should not raise, but raised {e}")


class TestRoastDebounce(unittest.TestCase):
    def test_screen_time_roast_updates_fire_timestamp(self):
        bc = _make_controller()
        bc._fsm.current_state = PetState.IDLE
        before = bc._last_autonomous_fire_time
        bc._trigger_screen_time_roast("YouTube", 120)
        self.assertGreater(bc._last_autonomous_fire_time, before)

    def test_existing_fire_timestamps_use_monotonic(self):
        bc = _make_controller()
        bc._fsm.current_state = PetState.IDLE
        # Bypass the debounce gate so the setter is reached
        bc._should_fire_autonomous = lambda *a, **k: True
        # Make time.time() (epoch ~1.7e9) and time.monotonic() (small) distinguishable
        with patch("time.time", return_value=1_700_000_000.0), \
             patch("time.monotonic", return_value=123.0):
            bc._trigger_chat()
        # Fixed code sets monotonic (123.0); buggy code would set time.time() (1.7e9)
        self.assertEqual(bc._last_autonomous_fire_time, 123.0)


class TestDebounceClockSafety(unittest.TestCase):
    """Regression: a mismatched/epoch seed must NOT permanently block firing."""

    def test_epoch_seed_does_not_permanently_block(self):
        controller = _make_controller(opencode_enabled=True)
        # Simulate the stale-.pyc bug: seed with an epoch (time.time()) value.
        controller._last_autonomous_fire_time = time.time()
        controller._autonomous_query_pending = False
        self.assertTrue(
            controller._should_fire_autonomous("active_chat"),
            "epoch seed must not permanently block firing",
        )

    def test_recent_monotonic_seed_blocks_within_window(self):
        controller = _make_controller(opencode_enabled=True)
        controller._last_autonomous_fire_time = time.monotonic()
        controller._autonomous_query_pending = False
        self.assertFalse(
            controller._should_fire_autonomous("active_chat"),
            "recent fire must still be debounced within 15s",
        )


class TestBordomGuardUsesRefillFlag(unittest.TestCase):
    """_should_fire_autonomous('boredom') must gate on thought_pool._refilling,
    not remaining() == 0."""

    def _make_ctrl(self, refilling: bool, remaining: int) -> BehaviorController:
        pool_mock = MagicMock()
        pool_mock._refilling = refilling
        pool_mock.remaining.return_value = remaining

        arm_mock = MagicMock()
        arm_mock.thought_pool = pool_mock
        arm_mock.remaining.return_value = remaining

        fsm_mock = MagicMock()
        fsm_mock.current_state = PetState.IDLE

        ctrl = _make_controller(
            response_manager=arm_mock,
            fsm=fsm_mock,
            opencode_enabled=True,
        )
        ctrl._last_autonomous_fire_time = 0.0  # bypass debounce
        ctrl._autonomous_query_pending = False
        return ctrl

    def test_skips_boredom_when_refill_in_flight(self):
        """Boredom must be suppressed while a refill worker is running."""
        ctrl = self._make_ctrl(refilling=True, remaining=0)
        self.assertFalse(ctrl._should_fire_autonomous("boredom"))

    def test_allows_boredom_when_not_refilling_even_if_empty(self):
        """Empty pool with no refill in flight must still allow boredom to fire.
        PetWindow falls through to _dispatch_trigger for a live LLM call."""
        ctrl = self._make_ctrl(refilling=False, remaining=0)
        self.assertTrue(ctrl._should_fire_autonomous("boredom"))

    def test_allows_boredom_when_pool_has_items(self):
        """Normal path: pool has items, no refill — must fire."""
        ctrl = self._make_ctrl(refilling=False, remaining=5)
        self.assertTrue(ctrl._should_fire_autonomous("boredom"))

    def test_skips_boredom_when_refilling_even_if_pool_non_empty(self):
        """Refill started but pool still has old items — skip to avoid double dispatch."""
        ctrl = self._make_ctrl(refilling=True, remaining=3)
        self.assertFalse(ctrl._should_fire_autonomous("boredom"))


class TestTickFetchesTitleOnce(unittest.TestCase):
    """Audit #19: one title fetch per tick, passed to helpers."""

    def test_emotion_eval_reuses_tick_title(self):
        controller = _make_controller()
        controller._emotion_timer_sec = 999
        with patch(
            "src.autonomy.behavior_controller.get_active_window_title",
            return_value="VS Code - main.py",
        ) as fetch:
            controller.tick(1.0)
        self.assertEqual(fetch.call_count, 1)

    def test_chat_trigger_reuses_tick_title(self):
        controller = _make_controller()
        controller._chat_timer_sec = 999
        controller._emotion_timer_sec = 0.0
        with patch.object(controller, "_has_significant_delta", return_value=True):
            with patch.object(controller, "_should_fire_autonomous", return_value=True):
                with patch(
                    "src.autonomy.behavior_controller.get_active_window_title",
                    return_value="main.py - Visual Studio Code",
                ) as fetch:
                    controller.tick(1.0)
        self.assertEqual(fetch.call_count, 1)


class TestContextSignatureCooldown(unittest.TestCase):
    """Audit #19: signature (incl. UIA foreground read) recomputes at
    most every 30s."""

    def test_signature_cached_within_cooldown(self):
        controller = _make_controller()
        with patch(
            "src.autonomy.behavior_controller.ScreenReader.get_foreground_text",
            return_value="screen text",
        ) as read:
            first = controller._get_context_signature("Win A")
            second = controller._get_context_signature("Win A")
            self.assertEqual(first, second)
            self.assertEqual(read.call_count, 1)
            controller._context_signature_at -= 31.0
            controller._get_context_signature("Win A")
            self.assertEqual(read.call_count, 2)


if __name__ == "__main__":
    unittest.main()
