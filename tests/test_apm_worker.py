import time as _time

import pytest

pytestmark = pytest.mark.usefixtures("app")


def test_apm_does_not_saturate_at_600(monkeypatch):
    # audit 28: deques held window*10 events (~600 at a 60s window), so
    # counted APM capped at 600/min no matter how fast the user acts.
    from src.system.apm_worker import APMWorker
    from src.constants import APM_WINDOW_SECONDS

    now = _time.monotonic()
    monkeypatch.setattr(_time, "monotonic", lambda: now)
    worker = APMWorker()
    for _ in range(1500):
        worker._record("key")
    expected = int(1500 / (APM_WINDOW_SECONDS / 60))
    assert expected > 600  # sanity: this test only bites above the old cap
    assert worker.keystrokes_per_minute == expected
