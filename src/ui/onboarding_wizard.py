# src/ui/onboarding_wizard.py
"""First-run setup wizard (provider + consent tiers), reopenable from the menu.

Shows only when the config file was freshly created from the template and
the marker file is absent, so existing installs are never interrupted.
Finishing writes the same flat values dict SettingsDialog produces, so
PetWindow._save_settings applies it unchanged.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QCheckBox, QGroupBox, QLabel, QLineEdit, QRadioButton,
    QVBoxLayout, QWizard, QWizardPage,
)


def marker_path() -> Path:
    from src.config import config_file_path

    return config_file_path().parent / "onboarding_done"


def should_show_onboarding(config_was_fresh: bool, marker_path: Path | None = None) -> bool:
    marker = marker_path if marker_path is not None else globals()["marker_path"]()
    return bool(config_was_fresh) and not marker.exists()


def mark_onboarding_done(path: Path | None = None) -> None:
    target = path if path is not None else marker_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("done\n", encoding="utf-8")


class OnboardingWizard(QWizard):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Welcome to Daemon")
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        icon_path = Path(__file__).resolve().parent.parent.parent / "assets" / "daemon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        # --- Page 1: provider ---
        page1 = QWizardPage()
        layout1 = QVBoxLayout(page1)
        layout1.addWidget(QLabel("Choose your LLM provider. You can change this later in Settings → Connections."))
        self._opencode_radio = QRadioButton("opencode serve (runs coding agents locally)")
        self._opencode_radio.setChecked(True)
        self._ollama_radio = QRadioButton("Ollama (local models)")
        layout1.addWidget(self._opencode_radio)
        layout1.addWidget(self._ollama_radio)
        self._ollama_url_edit = QLineEdit("http://127.0.0.1:11434")
        self._ollama_model_edit = QLineEdit("llama3.2-1b-q8:latest")
        for label_text, edit in (("Ollama URL:", self._ollama_url_edit),
                                 ("Ollama model:", self._ollama_model_edit)):
            lbl = QLabel(label_text)
            lbl.setBuddy(edit)
            layout1.addWidget(lbl)
            layout1.addWidget(edit)
        self._ollama_radio.toggled.connect(
            lambda checked: [w.setEnabled(checked) for w in (self._ollama_url_edit, self._ollama_model_edit)]
        )
        self._ollama_url_edit.setEnabled(False)
        self._ollama_model_edit.setEnabled(False)
        layout1.addStretch()
        self.addPage(page1)
        page1.setTitle("LLM Provider")

        # --- Page 2: consent tiers ---
        page2 = QWizardPage()
        layout2 = QVBoxLayout(page2)
        layout2.addWidget(QLabel("What may Daemon (via its MCP tools) do on this machine? Tier 1 is safe; 2–3 are opt-in."))
        tier_specs = (
            ("Tier 1: Passive (low risk)", (
                ("allow_intrusive_animations", "Allow intrusive animations", True),
            )),
            ("Tier 2: Workflow interference (medium risk)", (
                ("allow_audio_disruptions", "Allow audio disruptions", False),
                ("allow_browser_redirection", "Allow browser redirection", False),
                ("allow_log_level_change", "Allow log level change", False),
            )),
            ("Tier 3: OS write access (high risk)", (
                ("allow_clipboard_hijacking", "Allow clipboard hijacking", False),
                ("allow_mouse_interference", "Allow mouse interference", False),
                ("allow_keyboard_injection", "Allow keyboard injection", False),
                ("allow_window_management", "Allow window management", False),
            )),
        )
        self._consent_checkboxes: dict[str, QCheckBox] = {}
        for group_title, boxes in tier_specs:
            group = QGroupBox(group_title)
            glayout = QVBoxLayout(group)
            for key, text, checked in boxes:
                cb = QCheckBox(text)
                cb.setChecked(checked)
                glayout.addWidget(cb)
                self._consent_checkboxes[key] = cb
            layout2.addWidget(group)
        layout2.addStretch()
        self.addPage(page2)
        page2.setTitle("Boundaries")

        # --- Page 3: finish ---
        page3 = QWizardPage()
        layout3 = QVBoxLayout(page3)
        self._summary_label = QLabel("Done — click Finish to save. You can change everything later in Settings.")
        layout3.addWidget(self._summary_label)
        layout3.addStretch()
        self.addPage(page3)
        page3.setTitle("Finish")
        self.currentIdChanged.connect(self._refresh_summary)

        self.resize(520, 420)

    def _refresh_summary(self, _page_id: int) -> None:
        provider = "Ollama" if self._ollama_radio.isChecked() else "opencode serve"
        self._summary_label.setText(
            f"Provider: {provider}\n\nClick Finish to save. You can change everything later in Settings."
        )

    def get_values(self) -> dict:
        return {
            "LLM_PROVIDER": "ollama" if self._ollama_radio.isChecked() else "opencode",
            "OLLAMA_URL": self._ollama_url_edit.text(),
            "OLLAMA_MODEL": self._ollama_model_edit.text(),
            **{key: cb.isChecked() for key, cb in self._consent_checkboxes.items()},
        }
