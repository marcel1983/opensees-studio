"""Define → Masonry Walls: the walls, their doors and windows, and their confinement."""

from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog, QMessageBox

from opensees_studio.commands.masonry import SetMasonryWallsCommand
from opensees_studio.views.controllers.shell import Shell
from opensees_studio.views.dialogs.masonry_walls import MasonryWallsDialog
from opensees_studio.views.i18n import tr


class MasonryController(QObject):
    """Edits ``Project.masonry_walls`` in one undo step; it keeps no state.

    Tools → Draw Wall (``DrawingController.draw_wall``) adds walls on the
    canvas; this is where their sizes, openings and hand-placed columns change.
    """

    def __init__(self, shell: Shell) -> None:
        super().__init__(shell.window)
        self._shell = shell
        self._vm = shell.vm
        self._window = shell.window

    def edit_walls(self) -> None:
        """Define → Masonry Walls."""
        project = self._vm.project
        if project is None:
            return
        dlg = MasonryWallsDialog(project, self._window)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        walls = dlg.walls()
        if walls == list(project.masonry_walls):
            return
        try:
            self._vm.apply_command(SetMasonryWallsCommand(self._vm, walls))
            self._shell.log(f"Masonry walls set: {len(walls)}.")
        except Exception as exc:
            QMessageBox.critical(self._window, tr("Masonry Walls"), str(exc))
