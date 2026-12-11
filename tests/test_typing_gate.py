import pytest
from unittest.mock import MagicMock, patch
from src.ui.pet_window import PetWindow
from PyQt6.QtWidgets import QWidget

pytestmark = pytest.mark.usefixtures("app")


def _window():
    def mock_init(self, *a, **kw):
        QWidget.__init__(self)
    with patch.object(PetWindow, '__init__', mock_init):
        pw = PetWindow()
    pw._typing_buffer = MagicMock()
    pw._typing_buffer.get_context.return_value = "SECRET-TYPING"
    pw._ide_mode = False
    pw._render_coding_mode = False
    return pw


def test_prompt_typing_blocked_outside_ide():
    pw = _window()
    assert pw._prompt_typing() == ""


def test_prompt_typing_allowed_in_ide_mode():
    pw = _window()
    pw._ide_mode = True
    assert "SECRET-TYPING" in pw._prompt_typing()


def test_prompt_typing_allowed_in_coding_mode():
    pw = _window()
    pw._render_coding_mode = True
    assert "SECRET-TYPING" in pw._prompt_typing()
