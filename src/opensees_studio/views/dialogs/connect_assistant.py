"""Help → Connect AI Assistant: choose the folder, copy the text into the assistant."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.services.assistant_config import CLIENTS, client_text, server_available
from opensees_studio.views.i18n import tr
from opensees_studio.views.screen_fit import FittedDialog, MessageArea

FOLDER_KEY = "assistant/folder"


class ConnectAssistantDialog(FittedDialog):
    """The folder and the permissions of the connection, and the text to paste."""

    def __init__(self, folder: Path | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connect AI Assistant")
        self.setProperty(TOPIC_PROPERTY, "help.connect_assistant")
        layout = QVBoxLayout(self)
        intro = QLabel(
            "An AI assistant on this computer (Claude, VS Code, Cursor…) can create, analyse "
            "and check projects with OpenSees Studio. Choose the folder it may use, copy the "
            "text below and paste it in the assistant's settings."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.client = QComboBox()
        for key, name in CLIENTS.items():
            self.client.addItem(tr(name), userData=key)
        form.addRow("Assistant:", self.client)
        self.folder = QLineEdit(str(folder or self._last_folder()))
        browse = QPushButton("Browse…")
        browse.setAutoDefault(False)
        browse.clicked.connect(self._on_browse)
        row = QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(browse)
        form.addRow("Project folder:", row)
        self.read_only = QCheckBox("Read only: it saves and exports nothing")
        form.addRow("", self.read_only)
        layout.addLayout(form)

        self.steps = QLabel()
        self.steps.setWordWrap(True)
        layout.addWidget(self.steps)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.text, 1)
        warning = QLabel(
            "The assistant reads and writes only in that folder. What it reads is sent to its "
            "provider. Review its models and results as you would anybody else's."
        )
        warning.setWordWrap(True)
        layout.addWidget(warning)
        self.message = MessageArea()
        layout.addWidget(self.message)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.copy_button = QPushButton("Copy")
        self.copy_button.setDefault(True)
        self.copy_button.clicked.connect(self._on_copy)
        buttons.addButton(self.copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.client.currentIndexChanged.connect(self._refresh)
        self.folder.textChanged.connect(self._refresh)
        self.read_only.toggled.connect(self._refresh)
        self._refresh()
        self.resize(700, 560)

    @staticmethod
    def _last_folder() -> str:
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        return str(QSettings().value(FOLDER_KEY, "") or documents)

    def _on_browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr("Project folder"), self.folder.text())
        if chosen:
            self.folder.setText(chosen)

    def _steps_text(self, client: str) -> str:
        if client == "claude_desktop":
            return tr(
                "In Claude Desktop: Settings → Developer → Edit Config. Paste this in the file "
                "that opens (if it already has mcpServers, add only the opensees-studio entry "
                "there), save it, quit Claude Desktop completely and open it again."
            )
        if client == "claude_code":
            return tr("Run this line in a terminal, then start Claude Code.")
        if client == "vscode":
            return tr(
                "In VS Code: Command Palette → MCP: Open User Configuration. Paste this in "
                "mcp.json (if it already has servers, add only the opensees-studio entry there)."
            )
        return tr("Paste this in the assistant's MCP settings.")

    def _refresh(self) -> None:
        client = str(self.client.currentData())
        self.steps.setText(self._steps_text(client))
        folder = self.folder.text().strip()
        found = bool(folder) and Path(folder).is_dir()
        self.message.clear_message()
        if not server_available():
            self.message.show_message(
                tr(
                    "This installation lacks the 'mcp' package: install it with "
                    'pip install "mcp>=2.4,<3".'
                ),
                "warning",
            )
        elif not found:
            self.message.show_message(tr("Choose a folder that exists."), "warning")
        self.copy_button.setEnabled(found and server_available())
        self.text.setPlainText(
            client_text(client, Path(folder).resolve(), read_only=self.read_only.isChecked())
            if found
            else ""
        )

    def _on_copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        QSettings().setValue(FOLDER_KEY, self.folder.text().strip())
        self.message.show_message(tr("Copied."), "info")
