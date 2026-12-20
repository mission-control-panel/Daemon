import json
import time
import requests
import logging
from PyQt6.QtCore import QThread, pyqtSignal

from src.config import DEFAULT_SERVER_URL
from src.opencode_serve_manager import server_auth_headers

logger = logging.getLogger(__name__)


class EventStreamWorker(QThread):
    MAX_CONSECUTIVE_FAILURES = 10

    command_completed = pyqtSignal(str, int)
    file_edited = pyqtSignal(str)
    auth_failed = pyqtSignal()
    stream_offline = pyqtSignal()
    stream_recovered = pyqtSignal()

    def __init__(self, server_url: str = DEFAULT_SERVER_URL):
        super().__init__()
        self.server_url = server_url
        self._running = True
        self._response = None
        self._consecutive_failures = 0
        self._auth_failures = 0

    def run(self):
        backoff = 3
        was_offline = False
        while self._running:
            try:
                self._response = requests.get(f"{self.server_url}/api/event", headers=server_auth_headers(), stream=True, timeout=60)
                if self._response.status_code in (401, 403):
                    # Transient during boot: the worker starts before the daemon
                    # spawns opencode serve (and its password), and a respawn
                    # rotates the password. Retry on a separate counter so a
                    # slow respawn cannot trip the offline circuit breaker;
                    # give up only after 20 consecutive auth failures (~1 min).
                    self._auth_failures += 1
                    self.auth_failed.emit()
                    if self._auth_failures > 20:
                        logger.error("EventStreamWorker auth failure persists (HTTP %d); disabling",
                                     self._response.status_code)
                        self._running = False
                        break
                    logger.warning(
                        "EventStreamWorker auth failure (HTTP %d); retrying in 3s",
                        self._response.status_code,
                    )
                    was_offline = True
                    time.sleep(3)
                    continue
                self._response.raise_for_status()
                if was_offline:
                    logger.info("EventStreamWorker connection recovered")
                    was_offline = False
                backoff = 3
                self._consecutive_failures = 0
                self._auth_failures = 0
                self.stream_recovered.emit()
                from src.observability import update_event_stream_state
                update_event_stream_state(True)
                for line in self._response.iter_lines():
                    if not self._running:
                        break
                    if line:
                        decoded = line.decode('utf-8')
                        if decoded.startswith('data: '):
                            try:
                                event_data = json.loads(decoded[6:])
                                self._handle_event(event_data)
                            except json.JSONDecodeError as e:
                                logger.warning("Failed to parse SSE JSON: %s", e)
            except Exception as e:
                if self._running:
                    self._consecutive_failures += 1
                    was_offline = True
                    if self._consecutive_failures == 1 or self._consecutive_failures in (3, 5, 8):
                        logger.warning(
                            "EventStreamWorker offline (failure %d/%d); retrying in %ds",
                            self._consecutive_failures,
                            self.MAX_CONSECUTIVE_FAILURES,
                            backoff,
                        )
                        self.stream_offline.emit()
                        from src.observability import update_event_stream_state, record_event_stream_retry
                        update_event_stream_state(False)
                        record_event_stream_retry()
                    elif self._consecutive_failures in (20, 50):
                        logger.info(
                            "EventStreamWorker offline (failure %d/%d); retrying in %ds",
                            self._consecutive_failures,
                            self.MAX_CONSECUTIVE_FAILURES,
                            backoff,
                        )
                        self.stream_offline.emit()
                        from src.observability import update_event_stream_state, record_event_stream_retry
                        update_event_stream_state(False)
                        record_event_stream_retry()
                    time.sleep(backoff)
                    backoff = min(backoff * 2, 15)
            finally:
                if self._response is not None:
                    try:
                        self._response.close()
                    except Exception:
                        pass
                    self._response = None

    def _handle_event(self, data: dict):
        # opencode v2 events: {"type": "session.text.delta", "data": {...}}.
        # There is no LSP diagnostics event in v2 (lsp_* signals stay defined
        # but never fire); filesystem.changed replaces the v1 file-edited event.
        etype = data.get("type", "")
        payload = data.get("data") or data.get("properties") or {}
        if not isinstance(payload, dict):
            payload = {}
        if etype == "filesystem.changed":
            fp = payload.get("file") or payload.get("filepath") or payload.get("path")
            if fp:
                self.file_edited.emit(str(fp))
        elif etype == "shell.ended":
            exit_code = payload.get("exit_code") or payload.get("exitCode") or 0
            self.command_completed.emit(str(payload.get("command", "")), int(exit_code))

    def stop(self):
        self._running = False
        if self._response:
            try:
                self._response.close()
            except Exception:
                pass
        self.wait()