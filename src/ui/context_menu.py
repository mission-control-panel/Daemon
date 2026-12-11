# src/ui/context_menu.py
import logging
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMenu, QStyle
from PyQt6.QtCore import pyqtSignal, QObject

logger = logging.getLogger(__name__)


class _Signals(QObject):
    quit_requested = pyqtSignal()
    recall_memory = pyqtSignal()
    recall_history = pyqtSignal()
    pin_toggle    = pyqtSignal()
    restart_brain = pyqtSignal()
    thought_log   = pyqtSignal()
    settings_requested = pyqtSignal()
    sleep_toggle = pyqtSignal(bool)
    mute_toggle = pyqtSignal(bool)
    wipe_memory = pyqtSignal()
    observability_requested = pyqtSignal(str)
    talk_requested = pyqtSignal()


class PetContextMenu(QMenu):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.signals = _Signals()

        logger.debug("Context menu created")

        def icon(pixmap):
            style = self.style()
            return style.standardIcon(pixmap) if style is not None else QIcon()

        SP = QStyle.StandardPixmap
        self.addAction(icon(SP.SP_MessageBoxQuestion), "Talk...", self.signals.talk_requested.emit)

        self._pin_action = self.addAction(icon(SP.SP_BrowserReload), "Pin to Screen", lambda checked=False: self.signals.pin_toggle.emit())
        self._pin_action.setCheckable(True)

        self._sleep_action = self.addAction(icon(SP.SP_MediaPause), "Force Sleep", lambda checked: self.signals.sleep_toggle.emit(checked))
        self._sleep_action.setCheckable(True)

        self._mute_action = self.addAction(icon(SP.SP_MediaVolumeMuted), "Mute Voice", lambda checked: self.signals.mute_toggle.emit(checked))
        self._mute_action.setCheckable(True)

        self.addAction(icon(SP.SP_FileDialogDetailedView), "Settings...", self.signals.settings_requested.emit)

        self.addSeparator()

        brain_ops = self.addMenu(icon(SP.SP_MessageBoxInformation), "Brain Ops")
        brain_ops.addAction("What do I remember?", self.signals.recall_memory.emit)
        brain_ops.addAction("Show recent history", self.signals.recall_history.emit)
        brain_ops.addAction("View Brain Scan", self.signals.thought_log.emit)
        brain_ops.addSeparator()
        brain_ops.addAction(icon(SP.SP_DialogRetryButton), "Defibrillate (Restart)", self.signals.restart_brain.emit)
        brain_ops.addAction(icon(SP.SP_TrashIcon), "Lobotomy (Wipe All Data)", self.signals.wipe_memory.emit)

        observability = self.addMenu(icon(SP.SP_ComputerIcon), "Observability")
        observability.addAction(
            "Open Daemon Metrics",
            lambda: self.signals.observability_requested.emit("http://127.0.0.1:4097/metrics"),
        )
        observability.addAction(
            "Open Daemon Health",
            lambda: self.signals.observability_requested.emit("http://127.0.0.1:4097/health"),
        )

        self.addSeparator()

        self.addAction(icon(SP.SP_MessageBoxCritical), "Kill Daemon", self.signals.quit_requested.emit)

    def set_pinned(self, pinned: bool) -> None:
        self._pin_action.setChecked(pinned)

    def set_sleep(self, sleeping: bool) -> None:
        self._sleep_action.setChecked(sleeping)

    def set_muted(self, muted: bool) -> None:
        self._mute_action.setChecked(muted)
