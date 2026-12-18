from __future__ import annotations
import datetime as _dt
import difflib
import hashlib
import logging
import time
import unicodedata
from src.brain_store import BrainStore
from src.storage_backend import StorageBackend

logger = logging.getLogger(__name__)

MAX_DIARY_ENTRIES = 200
DIARY_DEDUP_SIMILARITY = 0.85  # Reject if >85% bigram overlap with existing
DIARY_COOLDOWN_SEC = 1800  # 30 minutes


def _bigram_set(s: str) -> set[str]:
    return {s[i:i+2] for i in range(len(s)-1)}


def _fuzzy_ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    bigrams_a = _bigram_set(a.casefold())
    bigrams_b = _bigram_set(b.casefold())
    if not bigrams_a and not bigrams_b:
        return 1.0
    intersection = bigrams_a & bigrams_b
    union = bigrams_a | bigrams_b
    return len(intersection) / len(union) if union else 0.0


def _first_sentence(text: str) -> str:
    return text.strip().split('.')[0].casefold()


def _dedup_features(entries: list[dict]) -> list[tuple[str, set[str], str, object]]:
    """Per-entry (normalized, bigrams, first sentence, timestamp) computed
    once per add, instead of once per dedup check per entry."""
    prepared = []
    for entry in entries:
        norm = (entry.get("content") or "").strip().casefold()
        prepared.append((
            norm,
            _bigram_set(norm),
            _first_sentence(entry.get("content") or ""),
            entry.get("timestamp", 0),
        ))
    return prepared


def _bigram_ratio(a: str, b: str, bigrams_a: set[str], bigrams_b: set[str]) -> float:
    if not a or not b:
        return 0.0
    if not bigrams_a and not bigrams_b:
        return 1.0
    union = bigrams_a | bigrams_b
    return len(bigrams_a & bigrams_b) / len(union) if union else 0.0


def _fuzzy_duplicate(norm: str, bigrams: set[str], prepared, threshold: float = DIARY_DEDUP_SIMILARITY) -> bool:
    return any(
        _bigram_ratio(norm, existing, bigrams, existing_bigrams) >= threshold
        for existing, existing_bigrams, _, _ in prepared
    )


def _sequence_duplicate(first_sentence: str, prepared) -> bool:
    return any(
        difflib.SequenceMatcher(None, first_sentence, existing_first).ratio() > 0.85
        for _, _, existing_first, _ in prepared
    )


def _cooldown_duplicate(first_sentence: str, prepared, now: float) -> bool:
    """Reject entries with near-identical first sentence within the last 30 minutes."""
    for _, _, existing_first, ts in prepared:
        if isinstance(ts, str):
            try:
                ts = float(ts)
            except (ValueError, TypeError):
                ts = 0
        if now - ts < DIARY_COOLDOWN_SEC:
            if difflib.SequenceMatcher(None, first_sentence, existing_first).ratio() > 0.85:
                return True
    return False


def _has_fuzzy_duplicate(content: str, entries: list[dict], threshold: float = DIARY_DEDUP_SIMILARITY) -> bool:
    norm = content.strip().casefold()
    return _fuzzy_duplicate(norm, _bigram_set(norm), _dedup_features(entries), threshold)


def _has_sequence_duplicate(content: str, entries: list[dict]) -> bool:
    """Additional dedup using difflib SequenceMatcher on first sentences."""
    return _sequence_duplicate(_first_sentence(content), _dedup_features(entries))


def _has_cooldown_duplicate(content: str, entries: list[dict]) -> bool:
    """Reject entries with near-identical first sentence within the last 30 minutes."""
    return _cooldown_duplicate(_first_sentence(content), _dedup_features(entries), time.time())

def calculate_content_hash(text: str) -> str:
    normalized = unicodedata.normalize('NFKC', text.strip()).casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

def _migrate_entry(entry: str | dict) -> dict:
    if isinstance(entry, str):
        return {
            "content": entry,
            "timestamp": time.time(),
            "hash": calculate_content_hash(entry),
        }
    return dict(entry)

def _migrate_entries(entries: list) -> list[dict]:
    return [_migrate_entry(e) for e in entries]

