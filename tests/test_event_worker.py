import json
import pytest
from unittest.mock import patch, MagicMock
from PyQt6.QtCore import QThread
from src.system.event_worker import EventStreamWorker


@patch('src.system.event_worker.time.sleep')
@patch('src.system.event_worker.logger')
@patch('src.system.event_worker.requests.get')
def test_event_worker_persists_beyond_max_failures(mock_get, mock_logger, mock_sleep):
    """EventStreamWorker should keep retrying after MAX_CONSECUTIVE_FAILURES and recover when source returns.

    Instead of permanently self-disabling after 10 failures, the worker should continue
    retrying with capped exponential backoff (max 15s) until the source recovers.
    """
    call_count = [0]
    worker = EventStreamWorker("http://127.0.0.1:4096")
    error = ConnectionRefusedError("No connection")

    def side_effect(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] < 15:  # More than MAX_CONSECUTIVE_FAILURES (10)
            raise error
        # Succeed after 15 failures
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.iter_lines.return_value = []
        # Stop the worker loop
        worker._running = False
        return mock_resp

    mock_get.side_effect = side_effect

    worker.run()

    # Worker should have persisted beyond max failures and recovered
    assert worker._consecutive_failures == 0, "Should reset failure count on recovery"
    # Should have logged milestone warnings
    warning_calls = [str(c) for c in mock_logger.warning.call_args_list]
    print(f"WARNING calls: {warning_calls}")
    # Check that warnings were emitted about being offline
    assert any("offline" in w for w in warning_calls), \
        f"should log offline warnings, got warnings: {warning_calls}"


@patch('src.system.event_worker.time.sleep')
@patch('src.system.event_worker.requests.get')
def test_event_worker_circuit_breaker_resets_on_success(mock_get, mock_sleep):
    call_count = [0]
    worker = EventStreamWorker("http://127.0.0.1:4096")
    error = ConnectionRefusedError("refused")

    def side_effect(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] < 3:
            raise error
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.iter_lines.return_value = []
        worker._running = False
        return mock_resp

    mock_get.side_effect = side_effect

    worker.run()

    assert worker._consecutive_failures == 0


@patch('src.system.event_worker.time.sleep')
@patch('src.system.event_worker.requests.get')
def test_event_worker_parses_events(mock_get, mock_sleep):
    worker = EventStreamWorker("http://127.0.0.1:4096")

    mock_response = MagicMock()
    mock_response.status_code = 200

    def mock_iter_lines():
        yield b'data: {"type": "filesystem.changed", "data": {"file": "src/main.py", "event": "modified"}}'
        yield b'data: {"type": "shell.ended", "data": {"command": "ls", "exit_code": 7}}'
        worker._running = False

    mock_response.iter_lines.side_effect = lambda: mock_iter_lines()
    mock_get.return_value = mock_response

    edited = []
    completed = []
    worker.file_edited.connect(lambda p: edited.append(p))
    worker.command_completed.connect(lambda cmd, code: completed.append((cmd, code)))

    worker.run()

    assert edited == ["src/main.py"]
    assert completed == [("ls", 7)]
