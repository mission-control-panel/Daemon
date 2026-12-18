# tests/test_settings_dialog.py
from __future__ import annotations
from unittest.mock import patch, MagicMock
from src.ui.settings_dialog import SettingsDialog


class TestSettingsDialog:
    def test_initial_values_from_args(self, app):
        dialog = SettingsDialog(
            pet_scale=1.5, pet_opacity=0.7, pet_speed=0.8, tts_enabled=False,
            tts_rate=180, tts_volume=0.5,
        )
        assert dialog._size_slider.value() == 150
        assert dialog._opacity_slider.value() == 70
        assert dialog._speed_slider.value() == 80
        assert dialog._rate_slider.value() == 180
        assert dialog._volume_slider.value() == 50

    def test_initial_values_defaults(self, app):
        dialog = SettingsDialog()
        assert dialog._size_slider.value() == 100
        assert dialog._opacity_slider.value() == 85
        assert dialog._speed_slider.value() == 100
        assert dialog._voice_checkbox.isChecked() is True
        assert dialog._rate_slider.value() == 220

    def test_ollama_status_label_exists(self, app):
        dialog = SettingsDialog(ollama_status="Status: ready")
        assert dialog._ollama_status_label.text() == "Status: ready"

    def test_slider_ranges(self, app):
        dialog = SettingsDialog()
        assert dialog._size_slider.minimum() == 50
        assert dialog._size_slider.maximum() == 200
        assert dialog._rate_slider.minimum() == 50
        assert dialog._rate_slider.maximum() == 400

    def test_get_values_after_change(self, app):
        dialog = SettingsDialog()
        dialog._size_slider.setValue(120)
        dialog._opacity_slider.setValue(50)
        dialog._speed_slider.setValue(150)
        dialog._voice_checkbox.setChecked(False)
        dialog._rate_slider.setValue(200)
        dialog._volume_slider.setValue(80)
        values = dialog.get_values()
        assert values["pet_scale"] == 1.2
        assert values["pet_opacity"] == 0.5
        assert values["pet_speed_multiplier"] == 1.5
        assert values["tts_enabled"] is False
        assert values["tts_rate"] == 200
        assert values["tts_volume"] == 0.8

    def test_value_changed_signal_emits_on_slider_change(self, app):
        dialog = SettingsDialog()
        emitted = []
        dialog.value_changed.connect(lambda: emitted.append(None))
        dialog._size_slider.setValue(130)
        assert len(emitted) >= 1

    def test_get_values_includes_consent_keys(self, app):
        dialog = SettingsDialog()
        values = dialog.get_values()
        assert values["allow_intrusive_animations"] is True
        assert values["allow_audio_disruptions"] is False
        assert values["allow_browser_redirection"] is False
        assert values["allow_clipboard_hijacking"] is False
        assert values["allow_mouse_interference"] is False
        assert values["allow_window_management"] is False
        assert values["allow_keyboard_injection"] is False
        assert values["allow_log_level_change"] is False

    def test_consent_toggle_changes_get_values(self, app):
        dialog = SettingsDialog()
        dialog._cb_intrusive_animations.setChecked(False)
        dialog._cb_audio_disruptions.setChecked(True)
        dialog._cb_browser_redirection.setChecked(True)
        dialog._cb_window_management.setChecked(True)
        dialog._cb_log_level_change.setChecked(True)
        values = dialog.get_values()
        assert values["allow_intrusive_animations"] is False
        assert values["allow_audio_disruptions"] is True
        assert values["allow_browser_redirection"] is True
        assert values["allow_window_management"] is True
        assert values["allow_log_level_change"] is True
        assert values["allow_clipboard_hijacking"] is False
        assert values["allow_mouse_interference"] is False
        assert values["allow_keyboard_injection"] is False

    def test_feature_toggles_default_enabled_and_persist_values(self, app):
        dialog = SettingsDialog()
        assert all(dialog.get_values()[key] is True for key in (
            "feature_pet_interaction", "feature_memory_sync",
            "feature_code_intelligence", "feature_desktop_interaction",
        ))
        # Removed dead toggles (no runtime consumer) must stay absent.
        assert "feature_activity_tracking" not in dialog.get_values()
        assert "feature_autonomous_behavior" not in dialog.get_values()
        dialog._feature_checkboxes["feature_code_intelligence"].setChecked(False)
        assert dialog.get_values()["feature_code_intelligence"] is False
        assert dialog._tabs.tabText(3) == "Capabilities"

    def test_dialog_resizable_with_minimum_size(self, app):
        dialog = SettingsDialog()
        assert dialog.minimumWidth() >= 500
        assert dialog.maximumWidth() > 10000  # not fixed-size

    def test_capabilities_tab_is_scrollable(self, app):
        from PyQt6.QtWidgets import QScrollArea
        dialog = SettingsDialog()
        assert dialog.findChildren(QScrollArea)

    def test_apply_button_present(self, app):
        from PyQt6.QtWidgets import QDialogButtonBox
        dialog = SettingsDialog()
        boxes = dialog.findChildren(QDialogButtonBox)
        assert boxes and any(
            b.standardButtons() & QDialogButtonBox.StandardButton.Apply for b in boxes
        )

    def test_slider_helpers_merged_and_chattiness_label_wide_enough(self, app):
        from PyQt6.QtWidgets import QLabel
        dialog = SettingsDialog()
        assert not hasattr(dialog, "_make_rate_row")
        assert not hasattr(dialog, "_make_chattiness_row")
        labels = [l for l in dialog.findChildren(QLabel) if l.buddy() is dialog._chattiness_slider]
        assert labels and labels[0].width() >= 70

    def test_sliders_have_buddies_and_tooltips(self, app):
        from PyQt6.QtWidgets import QLabel
        dialog = SettingsDialog()
        for slider in (dialog._size_slider, dialog._opacity_slider, dialog._speed_slider,
                       dialog._rate_slider, dialog._volume_slider, dialog._chattiness_slider):
            assert slider.toolTip()
            assert any(l.buddy() is slider for l in dialog.findChildren(QLabel))
        assert dialog._cb_keyboard_injection.toolTip()

    def test_accent_color_constant_applied(self, app):
        from PyQt6.QtWidgets import QLabel
        from src.ui.settings_dialog import ACCENT_COLOR
        dialog = SettingsDialog()
        assert any(ACCENT_COLOR in (l.styleSheet() or "") for l in dialog.findChildren(QLabel))

    def test_ollama_probe_skipped_when_opencode_selected(self, app, monkeypatch):
        import time
        calls = []
        monkeypatch.setattr("src.ui.settings_dialog.requests.get",
                            lambda *a, **k: calls.append(a))
        dialog = SettingsDialog()  # opencode is default provider
        dialog._refresh_ollama_models()
        time.sleep(0.3)
        assert calls == []

    def test_voice_combo_usable_before_sapi_load(self, app):
        # audit 26: SAPI voices load in background; combo must be usable
        # (Edge voice present) immediately at construction.
        dialog = SettingsDialog()
        assert dialog._voice_combo.currentData() == "en-US-GuyNeural"
        assert dialog.get_values()["tts_voice_id"] == "en-US-GuyNeural"
