import copy
import json
import logging
import os
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

class BrainStore:
    _instances = {}
    _instances_lock = threading.Lock()

    @staticmethod
    def _canonical(path):
        """Resolved absolute path for `path` (non-normcased, for file I/O)."""
        return str(Path(os.fspath(path)).resolve())

    @classmethod
    def get_instance(cls, path: str = None):
        if path is None:
            from src.constants import BRAIN_PATH, pet_id
            path = BRAIN_PATH.format(pet_id=pet_id) if "{pet_id}" in BRAIN_PATH else BRAIN_PATH
        canonical = cls._canonical(path)
        key = os.path.normcase(canonical)
        with cls._instances_lock:
            inst = cls._instances.get(key)
            if inst is None:
                inst = cls(canonical)
                cls._instances[key] = inst
            return inst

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
                parsed = json.loads(main_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    data = parsed
            except Exception:
                pass

        if data is None and bak_path.exists():
            try:
                parsed = json.loads(bak_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    data = parsed
            except Exception:
                pass

        if isinstance(data, dict):
            self.facts = data.get("facts", {})
            self.diary = data.get("diary", [])
            self.diary_synced = data.get("diary_synced", 0)
            self.history = data.get("history", [])

    def _update_bak(self) -> None:
        # Best-effort, never fatal to save(): refresh .bak from current main
        # only if main parses as a valid brain dict (a corrupt main must not destroy
        # the last-good .bak), via unique tmp + fsync + os.replace so .bak
        # is never truncated in place.
        bak_path = self._path + ".bak"
        bak_tmp = None
        try:
            if not os.path.exists(self._path):
                return
            raw = Path(self._path).read_bytes()
            try:
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError("main is not a brain dict")
            except (ValueError, UnicodeDecodeError):
                logger.warning(
                    "BrainStore main corrupt, preserving existing .bak: %s",
                    self._path,
                )
                return
            self._tmp_counter += 1
            bak_tmp = (
                f"{self._path}.bak.tmp.{os.getpid()}."
                f"{threading.get_ident()}.{self._tmp_counter}"
            )
            with open(bak_tmp, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(bak_tmp, bak_path)
            bak_tmp = None
        except OSError as e:
            logger.warning("BrainStore backup failed: %s", e)
            if bak_tmp is not None:
                try:
                    os.unlink(bak_tmp)
                except OSError:
                    pass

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
                # Refresh .bak from current main before replacing it (never
                # move main away): main exists at every instant.
                self._update_bak()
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
