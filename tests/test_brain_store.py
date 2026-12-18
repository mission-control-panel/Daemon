"""Tests for BrainStore atomic save (audit 1)."""
import json
import os
import threading
from pathlib import Path
from unittest.mock import patch

import pytest


def _make_brain(tmp_path):
    from src.brain_store import BrainStore
    BrainStore._instances.clear()
    path = str(tmp_path / "brain.json")
    return BrainStore.get_instance(path), path


def test_save_returns_true_and_roundtrips(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["a"] = "1"
    assert brain.save() is True
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    assert raw["facts"] == {"a": "1"}


def test_lock_property_is_reentrant(tmp_path):
    brain, _ = _make_brain(tmp_path)
    assert brain.lock is brain.lock
    assert brain.lock.acquire(blocking=False)
    try:
        # Plain Lock would fail here; RLock allows same-thread reentry.
        assert brain.lock.acquire(blocking=False)
        brain.lock.release()
    finally:
        brain.lock.release()


def test_failed_replace_leaves_previous_main_intact(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["good"] = "v1"
    assert brain.save() is True

    brain.facts["good"] = "v2"
    real_replace = os.replace

    def flaky_replace(src, dst, *args, **kwargs):
        if dst == path:
            raise OSError("simulated replace failure")
        return real_replace(src, dst, *args, **kwargs)

    with patch("src.brain_store.os.replace", side_effect=flaky_replace):
        assert brain.save() is False

    # Previous main content intact and loadable, no tmp leftovers.
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    assert raw["facts"] == {"good": "v1"}
    assert not list(tmp_path.glob("*.tmp.*"))


def test_concurrent_saves_produce_valid_file(tmp_path):
    brain, path = _make_brain(tmp_path)
    n_threads = 8
    barrier = threading.Barrier(n_threads)
    results = []
    errors = []

    def worker(i):
        try:
            brain.facts[f"k{i}"] = f"v{i}"
            barrier.wait(timeout=10)
            for _ in range(15):
                results.append(brain.save())
        except Exception as e:  # pragma: no cover - failure path
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors
    assert results and all(results)
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    assert raw["facts"] == {f"k{i}": f"v{i}" for i in range(n_threads)}


def test_bak_holds_previous_good_after_second_save(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["x"] = "v1"
    assert brain.save() is True
    brain.facts["x"] = "v2"
    assert brain.save() is True

    bak = json.loads(Path(path + ".bak").read_text(encoding="utf-8"))
    assert bak["facts"] == {"x": "v1"}
    main = json.loads(Path(path).read_text(encoding="utf-8"))
    assert main["facts"] == {"x": "v2"}


def test_save_with_corrupt_main_preserves_last_good_bak(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["x"] = "v1"
    assert brain.save() is True
    assert brain.save() is True  # .bak now holds v1

    # Main corrupt on disk (state _load recovers from via .bak); next save
    # must not overwrite the good .bak with the corrupt main bytes.
    Path(path).write_text("garbage{{{", encoding="utf-8")
    brain.facts["x"] = "v2"
    assert brain.save() is True

    bak = json.loads(Path(path + ".bak").read_text(encoding="utf-8"))
    assert bak["facts"] == {"x": "v1"}
    main = json.loads(Path(path).read_text(encoding="utf-8"))
    assert main["facts"] == {"x": "v2"}


def test_failed_bak_update_does_not_fail_save_or_destroy_bak(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["x"] = "v1"
    assert brain.save() is True
    assert brain.save() is True  # .bak now holds v1

    brain.facts["x"] = "v2"
    real_replace = os.replace

    def flaky_replace(src, dst, *args, **kwargs):
        if dst == path + ".bak":
            raise OSError("simulated bak replace failure")
        return real_replace(src, dst, *args, **kwargs)

    with patch("src.brain_store.os.replace", side_effect=flaky_replace):
        assert brain.save() is True

    main = json.loads(Path(path).read_text(encoding="utf-8"))
    assert main["facts"] == {"x": "v2"}
    bak = json.loads(Path(path + ".bak").read_text(encoding="utf-8"))
    assert bak["facts"] == {"x": "v1"}
    assert not list(tmp_path.glob("*.bak.tmp.*"))


def test_get_instance_canonicalizes_path_spellings(tmp_path, monkeypatch):
    from src.brain_store import BrainStore
    BrainStore._instances.clear()
    abs_path = str(tmp_path / "brain.json")
    a = BrainStore.get_instance(abs_path)
    # `./` spelling of the same absolute path.
    b = BrainStore.get_instance(f"{tmp_path}/./brain.json")
    assert b is a
    # Relative spelling of the same file.
    monkeypatch.chdir(tmp_path)
    c = BrainStore.get_instance("brain.json")
    d = BrainStore.get_instance("./brain.json")
    assert c is a and d is a
    assert len(BrainStore._instances) == 1


def test_get_instance_concurrent_creation_single_instance(tmp_path):
    from src.brain_store import BrainStore
    BrainStore._instances.clear()
    path = str(tmp_path / "brain.json")
    spellings = [path, f"{tmp_path}/./brain.json"]
    n = 8
    barrier = threading.Barrier(n)
    results = []
    errors = []

    def worker(i):
        try:
            barrier.wait(timeout=10)
            results.append(BrainStore.get_instance(spellings[i % len(spellings)]))
        except Exception as e:  # pragma: no cover - failure path
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors
    assert len(results) == n
    assert all(r is results[0] for r in results)
    assert len(BrainStore._instances) == 1


def test_cross_store_threaded_mutations_on_shared_brain(tmp_path):
    """History+Memory+Diary on one brain (via different path spellings)
    mutated from concurrent threads lose nothing and save consistently."""
    import hashlib
    from unittest.mock import MagicMock
    from src.brain_store import BrainStore
    from src.diary_store import DiaryStore
    from src.history import History
    from src.memory import Memory

    BrainStore._instances.clear()
    path = str(tmp_path / "brain.json")
    coalescer = MagicMock()
    hist = History(path=path, coalescer=coalescer)
    mem = Memory(path=f"{tmp_path}/./brain.json", coalescer=coalescer)
    diary = DiaryStore(path)
    assert hist._brain is mem._brain is diary._brain

    errors = []

    def run(fn):
        try:
            fn()
        except Exception as e:  # pragma: no cover - failure path
            errors.append(e)

    def hist_work(t):
        for i in range(25):
            hist.add_entry(f"u{t}-{i}", f"r{t}-{i}", "idle")

    def mem_work(t):
        for i in range(10):
            mem.remember(f"k{t}-{i}", f"v{t}-{i}")

    def diary_work(t):
        for i in range(10):
            content = hashlib.sha256(f"diary-{t}-{i}".encode()).hexdigest()
            assert diary.add_diary_entry(content)

    threads = (
        [threading.Thread(target=run, args=(lambda t=t: hist_work(t),)) for t in range(2)]
        + [threading.Thread(target=run, args=(lambda t=t: mem_work(t),)) for t in range(2)]
        + [threading.Thread(target=run, args=(lambda t=t: diary_work(t),)) for t in range(2)]
    )
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors
    assert hist.count() == 50
    assert mem.count() == 20
    assert diary.count() == 20
    assert mem._brain.save() is True
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    assert len(raw["history"]) == 50
    assert len(raw["facts"]) == 20
    assert len(raw["diary"]) == 20


def test_nondict_main_falls_back_to_bak(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["rescue"] = "me"
    assert brain.save() is True
    assert brain.save() is True  # .bak now holds the good brain

    Path(path).write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    from src.brain_store import BrainStore
    BrainStore._instances.clear()
    brain2 = BrainStore.get_instance(path)
    assert brain2.facts.get("rescue") == "me"


def test_save_with_nondict_main_preserves_last_good_bak(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["x"] = "v1"
    assert brain.save() is True
    assert brain.save() is True  # .bak now holds v1

    Path(path).write_text(json.dumps(["not", "a", "brain"]), encoding="utf-8")
    brain.facts["x"] = "v2"
    assert brain.save() is True

    bak = json.loads(Path(path + ".bak").read_text(encoding="utf-8"))
    assert bak["facts"] == {"x": "v1"}
    main = json.loads(Path(path).read_text(encoding="utf-8"))
    assert main["facts"] == {"x": "v2"}


def test_corrupt_main_falls_back_to_bak(tmp_path):
    brain, path = _make_brain(tmp_path)
    brain.facts["rescue"] = "me"
    assert brain.save() is True
    assert brain.save() is True  # second save copies good main to .bak

    Path(path).write_text("garbage", encoding="utf-8")
    from src.brain_store import BrainStore
    BrainStore._instances.clear()
    brain2 = BrainStore.get_instance(path)
    assert brain2.facts.get("rescue") == "me"
