"""Help → Connect AI Assistant: the line that lets an assistant use this program."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject

from opensees_studio.views.controllers.shell import Shell


class AssistantController(QObject):
    """Opens the window. It needs no project and keeps no state."""

    def __init__(self, shell: Shell) -> None:
        super().__init__(shell.window)
        self._shell = shell

    def connect_assistant(self) -> None:
        """Help → Connect AI Assistant."""
        from opensees_studio.views.dialogs.connect_assistant import ConnectAssistantDialog

        path = self._shell.vm.path
        folder = Path(path).resolve().parent if path is not None else None
        ConnectAssistantDialog(folder, self._shell.window).exec()
