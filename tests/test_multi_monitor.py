"""U2 multi-monitor roaming: union_rect helper + PetWindow geometry wiring."""
from unittest.mock import patch

import pytest
from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication

from src.constants import PET_WIDTH, INPUT_WIDTH
from src.ui.pet_window import PetWindow, union_rect


# --- pure helper -----------------------------------------------------------

def test_union_single_rect():
    r = union_rect([QRect(0, 0, 1920, 1080)])
    assert (r.left(), r.top(), r.right(), r.bottom()) == (0, 0, 1919, 1079)


def test_union_overlap():
    r = union_rect([QRect(0, 0, 1920, 1080), QRect(1920, 0, 1280, 1024)])
    assert (r.left(), r.right(), r.bottom()) == (0, 3199, 1079)


def test_union_negative_x_monitor_left_of_primary():
    # Monitor left of primary has negative global x (classic Qt/Win layout).
    r = union_rect([QRect(0, 0, 1920, 1080), QRect(-1920, 0, 1920, 1080)])
    assert r.left() == -1920 and r.right() == 1919 and r.width() == 3840


def test_union_negative_y_monitor_above():
    r = union_rect([QRect(0, 0, 1920, 1080), QRect(0, -1080, 1920, 1080)])
    assert r.top() == -1080 and r.bottom() == 1079


def test_union_disjoint_with_gap_is_bounding_box():
    r = union_rect([QRect(0, 0, 100, 100), QRect(500, 300, 100, 100)])
    assert (r.left(), r.top(), r.right(), r.bottom()) == (0, 0, 599, 399)


def test_union_empty_is_empty_rect():
    assert union_rect([]).isEmpty()


def test_union_accepts_xywh_tuples():
    r = union_rect([(0, 0, 1920, 1080), (-1920, 20, 1920, 1040)])
    assert (r.left(), r.top(), r.right(), r.bottom()) == (-1920, 0, 1919, 1079)


# --- wiring via safe_pet_window --------------------------------------------

class _FakeScreen:
    def __init__(self, geom, avail=None):
        self._geom = geom
        self._avail = avail if avail is not None else geom

    def geometry(self):
        return QRect(self._geom)

    def availableGeometry(self):
        return QRect(self._avail)

    def devicePixelRatio(self):
        return 1.0


# Two monitors: left (negative x, own taskbar) + primary (right).
FAKE_SCREENS = [
    _FakeScreen(QRect(-1920, 0, 1920, 1080), QRect(-1920, 0, 1920, 1032)),
    _FakeScreen(QRect(0, 0, 2560, 1440), QRect(0, 0, 2560, 1392)),
]


def _patched_screens():
    return patch.object(QApplication, "screens", staticmethod(lambda: FAKE_SCREENS))


def test_screen_rect_is_local_union(safe_pet_window):
    win = safe_pet_window
    with _patched_screens():
        win._on_screen_geometry_changed()
    sr = win._screen_rect
    # Local coords: origin pinned at union top-left, size = union available size.
    assert (sr.left(), sr.top()) == (0, 0)
    assert sr.width() == 1920 + 2560
    assert sr.height() == 1392  # union available height (primary minus taskbar)
    # Window itself spans the full (non-available) union in global coords.
    assert win.geometry().left() == -1920
    assert win.geometry().width() == 1920 + 2560


def test_screen_change_shifts_pet_to_keep_global_pos(safe_pet_window):
    win = safe_pet_window
    win._union_origin = win.geometry().topLeft()
    win._pet_x, win._pet_y = 100, 50
    with _patched_screens():
        win._on_screen_geometry_changed()
    # Global pet pos preserved: local x grows by the 1920px the
    # window origin moved left.
    assert win._pet_x == 100 + 1920
    assert win._pet_y == 50


def test_perimeter_clamps_to_union_not_primary(safe_pet_window):
    win = safe_pet_window
    win._screen_rect = QRect(0, 0, 4480, 1440)
    win._perimeter_edge = "bottom"
    win._perimeter_facing = "right"
    win._pet_x = 4480 - PET_WIDTH + 5  # past the union edge
    win._pet_y = 100
    with patch("src.ui.pet_window.random.random", return_value=0.99):
        win._tick_perimeter()
    assert win._pet_rect().right() == 4480 - 1  # scaled rect right == scr.right()
    assert win._perimeter_edge == "right"


def test_logical_window_rect_is_local_to_union(safe_pet_window):
    """_get_logical_window_rect must return LOCAL coords (union-origin-relative),
    matching _pet_x/_pet_y, not global logical coords."""
    from PyQt6.QtCore import QPoint
    win = safe_pet_window
    win._union_origin = QPoint(-1920, 0)
    win._scale = 1.0
    # Foreground window physically on the left monitor: global (-1500,100)-(-500,600)
    with patch("src.system.active_window.get_window_rect",
               return_value=(-1500, 100, -500, 600)):
        rect = win._get_logical_window_rect()
    assert rect == (420, 100, 1420, 600)


def test_screen_refresh_clamp_keeps_scaled_rect_on_screen(safe_pet_window):
    """T5 refresh clamp must use the scaled rect, not unscaled PET dims."""
    win = safe_pet_window
    win._pet_scale = 2.0
    win._pet_x, win._pet_y = 99999, 99999
    with _patched_screens():
        win._on_screen_geometry_changed()
    assert win._pet_rect().right() == win._screen_rect.right()
    assert win._pet_rect().bottom() == win._screen_rect.bottom()


def test_input_field_x_clamps_to_union(safe_pet_window):
    win = safe_pet_window
    win._screen_rect = QRect(0, 0, 4480, 1440)
    win._pet_x = 4400
    assert win._compute_input_field_x() == 4480 - INPUT_WIDTH
