"""Tests for TypingBuffer.

TypingBuffer captures global keystrokes via pynput and maintains
a rolling buffer of the most recent typing.

Note: text_updated is now emitted by the 50ms debounce timer on timeout,
not immediately on each keystroke. Tests that check emission counts must
wait for the timer or use processEvents + timer interval.
"""
import pytest
from collections import deque
from pynput.keyboard import Key, KeyCode
from PyQt6.QtCore import QEventLoop, QTimer


def _make_buffer():
    from src.system.typing_buffer import TypingBuffer
    return TypingBuffer()


def _flush_events(qapp, buf, expected: int, deadline_ms: float = 2000.0):
    """Pump a bounded nested loop until `buf.text_updated` has fired `expected`
    times (or the deadline).

    Waiting on the actual signal is deterministic: a fixed 100ms stop window
    could lose to a load-delayed 50ms debounce timer under full-suite load,
    which flaked the emission-count asserts. A nested exec() is still required
    (manual processEvents() loops do not reliably wake due timers — Qt posts
    timer wakeups to a running QEventLoop).
    """
    loop = QEventLoop()
    count = [0]

    def _on_signal():
        count[0] += 1
        if count[0] >= expected:
            loop.quit()

    buf.text_updated.connect(_on_signal)
    stopper = QTimer()
    stopper.setSingleShot(True)
    stopper.timeout.connect(loop.quit)
    stopper.start(int(deadline_ms))
    loop.exec()
    stopper.timeout.disconnect()
    buf.text_updated.disconnect(_on_signal)


class TestTypingBuffer:

    def test_constructor_creates_deque_with_maxlen_500(self, qapp):
        buf = _make_buffer()
        assert isinstance(buf._buffer, deque)
        assert buf._buffer.maxlen == 500

    def test_printable_char_appends_and_debounce_emits(self, qapp):
        buf = _make_buffer()
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        buf._on_press(KeyCode.from_char('a'))
        buf._on_press(KeyCode.from_char('b'))
        buf._on_press(KeyCode.from_char('c'))
        assert list(buf._buffer) == ['a', 'b', 'c']
        # No instant emissions — debounce timer hasn't fired yet
        assert len(emitted) == 0
        # After timer fires, exactly 1 emission for the burst
        _flush_events(qapp, buf, 1)
        assert len(emitted) == 1

    def test_backspace_pops_last_char_and_emits_signal(self, qapp):
        buf = _make_buffer()
        buf._buffer.append('a')
        buf._buffer.append('b')
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        buf._on_press(Key.backspace)
        assert list(buf._buffer) == ['a']
        _flush_events(qapp, buf, 1)
        assert len(emitted) == 1

    def test_backspace_on_empty_does_not_error(self, qapp):
        buf = _make_buffer()
        buf._on_press(Key.backspace)
        assert list(buf._buffer) == []

    def test_enter_appends_newline_and_debounce_emits(self, qapp):
        buf = _make_buffer()
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        buf._on_press(KeyCode.from_char('a'))
        buf._on_press(Key.enter)
        buf._on_press(KeyCode.from_char('b'))
        assert list(buf._buffer) == ['a', '\n', 'b']
        _flush_events(qapp, buf, 1)
        # All three keys coalesce into one burst emission
        assert len(emitted) == 1

    def test_tab_appends_tab_character_and_debounce_emits(self, qapp):
        buf = _make_buffer()
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        buf._on_press(Key.tab)
        assert list(buf._buffer) == ['\t']
        _flush_events(qapp, buf, 1)
        assert len(emitted) == 1

    def test_space_appends_space_and_debounce_emits(self, qapp):
        buf = _make_buffer()
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        buf._on_press(KeyCode.from_char('a'))
        buf._on_press(Key.space)
        buf._on_press(KeyCode.from_char('b'))
        assert list(buf._buffer) == ['a', ' ', 'b']
        _flush_events(qapp, buf, 1)
        # Burst of 3 keys → 1 emission
        assert len(emitted) == 1

    def test_modifier_keys_ignored_and_no_signal(self, qapp):
        buf = _make_buffer()
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        for key in (Key.ctrl, Key.alt, Key.shift, Key.cmd):
            buf._on_press(key)
        assert list(buf._buffer) == []
        assert len(emitted) == 0

    def test_caps_lock_ignored_and_no_signal(self, qapp):
        buf = _make_buffer()
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        buf._on_press(Key.caps_lock)
        assert list(buf._buffer) == []
        assert len(emitted) == 0

    def test_other_special_keys_ignored_and_no_signal(self, qapp):
        buf = _make_buffer()
        emitted = []
        buf.text_updated.connect(lambda: emitted.append(None))
        for key in (Key.esc, Key.f1, Key.up, Key.page_up, Key.home):
            buf._on_press(key)
        assert list(buf._buffer) == []
        assert len(emitted) == 0

    def test_get_context_returns_formatted_text(self, qapp):
        buf = _make_buffer()
        buf._on_press(KeyCode.from_char('h'))
        buf._on_press(KeyCode.from_char('i'))
        result = buf.get_context()
        assert result == "Recent Typing:\n  > hi"

    def test_get_context_returns_empty_string(self, qapp):
        buf = _make_buffer()
        result = buf.get_context()
        assert result == ""

    def test_buffer_caps_at_500(self, qapp):
        buf = _make_buffer()
        for _ in range(510):
            buf._on_press(KeyCode.from_char('x'))
        assert len(buf._buffer) == 500

    def test_buffer_cleared_on_foreground_switch(self, qapp):
        from src.system.typing_buffer import TypingBuffer
        hwnd = [111]
        buf = TypingBuffer(foreground_hwnd_provider=lambda: hwnd[0])
        buf._on_press(KeyCode.from_char('a'))
        buf._on_press(KeyCode.from_char('b'))
        assert list(buf._buffer) == ['a', 'b']
        hwnd[0] = 222
        buf._on_press(KeyCode.from_char('c'))
        assert list(buf._buffer) == ['c']
        buf._on_press(KeyCode.from_char('d'))
        assert list(buf._buffer) == ['c', 'd']

    def test_get_context_clears_on_window_switch_without_keypress(self, qapp):
        """Sampling via get_context() after a switch (no keystroke yet in the
        new window) must not leak the previous window's buffer."""
        from src.system.typing_buffer import TypingBuffer
        hwnd = [111]
        buf = TypingBuffer(foreground_hwnd_provider=lambda: hwnd[0])
        buf._on_press(KeyCode.from_char('a'))
        buf._on_press(KeyCode.from_char('b'))
        assert buf.get_context() == "Recent Typing:\n  > ab"  # same window
        hwnd[0] = 222
        assert buf.get_context() == ""

    def test_get_context_unknown_hwnd_leaves_buffer(self, qapp):
        """Fail-open: hwnd 0 / provider exception leaves buffer untouched,
        matching the _on_press path."""
        from src.system.typing_buffer import TypingBuffer
        hwnd = [111]
        buf = TypingBuffer(foreground_hwnd_provider=lambda: hwnd[0])
        buf._on_press(KeyCode.from_char('x'))
        hwnd[0] = 0
        assert buf.get_context() == "Recent Typing:\n  > x"
        def _boom():
            raise RuntimeError("nope")
        buf._foreground_hwnd_provider = _boom
        assert buf.get_context() == "Recent Typing:\n  > x"

    def test_get_context_truncates(self, qapp):
        buf = _make_buffer()
        for _ in range(100):
            buf._on_press(KeyCode.from_char('x'))
        ctx = buf.get_context(max_chars=10)
        assert ctx.count("x") == 10
        assert "Recent Typing:" in ctx
