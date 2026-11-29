"""DrawWallTool — click the ends of masonry walls, one after the other.

The first click (a joint or a grid intersection, as for Draw Frame) starts the
wall and sets its base: the elevation of that point. Each next click ends the
wall there and starts the next one from it, so a house is drawn as one chain
of clicks around its rooms. Esc ends the chain; the tool stays armed.

A wall is a design object (``Project.masonry_walls``), not an element: no joint
is created. Its height runs to the next storey above its base (2.70 m when
there is none) and its thickness is the last wall's (15 cm for the first one);
Define → Masonry Walls edits them, and the doors and windows. Each wall is one
undo step. A 2D model has no plan to draw walls in, so the tool refuses it.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from opensees_studio.commands import SetMasonryWallsCommand
from opensees_studio.core.masonry import MasonryWall
from opensees_studio.core.masonry.geometry import default_wall_height, default_wall_thickness
from opensees_studio.core.masonry.layout import TOLERANCE_M
from opensees_studio.core.units import metres_per_unit
from opensees_studio.views.tools.base import CanvasTool

if TYPE_CHECKING:
    from PySide6.QtCore import QObject

    from opensees_studio.viewmodels import ProjectViewModel
    from opensees_studio.views.canvas3d import ModelCanvas


class DrawWallTool(CanvasTool):
    """Pick the corners of a chain of masonry walls."""

    name = "Draw Wall"
    consumes_picks = True
    wants_node_snap = True
    draws_preview = True

    def __init__(
        self,
        canvas: ModelCanvas,
        vm: ProjectViewModel,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(canvas, vm, parent)
        #: Where the next wall starts (the end of the last one), or None.
        self._start: tuple[float, float, float] | None = None

    def reset(self) -> None:
        self._start = None
        self._canvas.set_snap_reference(None)
        self._refresh_draw_preview()

    def preview_points(self) -> list[tuple[float, float, float]]:
        return [] if self._start is None else [self._start]

    def prompt(self) -> str:
        if self._start is None:
            return "Draw Wall: click where the wall STARTS (joint or grid intersection)." + (
                self.grid_hint()
            )
        return "Draw Wall: click where the wall ENDS; the next wall starts there (Esc to stop)."

    # ── picks ───────────────────────────────────────────────────────
    def on_node_picked(self, node_id: int) -> None:
        point = self._node_point(node_id)
        if point is not None:
            self._click(point)

    def on_empty_clicked(self, x: float, y: float, z: float, snapped: bool = True) -> None:
        self._click((x, y, z))

    # ── core ────────────────────────────────────────────────────────
    def _click(self, point: tuple[float, float, float]) -> None:
        project = self._vm.project
        if project is None:
            return
        if project.ndm != 3:
            self.statusChanged.emit("Draw Wall: walls are drawn in plan, in a 3D model.")
            return
        if self._start is None:
            self._begin(point)
            return
        start = self._start
        tol = TOLERANCE_M / metres_per_unit(project.meta.units)
        if math.hypot(point[0] - start[0], point[1] - start[1]) <= tol:
            self.statusChanged.emit(
                "Draw Wall: the end is on the start in plan. Click another point (Esc to stop)."
            )
            return
        message = self._add_wall(start, point)
        self._begin((point[0], point[1], start[2]))
        self.statusChanged.emit(message + " " + self.prompt())

    def _begin(self, point: tuple[float, float, float]) -> None:
        self._start = point
        self._canvas.set_snap_reference(point)
        self._refresh_draw_preview()
        self.statusChanged.emit(self.prompt())

    def _add_wall(self, start: tuple[float, float, float], end: tuple[float, float, float]) -> str:
        project = self._vm.project
        assert project is not None
        walls = list(project.masonry_walls)
        wall_id = project.next_masonry_wall_id()
        base = start[2]
        wall = MasonryWall(
            id=wall_id,
            name=f"Wall {wall_id}",
            start=(start[0], start[1]),
            end=(end[0], end[1]),
            base=base,
            height=default_wall_height(project, base),
            thickness=default_wall_thickness(project),
        )
        self._vm.apply_command(
            SetMasonryWallsCommand(self._vm, [*walls, wall], text=f"Draw wall {wall_id}")
        )
        return f"Draw Wall: added wall {wall_id}, {wall.length:g} long."


__all__ = ["DrawWallTool"]
