# tests/ui/test_context_menu.py
from src.ui.context_menu import PetContextMenu


def _all_actions(menu):
    out = []
    for action in menu.actions():
        out.append(action)
        if action.menu() is not None:
            out.extend(_all_actions(action.menu()))
    return out


def test_talk_action_present_and_signalled(qapp):
    menu = PetContextMenu()
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts[0].startswith("Talk")  # primary interaction, first entry
    emitted = []
    menu.signals.talk_requested.connect(lambda: emitted.append(True))
    menu.actions()[0].trigger()
    assert emitted == [True]
    menu.deleteLater()


def test_no_emoji_or_manual_submenu_arrow(qapp):
    menu = PetContextMenu()
    for action in _all_actions(menu):
        assert "▸" not in action.text()
        assert not any(ord(ch) > 0x2000 for ch in action.text()), action.text()
    menu.deleteLater()


def test_main_actions_have_icons(qapp):
    menu = PetContextMenu()
    by_text = {a.text(): a for a in menu.actions() if not a.isSeparator()}
    for needle in ("Talk", "Pin", "Force", "Mute", "Settings", "Kill"):
        action = next(a for t, a in by_text.items() if t.startswith(needle))
        assert not action.icon().isNull(), needle
    menu.deleteLater()


def test_tray_reuses_pet_context_menu(safe_pet_window):
    assert safe_pet_window._tray_icon.contextMenu() is safe_pet_window._context_menu


def test_wipe_memory_asks_once(safe_pet_window, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    calls = []

    def fake_warning(*args, **kwargs):
        calls.append(1)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "warning", staticmethod(fake_warning))
    safe_pet_window._memory.remember("wipe_probe", "secret fact")
    safe_pet_window._refresh_rag_records()
    assert safe_pet_window._rag_retriever._records  # seeded into RAG index
    safe_pet_window._on_wipe_memory()
    assert len(calls) == 1
    assert safe_pet_window._rag_records() == []
    assert safe_pet_window._rag_retriever._records == []
