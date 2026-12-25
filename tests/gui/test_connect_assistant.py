"""Help → Connect AI Assistant."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication

from opensees_studio.views.dialogs import connect_assistant
from opensees_studio.views.dialogs.connect_assistant import ConnectAssistantDialog
from opensees_studio.views.main_window import MainWindow

pytestmark = pytest.mark.gui


def test_it_copies_the_text_of_the_chosen_assistant(qtbot, tmp_path: Path) -> None:
    dialog = ConnectAssistantDialog(tmp_path)
    qtbot.addWidget(dialog)
    dialog.read_only.setChecked(True)
    dialog.copy_button.click()
    copied = json.loads(QGuiApplication.clipboard().text())
    arguments = copied["mcpServers"]["opensees-studio"]["args"]
    assert arguments[-3:] == ["--folder", str(tmp_path.resolve()), "--read-only"]

    dialog.client.setCurrentIndex(dialog.client.findData("claude_code"))
    assert dialog.text.toPlainText().startswith("claude mcp add")
    assert "terminal" in dialog.steps.text()


def test_it_needs_a_folder_and_the_package(qtbot, tmp_path: Path, monkeypatch) -> None:
    dialog = ConnectAssistantDialog(tmp_path)
    qtbot.addWidget(dialog)
    assert dialog.copy_button.isEnabled()
    dialog.folder.setText(str(tmp_path / "nowhere"))
    assert not dialog.copy_button.isEnabled()
    assert dialog.text.toPlainText() == ""
    monkeypatch.setattr(connect_assistant, "server_available", lambda: False)
    dialog.folder.setText(str(tmp_path))
    assert not dialog.copy_button.isEnabled()


def test_the_command_opens_it_without_a_project(qtbot, monkeypatch) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    opened: list[str] = []
    monkeypatch.setattr(
        ConnectAssistantDialog, "exec", lambda self: opened.append(self.folder.text())
    )
    action = window.action("help.connect_assistant")
    assert action.isEnabled()
    action.trigger()
    assert len(opened) == 1
