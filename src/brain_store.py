import copy
import json
import logging
import os
import shutil
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

class BrainStore:
    _instances = {}
    
    @classmethod
    def get_instance(cls, path: str = None):
        if path is None:
            from src.constants import BRAIN_PATH, pet_id
            path = BRAIN_PATH.format(pet_id=pet_id) if "{pet_id}" in BRAIN_PATH else BRAIN_PATH
        if path not in cls._instances:
            cls._instances[path] = cls(path)
        return cls._instances[path]

    def __init__(self, path: str):
        self._path = path
        self.version = 2
        self.facts = {}
        self.diary = []
        self.diary_synced = 0
        self.history = []
        self._lock = threading.RLock()
        self._tmp_counter = 0
        self._load()

    @property
    def lock(self) -> threading.RLock:
        """Per-instance RLock serializing save snapshots/replaces (Task 2 mutators use this)."""
        return self._lock

    def _load(self):
        main_path = Path(self._path)
        bak_path = Path(self._path + ".bak")

        if not main_path.exists() and not bak_path.exists():
            return

        data = None
        if main_path.exists():
            try:
                data = json.loads(main_path.read_text(encoding="utf-8"))
            except Exception:
                pass
                
        if data is None and bak_path.exists():
            try:
                data = json.loads(bak_path.read_text(encoding="utf-8"))
            except Exception:
                pass

        if data:
            self.facts = data.get("facts", {})
            self.diary = data.get("diary", [])
            self.diary_synced = data.get("diary_synced", 0)
            self.history = data.get("history", [])

    def _fsync_dir(self) -> None:
        try:
            fd = os.open(Path(self._path).parent or ".", os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass  # best-effort (e.g. Windows dirs)

    def save(self) -> bool:
        # Whole save under the RLock: serializes replaces so a stale
        # snapshot can never overwrite a newer one; RLock lets a mutator
        # already holding it call save() reentrantly.
        with self._lock:
            tmp_path = None
            try:
                self._tmp_counter += 1
                data = copy.deepcopy({
                    "version": self.version,
                    "facts": self.facts,
                    "diary": self.diary,
                    "diary_synced": self.diary_synced,
                    "history": self.history,
                })
                tmp_path = (
                    f"{self._path}.tmp.{os.getpid()}."
                    f"{threading.get_ident()}.{self._tmp_counter}"
                )
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                    f.flush()
                    os.fsync(f.fileno())
                # Copy (never move) current main to .bak before replacing:
                # main exists at every instant, .bak holds previous good.
                if os.path.exists(self._path):
                    try:
                        shutil.copyfile(self._path, self._path + ".bak")
                    except OSError as e:
                        logger.warning("BrainStore backup failed: %s", e)
                os.replace(tmp_path, self._path)
                tmp_path = None
                self._fsync_dir()
                return True
            except Exception as e:
                logger.error("BrainStore save failed: %s", e)
                if tmp_path is not None:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                return False
