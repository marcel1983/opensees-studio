"""Put an update from Revit into the open project, in one undo step."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from opensees_studio.commands.base import ProjectCommand, restore_project, snapshot_project

if TYPE_CHECKING:
    from opensees_studio.core import Project
    from opensees_studio.viewmodels import ProjectViewModel


class UpdateFromRevitCommand(ProjectCommand):
    """Give the project the contents of ``updated`` (``services.revit_update``)."""

    def __init__(self, vm: ProjectViewModel, updated: Project) -> None:
        super().__init__(vm, "Update from Revit")
        self._after = snapshot_project(updated)
        self._before: dict[str, Any] | None = None

    def redo(self) -> None:
        self._before = snapshot_project(self.project)
        # The project gets copies: what is edited in it later must not reach this step.
        restore_project(self.project, deepcopy(self._after))
        self._notify()

    def undo(self) -> None:
        if self._before is not None:
            restore_project(self.project, self._before)
        self._notify()
