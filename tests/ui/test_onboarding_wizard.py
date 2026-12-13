# tests/ui/test_onboarding_wizard.py
from src.ui.context_menu import PetContextMenu
from src.ui.onboarding_wizard import (
    OnboardingWizard,
    mark_onboarding_done,
    should_show_onboarding,
)


def test_should_show_only_on_fresh_first_run(tmp_path):
    marker = tmp_path / "onboarding_done"
    assert should_show_onboarding(config_was_fresh=True, marker_path=marker) is True
    assert should_show_onboarding(config_was_fresh=False, marker_path=marker) is False
    mark_onboarding_done(marker)
    assert should_show_onboarding(config_was_fresh=True, marker_path=marker) is False


def test_wizard_defaults(qapp):
    wiz = OnboardingWizard()
    values = wiz.get_values()
    assert values["LLM_PROVIDER"] == "opencode"
    assert values["allow_intrusive_animations"] is True
    assert values["allow_keyboard_injection"] is False  # tier 3 off by default
    assert values["allow_clipboard_hijacking"] is False


def test_wizard_values_after_ollama_and_consent_change(qapp):
    wiz = OnboardingWizard()
    wiz._ollama_radio.setChecked(True)
    wiz._ollama_url_edit.setText("http://127.0.0.1:11434")
    wiz._ollama_model_edit.setText("qwen3:8b")
    wiz._consent_checkboxes["allow_keyboard_injection"].setChecked(True)
    values = wiz.get_values()
    assert values["LLM_PROVIDER"] == "ollama"
    assert values["OLLAMA_URL"] == "http://127.0.0.1:11434"
    assert values["OLLAMA_MODEL"] == "qwen3:8b"
    assert values["allow_keyboard_injection"] is True


def test_context_menu_has_setup_wizard(qapp):
    menu = PetContextMenu()
    texts = [a.text() for a in menu.actions()]
    assert "Setup Wizard..." in texts
    wizard = menu.addAction  # keep linters quiet; assert signal exists below
    emitted = []
    menu.signals.setup_wizard.connect(lambda: emitted.append(True))
    action = next(a for a in menu.actions() if a.text() == "Setup Wizard...")
    action.trigger()
    assert emitted == [True]
    menu.deleteLater()