class DiaryStore(StorageBackend):
    def __init__(self, path: str, max_entries: int = MAX_DIARY_ENTRIES) -> None:
        self._brain = BrainStore.get_instance(path)
        self._max_entries = max_entries
        self._has_written = False

    @property
    def _diary_entries(self):
        return self._brain.diary

    @_diary_entries.setter
    def _diary_entries(self, value):
        self._brain.diary = value

    @property
    def _diary_synced(self):
        return self._brain.diary_synced

    @_diary_synced.setter
    def _diary_synced(self, value):
        self._brain.diary_synced = value

    @staticmethod
    def _copy(entry):
        return dict(entry) if isinstance(entry, dict) else entry

    def _snapshot(self) -> list:
        with self._brain.lock:
            return [self._copy(e) for e in self._diary_entries]

    def read(self) -> dict | None:
        import os
        # Migration rewrites the shared list in place, so it runs under the
        # brain lock (the cross-store serializer; see Memory for lock order).
        with self._brain.lock:
            if not os.path.exists(self._brain._path) and not self._has_written:
                return None
            self._diary_entries = _migrate_entries(self._diary_entries)
            return {
                "entries": [self._copy(e) for e in self._diary_entries],
                "synced": self._diary_synced,
            }

    def prepare_for_flush(self) -> None:
        """Migrate + prune in memory under brain.lock (no disk write).

        Lets WriteCoalescer batch diary with Memory/History into one
        shared BrainStore.save() instead of a second full-brain write.
        """
        with self._brain.lock:
            self._diary_entries = _migrate_entries(self._diary_entries)
            self._diary_entries = self.prune(self._diary_entries)
            self._has_written = True

    def save(self) -> bool:
        # Atomic flush of the CURRENT in-memory diary (entries+synced) for
        # WriteCoalescer: migrate+prune+snapshot+save happen in a single
        # brain.lock acquisition, so an append landing mid-flush can never
        # be overwritten by a stale snapshot-replace (audit 8 I-1). Mirrors
        # Memory.save()/History.save(), whose flush snapshots live state
        # under brain.lock. `synced` is preserved (the old read()+write()
        # round-trip set it back to the same value). Whole-list replace
        # semantics stay in write() for its other callers.
        with self._brain.lock:
            self.prepare_for_flush()
            return self._brain.save()

    def write(self, entries: list, synced: int) -> bool:
        # Whole replace + save under the RLock; brain.save() re-acquires it
        # on the same thread, so snapshot/replace cannot interleave.
        with self._brain.lock:
            converted = _migrate_entries(entries)
            self._diary_entries = list(converted)
            capped = self.prune(converted)
            self._diary_entries = capped
            self._diary_synced = synced
            self._has_written = True
            return self._brain.save()

    def add_diary_entry(self, content: str, timestamp: int = 0, **kwargs) -> bool:
        # Dedup checks + append are one atomic unit under the brain lock,
        # otherwise two threads can both pass dedup for the same content.
        with self._brain.lock:
            # Mirror History's 4000-char cap: heartbeats/replies can be
            # long, and dedup cost is O(content) per existing entry.
            content = (content or "")[:4000]
            entry_hash = calculate_content_hash(content)
            for entry in self._diary_entries:
                if entry.get("hash") == entry_hash:
                    return False
            # Single preparation pass (candidate + entries computed
            # once), then the checks in their established order under
            # the same lock acquisition (atomic with the append).
            prepared = _dedup_features(self._diary_entries)
            norm = content.strip().casefold()
            # Bigram fuzzy dedup
            if _fuzzy_duplicate(norm, _bigram_set(norm), prepared):
                logger.debug("Diary fuzzy dedup skipped entry: '%.60s'", content)
                return False
            first_sentence = _first_sentence(content)
            # SequenceMatcher dedup (catches near-duplicates with different character sets)
            if _sequence_duplicate(first_sentence, prepared):
                logger.debug("Diary sequence dedup skipped entry: '%.60s'", content)
                return False
            # Cooldown dedup (same first sentence within 30 minutes)
            if _cooldown_duplicate(first_sentence, prepared, time.time()):
                logger.debug("Diary cooldown dedup skipped entry: '%.60s'", content)
                return False
            entry: dict = {
                "content": content,
                "timestamp": timestamp if timestamp else time.time(),
                "hash": entry_hash,
            }
            entry.update(kwargs)
            self._diary_entries.append(entry)
            if len(self._diary_entries) > self._max_entries:
                self._diary_entries = self._diary_entries[-self._max_entries:]
            self._has_written = True
            return True

    def get_entries(self) -> list[dict]:
        return self._snapshot()

    def prune(self, entries: list[dict]) -> list[dict]:
        return entries[-self._max_entries:]

    @property
    def _entries(self):
        return self._diary_entries

    def compact(self, max_entries: int = 150) -> None:
        """Compact diary entries when exceeding threshold.

        If there are more entries than max_entries, merge day-clusters:
        - Group entries by their timestamp's date (YYYY-MM-DD)
        - If a day has more than 3 entries, replace with single summary entry
        - Summary format: "Diary: {count} entries from {date}"
        - Summary entry retains earliest timestamp from group
        - Summary hash is based on summary text

        This method is idempotent - repeated calls have same effect after first.
        """
        with self._brain.lock:
            self._compact_locked(max_entries)

    def _compact_locked(self, max_entries: int = 150) -> None:
        # Caller holds brain.lock: grouping + replacement is one atomic unit.
        current_entries = self._diary_entries
        if len(current_entries) <= max_entries:
            return

        # Group entries by date
        entries_by_date = {}
        for entry in current_entries:
            timestamp = entry.get("timestamp", 0)
            if isinstance(timestamp, str):
                try:
                    timestamp = float(timestamp)
                except (ValueError, TypeError):
                    timestamp = 0

            date = _dt.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")
            entries_by_date.setdefault(date, []).append(entry)

        # Build new entries list
        new_entries = []
        for date, day_entries in entries_by_date.items():
            if len(day_entries) <= 3:
                # Keep individual entries
                new_entries.extend(day_entries)
            else:
                # Create summary entry
                earliest_timestamp = min(
                    e.get("timestamp", 0) for e in day_entries
                )
                if isinstance(earliest_timestamp, str):
                    try:
                        earliest_timestamp = float(earliest_timestamp)
                    except (ValueError, TypeError):
                        earliest_timestamp = time.time()

                summary_content = f"Diary: {len(day_entries)} entries from {date}"
                summary_hash = calculate_content_hash(summary_content)

                summary_entry = {
                    "content": summary_content,
                    "timestamp": earliest_timestamp,
                    "hash": summary_hash,
                }
                new_entries.append(summary_entry)

        # Sort by timestamp (oldest first) and ensure we don't exceed max_entries
        new_entries.sort(key=lambda e: e.get("timestamp", 0))
        self._diary_entries = new_entries[-max_entries:] if len(new_entries) > max_entries else new_entries
        self._has_written = True

    def add(self, text: str) -> bool:
        # RLock: add_diary_entry/compact re-acquire on this thread.
        with self._brain.lock:
            result = self.add_diary_entry(text)
            if result and len(self._diary_entries) > self._max_entries * 0.75:
                self.compact()
            return result

    def get(self, key: str) -> dict | None:
        with self._brain.lock:
            for entry in self._entries:
                if entry.get("hash") == key:
                    return self._copy(entry)
            return None

    def set(self, key: str, value) -> bool:
        return self.add(str(value))

    def query(self, filter_fn=None, limit: int = 50) -> list[dict]:
        # Snapshot under the lock; filter_fn runs unlocked on the snapshot.
        entries = []
        for e in self._snapshot():
            entry = {
                "id": e.get("hash", ""),
                "content": e.get("text", e.get("content", "")),
                "timestamp": e.get("timestamp", ""),
            }
            if filter_fn is None or filter_fn(entry):
                entries.append(entry)
        return entries[-limit:] if limit > 0 else []

    def all_entries(self) -> list[dict]:
        with self._brain.lock:
            n = len(self._entries)
        return self.query(limit=n)

    def clear(self) -> None:
        """Remove all diary entries."""
        with self._brain.lock:
            self._diary_entries = []
            self._diary_synced = 0
            self._has_written = True
        self._brain.save()

    def count(self) -> int:
        with self._brain.lock:
            return len(self._entries)
