# tests/ui/test_logo.py
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]


def test_app_icon_assets_exist_and_are_multisize():
    ico = Image.open(ROOT / "assets" / "daemon.ico")
    assert ico.format == "ICO"
    sizes = set(ico.ico.sizes())
    assert (16, 16) in sizes and (256, 256) in sizes  # tray + app sizes
    png = Image.open(ROOT / "assets" / "daemon.png")
    assert png.size == (1024, 1024)
    assert png.mode in ("RGBA", "RGB")


def test_packaged_exe_uses_app_icon():
    spec = (ROOT / "daemon.spec").read_text(encoding="utf-8")
    assert "daemon.ico" in spec


def test_settings_tabs_have_modern_icons(qapp):
    from src.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog()
    for i in range(dialog._tabs.count()):
        assert not dialog._tabs.tabIcon(i).isNull(), dialog._tabs.tabText(i)
    assert not dialog.windowIcon().isNull()


def test_no_vista_standard_pixmap_icons():
    for rel in ("src/ui/context_menu.py", "src/ui/settings_dialog.py"):
        assert "StandardPixmap" not in (ROOT / rel).read_text(encoding="utf-8"), rel


def test_tray_icon_comes_from_logo_asset(safe_pet_window):
    assert not safe_pet_window._tray_icon.icon().isNull()
    pixmap = safe_pet_window._tray_icon.icon().pixmap(32, 32)
    assert pixmap.width() >= 32 and pixmap.height() >= 32  # >= allows Qt DPI scaling
