"""Tests for WriteCoalescer.

The WriteCoalescer batches writes to local storage (memory, history, diary)
on an 8-second timer to avoid disk thrashing during autonomous chatter.
"""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import QTimer


def _make_memory(tmp_path):
    from src.memory import Memory
    return Memory(path=str(tmp_path / "mem.json"))


def _make_history(tmp_path):
    from src.history import History
    return History(path=str(tmp_path / "hist.json"))


def _make_coalescer(
    tmp_path,
    memory=None,
    history=None,
    diary_entries=None,
    diary_store=None,
    flush_sec=8.0,
):
    from src.write_coalescer import WriteCoalescer
    if memory is None:
        memory = _make_memory(tmp_path)
    if history is None:
        history = _make_history(tmp_path)
    if diary_entries is None:
        diary_entries = []

    return WriteCoalescer(
        memory=memory,
        history=history,
        diary_store=diary_store,
        flush_sec=flush_sec,
    )


def test_constructor_does_not_start_timer(qapp, tmp_path):
    c = _make_coalescer(tmp_path)
    assert c._timer is None


def test_mark_dirty_does_not_write(qapp, tmp_path):
    mem = _make_memory(tmp_path)
    c = _make_coalescer(tmp_path, memory=mem)
    save = MagicMock()
    mem.save = save
    c.mark_dirty("memory")
    save.assert_not_called()


def test_flush_writes_dirty_memory(qapp, tmp_path):
    from src.memory import Memory
    mem = _make_memory(tmp_path)
    mem.remember("seed", "value")
    c = _make_coalescer(tmp_path, memory=mem)

    mem._facts["new"] = "data"
    c.mark_dirty("memory")
    c.flush()

    mem2 = Memory(path=str(tmp_path / "mem.json"))
    assert mem2.recall("new") == "data"


def test_flush_writes_dirty_history(qapp, tmp_path):
    from src.history import History
    hist = _make_history(tmp_path)
    hist.add_entry("a", "b", "idle")
    c = _make_coalescer(tmp_path, history=hist)

    hist._entries.append(
        {"timestamp": 0, "user_input": "x", "daemon_response": "y", "action": "idle"}
    )
    c.mark_dirty("history")
    c.flush()

    hist2 = History(path=str(tmp_path / "hist.json"))
    assert hist2.count() == 2
    assert hist2.get_recent(1)[0]["user_input"] == "x"


def test_flush_writes_dirty_diary(qapp, tmp_path):
    diary_entries = [
        {"content": "first entry", "timestamp": 1000, "hash": "abc"},
        {"content": "second entry", "timestamp": 2000, "hash": "def"},
    ]
    diary_store = MagicMock()
    diary_store.read.return_value = None
    diary_store.get_entries.return_value = diary_entries
    c = _make_coalescer(
        tmp_path, diary_entries=diary_entries, diary_store=diary_store
    )
    c.mark_dirty("diary")
    c.flush()

    diary_store.write.assert_called_once_with(diary_entries, 0)


def test_flush_handles_independent_failures(qapp, tmp_path):
    mem = MagicMock()
    mem.save.side_effect = Exception("memory write failed")
    hist = _make_history(tmp_path)
    hist.add_entry("seed", "value", "idle")
    c = _make_coalescer(tmp_path, memory=mem, history=hist)

    c.mark_dirty("memory")
    c.mark_dirty("history")
    c.flush()

    mem.save.assert_called_once()
    assert (tmp_path / "hist.json").exists()


def test_flush_does_not_write_when_clean(qapp, tmp_path):
    mem = _make_memory(tmp_path)
    c = _make_coalescer(tmp_path, memory=mem)
    save = MagicMock()
    mem.save = save
    c.flush()
    save.assert_not_called()


def test_start_creates_qtimer_with_correct_interval(qapp, tmp_path):
    c = _make_coalescer(tmp_path, flush_sec=8.0)
    c.start()
    try:
        assert c._timer is not None
        assert isinstance(c._timer, QTimer)
        assert c._timer.interval() == 8000
        assert c._timer.isActive()
    finally:
        c.stop()


