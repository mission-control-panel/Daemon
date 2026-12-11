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
        for kind in ("memory", "history", "diary", "response_cache"):
            if not self._dirty.get(kind):
                continue
            generation = self._generation.get(kind, 0)
            try:
                if kind == "memory":
                    result = self._memory.save()
                elif kind == "history":
                    result = self._history.save()
                elif kind == "diary":
                    result = self._flush_diary()
                elif kind == "response_cache":
                    result = None
            except Exception as e:
                # Keep dirty on failure so a later flush retries.
                logging.warning(f"[WriteCoalescer] {kind} flush failed: {e}")
                continue
            if result is False:
                logging.warning(
                    f"[WriteCoalescer] {kind} flush failed: save returned False"
                )
                continue
            # A mark_dirty during save bumped the generation; that newer
            # state was not necessarily saved, so stay dirty for next flush.
            if self._generation.get(kind, 0) == generation:
                self._dirty[kind] = False

    def _flush_diary(self):
        if self._diary_store is None:
            return None
        # DiaryStore.save() snapshots current entries+synced and saves in
        # one brain.lock acquisition; the old get_entries()->read()->write()
        # composition let a concurrent append be overwritten (TODO 8 I-1).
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
