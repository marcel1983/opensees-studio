"""Put the generated hinges of the concrete members in the model, or take them out."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opensees_studio.commands.base import ProjectCommand
from opensees_studio.core.design.settings import DesignSettings

if TYPE_CHECKING:
    from opensees_studio.services.hinge_model import HingePlan
    from opensees_studio.viewmodels import ProjectViewModel


class ApplyHingePlanCommand(ProjectCommand):
    """Swap the materials, sections and elements for those of a plan, with its settings."""

    def __init__(
        self,
        vm: ProjectViewModel,
        plan: HingePlan,
        text: str,
        design: DesignSettings | None = None,
    ) -> None:
        super().__init__(vm, text)
        project = self.project
        self._after = (plan.materials, plan.sections, plan.elements)
        self._before: tuple[list[Any], ...] = (
            list(project.materials),
            list(project.sections),
            list(project.elements),
        )
        self._design = (project.design, design if design is not None else project.design)

    def _set(self, lists: tuple[list[Any], ...], design: DesignSettings | None) -> None:
        project = self.project
        project.materials[:], project.sections[:], project.elements[:] = lists
        project.design = design
        self._notify()

    def redo(self) -> None:
        self._set(self._after, self._design[1])

    def undo(self) -> None:
        self._set(self._before, self._design[0])
