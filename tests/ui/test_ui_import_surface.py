# tests/ui/test_import_surface.py
"""Verify that src.ui re-exports match the canonical implementation modules."""

from __future__ import annotations

from src.ui import (
    DataViewerDialog,
    PetContextMenu,
    PetRenderer,
    PetWindow,
    SettingsDialog,
    ThoughtLogDialog,
)
from src.ui.context_menu import PetContextMenu as ImplPetContextMenu
from src.ui.data_viewer_dialog import DataViewerDialog as ImplDataViewerDialog
from src.ui.pet_renderer import PetRenderer as ImplPetRenderer
from src.ui.pet_window import PetWindow as ImplPetWindow
from src.ui.settings_dialog import SettingsDialog as ImplSettingsDialog
from src.ui.thought_log_dialog import ThoughtLogDialog as ImplThoughtLogDialog


def test_ui_package_exports_current_widgets():
    assert PetContextMenu is ImplPetContextMenu
    assert DataViewerDialog is ImplDataViewerDialog
    assert PetRenderer is ImplPetRenderer
    assert PetWindow is ImplPetWindow
    assert SettingsDialog is ImplSettingsDialog
    assert ThoughtLogDialog is ImplThoughtLogDialog
