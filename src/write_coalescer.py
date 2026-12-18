"""WriteCoalescer — batches local-storage writes to disk on a timer.

Avoids disk thrashing during high-frequency autonomous chatter by deferring
saves of Memory, History, and the local diary file until the flush timer
fires (default 8s). `flush()` is also called synchronously on shutdown
so no in-memory mutations are lost.

Constructor does NOT start the timer — call `start()` to begin.
"""
from __future__ import annotations
import logging
from typing import TYPE_CHECKING

from PyQt6.QtCore import QTimer

from src.brain_store import BrainStore


if TYPE_CHECKING:
    from src.memory import Memory
    from src.history import History
    from src.diary_store import DiaryStore


class WriteCoalescer:
    def __init__(
        self,
        memory: "Memory",
        history: "History",
        diary_store: "DiaryStore | None" = None,
        flush_sec: float = 8.0,
        parent: "QObject | None" = None,
    ) -> None:
        self._memory = memory
        self._history = history
        self._diary_store = diary_store
        self._flush_sec = flush_sec
        self._parent = parent
        self._timer: QTimer | None = None
        self._dirty: dict[str, bool] = {
            "memory": False,
            "history": False,
            "diary": False,
            "response_cache": False,
        }
        self._generation: dict[str, int] = {kind: 0 for kind in self._dirty}

    def mark_dirty(self, kind: str) -> None:
        if kind not in self._dirty:
            return
        self._dirty[kind] = True
        self._generation[kind] += 1

    def flush(self) -> None:
        brain_kinds = [
            kind for kind in ("memory", "history", "diary") if self._dirty.get(kind)
        ]
        shared = self._shared_brain(brain_kinds) if len(brain_kinds) >= 2 else None
        if shared is not None:
            self._flush_shared(brain_kinds, shared)
        else:
            for kind in brain_kinds:
                self._flush_one(kind)
        if self._dirty.get("response_cache"):
            self._flush_one("response_cache")

    def _shared_brain(self, kinds: list[str]) -> BrainStore | None:
        """The single BrainStore shared by all dirty kinds, if any.

        pet_window wires Memory/History/DiaryStore to one brain_path,
        so BrainStore.get_instance returns one instance. Any store
        without that brain (distinct path, test double) disqualifies
        the shared path and the caller falls back to per-kind saves
        for that flush.
        """
        stores = {
            "memory": self._memory,
            "history": self._history,
            "diary": self._diary_store,
        }
        brain = None
        for kind in kinds:
            store = stores.get(kind)
            if store is None:
                continue
            candidate = getattr(store, "_brain", None)
            if not isinstance(candidate, BrainStore):
                return None
            if brain is None:
                brain = candidate
            elif candidate is not brain:
                return None
        return brain

    def _flush_shared(self, kinds: list[str], brain: BrainStore) -> None:
        generations = {kind: self._generation.get(kind, 0) for kind in kinds}
        try:
            if "diary" in kinds and self._diary_store is not None:
                # In-memory migrate/prune only; the one brain.save()
                # below persists all three kinds. brain.lock is taken
                # and released inside prepare_for_flush (outer lock);
                # no store lock is held here.
                self._diary_store.prepare_for_flush()
            result = brain.save()
        except Exception as e:
            logging.warning(f"[WriteCoalescer] shared brain flush failed: {e}")
            return
        if result is False:
            logging.warning("[WriteCoalescer] shared brain flush failed: save returned False")
            return
        for kind in kinds:
            if self._generation.get(kind, 0) == generations[kind]:
                self._dirty[kind] = False

    def _flush_one(self, kind: str) -> None:
        generation = self._generation.get(kind, 0)
        try:
            if kind == "memory":
                result = self._memory.save()
            elif kind == "history":
                result = self._history.save()
            elif kind == "diary":
                result = self._flush_diary()
            else:  # response_cache path unchanged
                result = None
        except Exception as e:
            # Keep dirty on failure so a later flush retries.
            logging.warning(f"[WriteCoalescer] {kind} flush failed: {e}")
            return
        if result is False:
            logging.warning(
                f"[WriteCoalescer] {kind} flush failed: save returned False"
            )
            return
        # A mark_dirty during save bumped the generation; that newer
        # state was not necessarily saved, so stay dirty for next flush.
        if self._generation.get(kind, 0) == generation:
            self._dirty[kind] = False

    def _flush_diary(self):
        if self._diary_store is None:
            return None
        # DiaryStore.save() snapshots current entries+synced and saves in
        # one brain.lock acquisition; the old get_entries()->read()->write()
        # composition let a concurrent append be overwritten (audit 8 I-1).
        return self._diary_store.save()

    def start(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        from PyQt6.QtCore import QObject
        parent_obj = self._parent if isinstance(self._parent, QObject) else None
        self._timer = QTimer(parent_obj)
        self._timer.setInterval(int(self._flush_sec * 1000))
        self._timer.timeout.connect(self.flush)
        self._timer.start()

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
