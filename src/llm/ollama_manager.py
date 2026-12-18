# src/llm/ollama_manager.py
from __future__ import annotations
import logging, shutil, threading
from typing import Any
from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal
import requests
from pathlib import Path

logger = logging.getLogger(__name__)

OLLAMA_HEALTH_URL = "http://127.0.0.1:11434/api/tags"
OLLAMA_MAX_RETRIES = 10
OLLAMA_RETRY_INTERVAL_MS = 2000
OLLAMA_KILL_WAIT_MS = 5000
OLLAMA_KEEP_ALIVE = "10m"
OLLAMA_WARM_TIMEOUT_SEC = 30
OLLAMA_UNLOAD_TIMEOUT_SEC = 5


class OllamaManager(QObject):
    status_changed = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    ready = pyqtSignal()

    def __init__(self, modelfile_path: str | Path = "data/Modelfile",
                 model_name: str = "llama3.2-1b-q8:latest",
                 ollama_url: str = "http://127.0.0.1:11434",
                 parent: Any = None):
        super().__init__(parent)
        self._modelfile_path = Path(modelfile_path) if not isinstance(modelfile_path, Path) else modelfile_path
        self._model_name = model_name
        self._ollama_url = ollama_url.strip("/")
        self._process: QProcess | None = None
        self._owns_process = False
        self._health_timer: QTimer | None = None
        self._retry_timer: QTimer | None = None
        self._retries = 0
        self._warming = False
        self._ready = False
        self._stopping = False

    def start(self) -> None:
        self._stopping = False
        self.status_changed.emit("starting")
        if self._is_ollama_running():
            logger.info("Ollama already running on %s", self._ollama_url)
            self._mark_ready()
            self._warm_model_async()
            return
        ollama_path = self._find_ollama()
        if not ollama_path:
            self.error_occurred.emit("ollama_not_found")
            self.status_changed.emit("error")
            return
        self._spawn_serve(ollama_path)

    def stop(self) -> None:
        self._stopping = True
        self._stop_health_timer()
        self._stop_retry_timer()
        self._unload_model()
        if (self._owns_process and self._process
                and self._process.state() != QProcess.ProcessState.NotRunning):
            self._process.terminate()
            if not self._process.waitForFinished(OLLAMA_KILL_WAIT_MS):
                self._process.kill()
                self._process.waitForFinished(2000)
        self._process = None
        self._owns_process = False
        self._ready = False
        self.status_changed.emit("stopped")

    def _unload_model(self) -> None:
        """Release the model while leaving externally managed Ollama running."""
        try:
            resp = requests.post(
                f"{self._ollama_url}/api/generate",
                json={
                    "model": self._model_name,
                    "prompt": "",
                    "stream": False,
                    "keep_alive": 0,
                },
                timeout=OLLAMA_UNLOAD_TIMEOUT_SEC,
            )
            if resp.status_code != 200:
                logger.warning("Ollama model unload failed: HTTP %s", resp.status_code)
            else:
                logger.info("Ollama model %s unloaded", self._model_name)
        except requests.RequestException as exc:
            logger.debug("Ollama model unload skipped: %s", exc)

    def _find_ollama(self) -> str | None:
        path = shutil.which("ollama")
        if path:
            return path
        extra = ["C:\\Program Files\\Ollama\\ollama.exe",
                 "C:\\Program Files (x86)\\Ollama\\ollama.exe"]
        for p in extra:
            if Path(p).exists():
                return p
        return None

    def _is_ollama_running(self) -> bool:
        try:
            resp = requests.get(f"{self._ollama_url}/api/tags", timeout=3)
            if resp.status_code != 200:
                return False
            # /api/tags is the readiness probe.  Empty model lists are valid
            # while Ollama is starting or before the user pulls a model.
            data = resp.json()
            return isinstance(data, dict) and isinstance(data.get("models", []), list)
        except requests.RequestException:
            return False
        except (ValueError, TypeError):
            return False

    def _mark_ready(self) -> None:
        if self._ready:
            return
        self._ready = True
        self._retries = 0  # audit 11: only a proven-ready serve resets the cap
        self.status_changed.emit("ready")
        self.ready.emit()

    def _warm_model(self) -> None:
        try:
            payload = {
                "model": self._model_name,
                "messages": [{"role": "user", "content": "ping"}],
                "stream": False,
                "keep_alive": OLLAMA_KEEP_ALIVE,
                "options": {"num_predict": 1},
            }
            resp = requests.post(
                f"{self._ollama_url}/api/chat",
                json=payload,
                timeout=OLLAMA_WARM_TIMEOUT_SEC,
            )
            if resp.status_code == 200:
                logger.info("Model %s warmed up in memory", self._model_name)
                return
            error = self._classify_error(resp.status_code, resp.text)
            logger.warning("Ollama warm-up failed (%s)", error)
            self.error_occurred.emit(error)
        except requests.exceptions.Timeout:
            logger.warning("Ollama warm-up timed out")
            self.error_occurred.emit("ollama_timeout")
        except requests.RequestException as exc:
            logger.debug("Model warm-up skipped (non-critical): %s", exc)

    @staticmethod
    def _classify_error(status_code: int, text: str) -> str:
        detail = (text or "").lower()
        if "out of memory" in detail or "oom" in detail or "cuda" in detail and "memory" in detail:
            return "ollama_oom"
        if "load" in detail or "model" in detail and ("failed" in detail or "not found" in detail):
            return "ollama_load_failed"
        if status_code in (408, 504):
            return "ollama_timeout"
        if status_code in (502, 503):
            return "ollama_unavailable"
        return "ollama_error"

    def _warm_model_async(self) -> None:
        """Warm the model off the caller's thread so the UI never blocks."""
        if self._warming:
            return
        self._warming = True
        def _run() -> None:
            try:
                self._warm_model()
            finally:
                self._warming = False
        threading.Thread(target=_run, daemon=True).start()

    def _spawn_serve(self, ollama_path: str) -> None:
        # audit 11: stop a prior spawn's process/timer before replacing them,
        # else orphans accumulate and stale finished signals double-retry.
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            try:
                self._process.finished.disconnect()
            except TypeError:
                pass
            self._process.terminate()
            if not self._process.waitForFinished(2000):
                self._process.kill()
                self._process.waitForFinished(2000)
        self._process = QProcess(self)
        self._owns_process = True
        self._process.setProgram(ollama_path)
        self._process.setArguments(["serve"])
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.ForwardedChannels)
        self._process.started.connect(lambda: logger.info("ollama serve started"))
        self._process.finished.connect(self._on_process_finished)
        self._process.start()
        self._start_health_check()

    def _start_health_check(self) -> None:
        # audit 11: never reset _retries here (defeated the <3 respawn cap);
        # stop any prior timer instead of leaking it.
        self._stop_health_timer()
        self._health_timer = QTimer(self)
        self._health_timer.timeout.connect(self._check_health)
        self._health_timer.start(OLLAMA_RETRY_INTERVAL_MS)

    def _stop_health_timer(self) -> None:
        if self._health_timer:
            self._health_timer.stop()
            self._health_timer = None

    def _stop_retry_timer(self) -> None:
        if self._retry_timer:
            self._retry_timer.stop()
            self._retry_timer = None

    def _check_health(self) -> None:
        if self._is_ollama_running():
            self._stop_health_timer()
            self._mark_ready()
            self._warm_model_async()
            return
        self._retries += 1
        if self._retries >= OLLAMA_MAX_RETRIES:
            self._stop_health_timer()
            self.error_occurred.emit("ollama_serve_timeout")
            self.status_changed.emit("error")

    def _on_process_finished(self, exit_code: int, exit_status) -> None:
        if self._stopping:
            return
        logger.warning("ollama serve exited with code %d", exit_code)
        self._ready = False
        self.status_changed.emit("stopped")
        if exit_code != 0:
            self._retry_or_error()

    def _retry_or_error(self) -> None:
        if self._retries < 3:
            self._retries += 1
            # Cancellable instance timer: stop() can cancel a pending respawn,
            # unlike a static QTimer.singleShot which would revive the serve
            # after teardown (orphaned subprocess).
            self._stop_retry_timer()
            self._retry_timer = QTimer(self)
            self._retry_timer.setSingleShot(True)
            self._retry_timer.timeout.connect(self._respawn)
            self._retry_timer.start(5000)
        else:
            self.error_occurred.emit("ollama_crashed")
            self.status_changed.emit("error")

    def _respawn(self) -> None:
        self._retry_timer = None
        if self._stopping or self._ready:
            return
        self.start()
