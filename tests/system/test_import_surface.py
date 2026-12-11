from src.system import (
    APMWorker,
    ClickThroughManager,
    EventStreamWorker,
    ScreenReader,
    TTSWorker,
    TypingBuffer,
    get_active_window_title,
    normalize_window_title,
)
from src.system.apm_worker import APMWorker as ImplAPMWorker
from src.system.click_through import ClickThroughManager as ImplClickThroughManager
from src.system.event_worker import EventStreamWorker as ImplEventStreamWorker
from src.system.screen_reader import ScreenReader as ImplScreenReader
from src.system.tts_worker import TTSWorker as ImplTTSWorker
from src.system.typing_buffer import TypingBuffer as ImplTypingBuffer
from src.system.active_window import (
    get_active_window_title as impl_get_active_window_title,
    normalize_window_title as impl_normalize_window_title,
)

def test_system_package_exports_current_services():
    assert APMWorker is ImplAPMWorker
    assert ClickThroughManager is ImplClickThroughManager
    assert EventStreamWorker is ImplEventStreamWorker
    assert ScreenReader is ImplScreenReader
    assert TTSWorker is ImplTTSWorker
    assert TypingBuffer is ImplTypingBuffer
    assert get_active_window_title is impl_get_active_window_title
    assert normalize_window_title is impl_normalize_window_title