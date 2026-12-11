from __future__ import annotations
import logging
import time
from typing import TYPE_CHECKING
from src.brain_store import BrainStore
from src.constants import HISTORY_MAX_ENTRIES

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from src.write_coalescer import WriteCoalescer


class History:
    def __init__(self, path: str | None = None,
                 coalescer: "WriteCoalescer | None" = None) -> None:
        self._brain = BrainStore.get_instance(path)
        self._coalescer = coalescer
        self._warned_full = False

    @property
    def _entries(self):
        return self._brain.history

    @_entries.setter
    def _entries(self, value):
        self._brain.history = value

    def _append_capped(self, entry: dict) -> tuple[bool, int]:
        """Append + cap under the shared brain lock (caller-visible warn flag).

        Returns (warned_now, size_before_append). Lock order: brain.lock is
        the outermost/cross-store lock everywhere (see Memory); save and
        coalescer dispatch always run after it is released, and brain.save()
        re-acquires the same RLock safely if called while held.
        """
        with self._brain.lock:
            warned = False
            size = len(self._entries)
            if not self._warned_full and size >= int(HISTORY_MAX_ENTRIES * 0.9):
                self._warned_full = True
                warned = True
            self._entries.append(entry)
            while len(self._entries) > HISTORY_MAX_ENTRIES:
                self._entries.pop(0)
            return warned, size

    def _dispatch_save(self, coalescer: "WriteCoalescer | None" = None) -> None:
        # Called with no locks held: coalescer/save are external callbacks.
        effective = coalescer if coalescer is not None else self._coalescer
        if effective is not None:
            effective.mark_dirty("history")
        else:
            self._save()

    @staticmethod
    def _copy(entry):
        return dict(entry) if isinstance(entry, dict) else entry

    def _snapshot(self) -> list:
        with self._brain.lock:
            return [self._copy(e) for e in self._entries]

    def add_entry(
        self,
        user_input: str,
        daemon_response: str,
        action: str,
        coalescer: "WriteCoalescer | None" = None,
    ) -> None:
        entry = {
            "timestamp": time.time(),
            "user_input": (user_input or "")[:4000],
            "daemon_response": (daemon_response or "")[:4000],
            "action": action or "idle",
        }
        warned, size = self._append_capped(entry)
        if warned:
            logger.warning("History at %.0f%% capacity (%d/%d)",
                          size / HISTORY_MAX_ENTRIES * 100,
                          size, HISTORY_MAX_ENTRIES)
        self._dispatch_save(coalescer)

    def get_recent(self, n: int = 5) -> list[dict]:
        if n <= 0:
            return []
        with self._brain.lock:
            return [self._copy(e) for e in self._entries[-n:]]

    def get_all(self) -> list[dict]:
        return self._snapshot()

    def clear(self) -> None:
        with self._brain.lock:
            self._entries = []
        self._save()

    def get_context_block(self, n: int | None = None) -> str:
        # Snapshot under the lock; build the string unlocked.
        recent = self.get_recent(n) if n is not None else self.get_all()
        if not recent:
            return ""
        lines = ["## Recent conversations:"]
        for entry in reversed(recent):
            user = entry["user_input"] or "(autonomous check-in)"
            daemon = entry["daemon_response"]
            if len(daemon) > 60:
                daemon = daemon[:57] + "..."
            lines.append(f'- You: "{user}" ? Daemon: "{daemon}"')
        return "\n".join(lines)

    def save(self) -> bool:
        return self._save()

    def _save(self) -> bool:
        return self._brain.save()

    def _load(self) -> None:
        with self._brain.lock:
            self._brain._load()

    def count(self) -> int:
        with self._brain.lock:
            return len(self._entries)
