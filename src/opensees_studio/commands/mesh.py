"""Apply a mesh plan: replace the originals with the pieces, in one undo step.

The plan (``core.mesh``) says what to add and what to remove and
``core.mesh_apply`` puts it into the project, with the loads, groups and springs of
each replaced element. Undo is exact: a mesh touches the node list, the element list
and the load patterns at once, so the model's fields are snapshotted and put back
rather than each change being tracked.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opensees_studio.commands.base import ProjectCommand, restore_project, snapshot_project
from opensees_studio.core.mesh import MeshPlan
from opensees_studio.core.mesh_apply import apply_mesh_plan

if TYPE_CHECKING:
    from opensees_studio.viewmodels import ProjectViewModel


class MeshCommand(ProjectCommand):
    """Replace the elements a :class:`MeshPlan` lists with the elements it built."""

    def __init__(self, vm: ProjectViewModel, plan: MeshPlan, *, text: str | None = None) -> None:
        super().__init__(vm, text or f"Mesh: {len(plan.new_elements)} element(s)")
        self._plan = plan
        self._before: dict[str, Any] | None = None

    @property
    def plan(self) -> MeshPlan:
        return self._plan

    def redo(self) -> None:
        self._before = snapshot_project(self.project)
        self._replace()
        self._notify()

    def _replace(self) -> None:
        """What changes the project; a subclass adds its own part to the same undo step."""
        apply_mesh_plan(self.project, self._plan)

    def undo(self) -> None:
        if self._before is not None:
            restore_project(self.project, self._before)
        self._notify()


class SetAutoMeshFramesCommand(ProjectCommand):
    """Turn the pre-run auto-mesh of frames on or off for the whole project."""

    def __init__(self, vm: ProjectViewModel, enabled: bool) -> None:
        super().__init__(vm, f"Auto-mesh frames before run: {'on' if enabled else 'off'}")
        self._enabled = enabled
        self._before = True

    def redo(self) -> None:
        self._before = self.project.auto_mesh_frames
        self.project.auto_mesh_frames = self._enabled
        self._notify()

    def undo(self) -> None:
        self.project.auto_mesh_frames = self._before
        self._notify()
