from __future__ import annotations
import logging
import re
import threading
from typing import TYPE_CHECKING
from src.brain_store import BrainStore
from src.storage_backend import StorageBackend

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from src.write_coalescer import WriteCoalescer

_MAX_FACTS = 50

_newlines_re = re.compile(r"[\r\n]+")


def _normalize_key(key: str) -> str:
    # Keys are embedded in single-line prompt fields: drop newlines entirely.
    return _newlines_re.sub("", key).strip()


def _normalize_value(value: str) -> str:
    # Values go into prompts too: collapse each newline run to one space.
    return _newlines_re.sub(" ", value).strip()


def _escape_fact(text: str) -> str:
    # Local mirror of context_manager._escape_dynamic (memory must not
    # import src.llm): truncate, flatten to one line, XML-escape, and
    # break up block sentinels. Legacy facts loaded from brain.json bypass
    # remember()'s normalization, so escape again at render time.
    s = _newlines_re.sub(" ", str(text)[:1500])
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for sentinel in ("[END TOKENS]", "=== END CODE ==="):
        s = s.replace(sentinel, sentinel[:-1] + " " + sentinel[-1])
    return s


class Memory(StorageBackend):
    # Lock order (never reversed): BrainStore.lock is OUTER (the cross-store
    # serializer shared with History/DiaryStore), Memory._lock is INNER.
    # No path holds _lock while acquiring brain.lock: remember/forget run
    # _save()/mark_dirty() only after both locks are released, and
    # BrainStore.save() takes only brain.lock -- a coalescer flush therefore
    # never nests _lock inside brain.lock in the opposite order either
    # (flush calls one store at a time). Both locks are RLocks, so
    # same-thread reentry (mutator -> save) cannot self-deadlock.
    def __init__(self, path: str | None = None,
                 coalescer: "WriteCoalescer | None" = None) -> None:
        self._brain = BrainStore.get_instance(path)
        self._coalescer = coalescer
        self._lock = threading.RLock()

    @property
    def _facts(self):
        return self._brain.facts

    def _dispatch_save(self, coalescer: "WriteCoalescer | None" = None) -> None:
        # Called with no locks held: coalescer/save are external callbacks.
        effective = coalescer if coalescer is not None else self._coalescer
        if effective is not None:
            effective.mark_dirty("memory")
        else:
            self._save()

    def remember(self, key: str, value: str, coalescer: "WriteCoalescer | None" = None) -> None:
        with self._brain.lock:
            with self._lock:
                self._facts[_normalize_key(key)] = _normalize_value(value)[:1500]
                if len(self._facts) > _MAX_FACTS:
                    # Dict preserves insertion order: evict oldest first.
                    oldest = list(self._facts.keys())[: len(self._facts) - _MAX_FACTS]
                    for k in oldest:
                        del self._facts[k]
        self._dispatch_save(coalescer)

    def recall(self, key: str) -> str | None:
        with self._brain.lock:
            with self._lock:
                return self._facts.get(_normalize_key(key))

    def forget(self, key: str, coalescer: "WriteCoalescer | None" = None) -> bool:
        with self._brain.lock:
            with self._lock:
                result = self._facts.pop(_normalize_key(key), None) is not None
        if result:
            self._dispatch_save(coalescer)
        return result

    def clear(self, coalescer: "WriteCoalescer | None" = None) -> None:
        with self._brain.lock:
            with self._lock:
                self._facts.clear()
        self._dispatch_save(coalescer)

    def get_all(self) -> dict[str, str]:
        with self._brain.lock:
            with self._lock:
                return dict(self._facts)

    def get_context_block(self, max_facts: int | None = None) -> str:
        # Snapshot under the locks; build the string unlocked.
        with self._brain.lock:
            with self._lock:
                items = list(self._facts.items())
        if not items:
            return ""
        if max_facts is not None:
            if max_facts <= 0:
                return ""
            items = items[-max_facts:]
        lines = ["## What Daemon remembers about you:"]
        for k, v in items:
            lines.append(f"- {_escape_fact(k)}: {_escape_fact(v)}")
        return "\n".join(lines)

    def save(self) -> bool:
        return self._save()

    def _save(self) -> bool:
        return self._brain.save()

    def _load(self) -> None:
        with self._brain.lock:
            with self._lock:
                self._brain._load()

    def get(self, key: str):
        with self._brain.lock:
            with self._lock:
                return self._facts.get(_normalize_key(key))

    def set(self, key: str, value) -> bool:
        self.remember(key, value)
        return True

    def query(self, filter_fn=None, limit: int = 50) -> list[dict]:
        # Snapshot under the locks; filter_fn is an arbitrary callback and
        # runs unlocked on the snapshot.
        with self._brain.lock:
            with self._lock:
                items = list(self._facts.items())
        entries = []
        for k, v in items:
            entry = {"id": k, "content": str(v), "timestamp": ""}
            if filter_fn is None or filter_fn(entry):
                entries.append(entry)
        return entries[:limit]

    def all_entries(self) -> list[dict]:
        return self.query()

    def count(self) -> int:
        with self._brain.lock:
            with self._lock:
                return len(self._facts)