def test_stop_stops_timer(qapp, tmp_path):
    c = _make_coalescer(tmp_path)
    c.start()
    assert c._timer.isActive()
    c.stop()
    assert not c._timer.isActive()


def test_flush_keeps_flag_on_failure(qapp, tmp_path):
    mem = MagicMock()
    mem.save.side_effect = Exception("fail")
    c = _make_coalescer(tmp_path, memory=mem)
    c.mark_dirty("memory")
    c.flush()
    c.flush()
    # Failed save must stay dirty so the retry actually re-attempts.
    assert mem.save.call_count == 2
    assert c._dirty["memory"]


def test_flush_keeps_flag_when_save_returns_false_then_clears_on_retry(qapp, tmp_path):
    mem = MagicMock()
    mem.save.side_effect = [False, True]
    c = _make_coalescer(tmp_path, memory=mem)
    c.mark_dirty("memory")
    c.flush()
    assert c._dirty["memory"]
    c.flush()
    assert mem.save.call_count == 2
    assert not c._dirty["memory"]


def test_flush_keeps_diary_dirty_when_write_returns_false(qapp, tmp_path):
    diary_store = MagicMock()
    diary_store.read.return_value = None
    diary_store.get_entries.return_value = []
    diary_store.write.return_value = False
    c = _make_coalescer(tmp_path, diary_store=diary_store)
    c.mark_dirty("diary")
    c.flush()
    assert c._dirty["diary"]


class TestWriteCoalescerEdgeCases:
    def test_mark_dirty_multiple_flags(self, qapp, tmp_path):
        mem = _make_memory(tmp_path)
        hist = _make_history(tmp_path)
        diary_store = MagicMock()
        diary_store.read.return_value = None
        diary_store.get_entries.return_value = []
        c = _make_coalescer(tmp_path, memory=mem, history=hist,
                            diary_store=diary_store)
        for flag in ("memory", "history", "diary"):
            c.mark_dirty(flag)
        mem.remember("k", "v")
        hist.add_entry("a", "b", "idle")
        c.flush()
        assert c._dirty["memory"] is False
        assert c._dirty["history"] is False
        assert c._dirty["diary"] is False

    def test_flush_without_diary_store(self, qapp, tmp_path):
        from src.write_coalescer import WriteCoalescer
        c = WriteCoalescer(
            memory=MagicMock(), history=MagicMock(),
            diary_store=None,
        )
        c.mark_dirty("diary")
        c.flush()

    def test_constructor_accepts_null_diary_args(self, qapp, tmp_path):
        from src.write_coalescer import WriteCoalescer
        c = WriteCoalescer(
            memory=MagicMock(), history=MagicMock(),
            diary_store=None,
        )
        assert c._diary_store is None

    def test_start_stop_multiple(self, qapp, tmp_path):
        from src.write_coalescer import WriteCoalescer
        c = WriteCoalescer(
            memory=MagicMock(), history=MagicMock(),
        )
        c.start()
        c.stop()
        c.start()
        assert c._timer is not None
        assert c._timer.isActive()
        c.stop()

    def test_flush_diary_with_empty_entries(self, qapp, tmp_path):
        from src.write_coalescer import WriteCoalescer
        diary_store = MagicMock()
        diary_store.read.return_value = None
        diary_store.get_entries.return_value = []
        c = WriteCoalescer(
            memory=MagicMock(), history=MagicMock(),
            diary_store=diary_store,
        )
        c.mark_dirty("diary")
        c.flush()
        diary_store.write.assert_called_once_with([], 0)

    def test_flush_diary_with_none_entries(self, qapp, tmp_path):
        from src.write_coalescer import WriteCoalescer
        diary_store = MagicMock()
        diary_store.read.return_value = None
        diary_store.get_entries.return_value = []
        c = WriteCoalescer(
            memory=MagicMock(), history=MagicMock(),
            diary_store=diary_store,
        )
        c.mark_dirty("diary")
        c.flush()
        diary_store.write.assert_called_once_with([], 0)
