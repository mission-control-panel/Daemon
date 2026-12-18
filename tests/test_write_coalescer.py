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
    diary_store.save.return_value = True
    c = _make_coalescer(
        tmp_path, diary_entries=diary_entries, diary_store=diary_store
    )
    c.mark_dirty("diary")
    c.flush()

    # Atomic DiaryStore.save() (audit 8 I-1), not snapshot+write composition.
    diary_store.save.assert_called_once_with()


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


def test_flush_stays_dirty_when_marked_dirty_during_save(qapp, tmp_path):
    mem = MagicMock()
    c = _make_coalescer(tmp_path, memory=mem)
    calls = []

    def hook():
        calls.append(1)
        if len(calls) == 1:
            c.mark_dirty("memory")
        return True

    mem.save.side_effect = hook
    c.mark_dirty("memory")
    c.flush()
    assert c._dirty["memory"]  # marked during save -> generation moved
    c.flush()
    assert mem.save.call_count == 2
    assert not c._dirty["memory"]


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


def test_flush_diary_concurrent_append_survives(qapp, tmp_path):
    """Regression (audit 8 I-1): an entry appended while the diary flush
    is between its snapshot and write must not be lost.

    Deterministic interleaving: the pre-fix flush called DiaryStore.read()
    between get_entries() and write(); gating read() signals the adder
    thread, which appends entry-two before the flush writes back its
    stale snapshot. Pre-fix that append is overwritten. Post-fix the
    flush is one locked DiaryStore.save(), so read() is never called by
    the flush and the adder is released by the join below instead.
    """
    import hashlib
    import threading
    from unittest.mock import patch
    from src.diary_store import DiaryStore
    from src.write_coalescer import WriteCoalescer

    diary = DiaryStore(str(tmp_path / "diary.json"))
    one = hashlib.sha256(b"flush-entry-one").hexdigest()
    two = hashlib.sha256(b"flush-entry-two").hexdigest()
    assert diary.add_diary_entry(one)

    c = WriteCoalescer(
        memory=_make_memory(tmp_path),
        history=_make_history(tmp_path),
        diary_store=diary,
    )
    c.mark_dirty("diary")

    in_flush = threading.Event()
    added = threading.Event()
    real_read = DiaryStore.read

    def gated_read(self):
        in_flush.set()
        added.wait(timeout=5)
        return real_read(self)

    def adder():
        in_flush.wait(timeout=10)
        diary.add_diary_entry(two)
        added.set()

    errors = []

    def run_flush():
        try:
            c.flush()
        except Exception as e:  # pragma: no cover - failure path
            errors.append(e)

    adder_thread = threading.Thread(target=adder)
    flush_thread = threading.Thread(target=run_flush)
    with patch.object(DiaryStore, "read", gated_read):
        adder_thread.start()
        flush_thread.start()
        flush_thread.join(timeout=15)
        # Post-fix flush never calls read(); release the adder anyway.
        in_flush.set()
        adder_thread.join(timeout=10)

    assert not errors
    assert not flush_thread.is_alive()
    assert not adder_thread.is_alive()
    contents = {e["content"] for e in diary.get_entries()}
    assert contents == {one, two}


def test_flush_keeps_diary_dirty_when_save_returns_false(qapp, tmp_path):
    diary_store = MagicMock()
    diary_store.save.return_value = False
    c = _make_coalescer(tmp_path, diary_store=diary_store)
    c.mark_dirty("diary")
    c.flush()
    assert c._dirty["diary"]


def test_flush_shared_brain_single_save(qapp, tmp_path):
    """Memory/History/Diary sharing one BrainStore (pet_window wiring:
    same brain_path) must flush with ONE brain.save(), with diary
    migrate/prune applied in memory first."""
    from src.diary_store import DiaryStore
    from src.write_coalescer import WriteCoalescer
    brain_path = str(tmp_path / "brain.json")
    from src.memory import Memory
    from src.history import History
    mem = Memory(path=brain_path)
    hist = History(path=brain_path)
    diary = DiaryStore(brain_path)
    brain = mem._brain
    assert hist._brain is brain
    assert diary._brain is brain

    calls = []
    real_save = brain.save

    def counting_save():
        calls.append(1)
        return real_save()

    brain.save = counting_save
    brain.diary.append("legacy string entry")  # migrate target

    c = WriteCoalescer(memory=mem, history=hist, diary_store=diary)
    for kind in ("memory", "history", "diary"):
        c.mark_dirty(kind)
    c.flush()

    assert len(calls) == 1
    assert c._dirty["memory"] is False
    assert c._dirty["history"] is False
    assert c._dirty["diary"] is False
    assert diary.get_entries()[0]["content"] == "legacy string entry"
    assert diary.get_entries()[0]["hash"]


def test_flush_distinct_brains_fall_back_to_per_kind_saves(qapp, tmp_path):
    from src.diary_store import DiaryStore
    from src.memory import Memory
    from src.history import History
    from src.write_coalescer import WriteCoalescer
    mem = Memory(path=str(tmp_path / "a.json"))
    hist = History(path=str(tmp_path / "b.json"))
    diary = DiaryStore(str(tmp_path / "c.json"))
    counts = {}
    for name, store in (("mem", mem), ("hist", hist), ("diary", diary)):
        brain = store._brain
        counts[name] = []
        real = brain.save

        def make_counter(real=real, bucket=counts[name]):
            def counting():
                bucket.append(1)
                return real()
            return counting

        brain.save = make_counter()
    c = WriteCoalescer(memory=mem, history=hist, diary_store=diary)
    for kind in ("memory", "history", "diary"):
        c.mark_dirty(kind)
    c.flush()
    assert counts == {"mem": [1], "hist": [1], "diary": [1]}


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
        diary_store.save.return_value = True
        c = WriteCoalescer(
            memory=MagicMock(), history=MagicMock(),
            diary_store=diary_store,
        )
        c.mark_dirty("diary")
        c.flush()
        diary_store.save.assert_called_once_with()

    def test_flush_diary_with_none_entries(self, qapp, tmp_path):
        from src.write_coalescer import WriteCoalescer
        diary_store = MagicMock()
        diary_store.save.return_value = True
        c = WriteCoalescer(
            memory=MagicMock(), history=MagicMock(),
            diary_store=diary_store,
        )
        c.mark_dirty("diary")
        c.flush()
        diary_store.save.assert_called_once_with()
