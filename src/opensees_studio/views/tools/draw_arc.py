"""DrawArcTool — a curved member through three clicks.

The first two clicks are the ends (joints, reused or created as Draw Frame does)
and the third any point the arc passes through, which gets no joint. The member is a
run of straight frame elements on the circle (``core.curved_frames.arc_through``),
one undo step, with the section of the Section box.
"""

from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING

from opensees_studio.commands import AddNodesCommand
from opensees_studio.core import ElasticSection, FiberSection, Node, SectionAggregator
from opensees_studio.core.curved_frames import CurvedMemberError, arc_through
from opensees_studio.views.tools.draw_frame import DrawFrameTool

if TYPE_CHECKING:
    from PySide6.QtCore import QObject

    from opensees_studio.viewmodels import ProjectViewModel
    from opensees_studio.views.canvas3d import ModelCanvas

Point = tuple[float, float, float]


class DrawArcTool(DrawFrameTool):
    """Click both ends, then a point on the arc."""

    name = "Draw Arc"

    def __init__(
        self, canvas: ModelCanvas, vm: ProjectViewModel, parent: QObject | None = None
    ) -> None:
        super().__init__(canvas, vm, parent)
        self._second_node_id: int | None = None

    def reset(self) -> None:
        self._second_node_id = None
        super().reset()

    def prompt(self) -> str:
        if self._first_node_id is None:
            return "Draw Arc: click the FIRST end (node or grid intersection)." + self.grid_hint()
        if self._second_node_id is None:
            return "Draw Arc: click the OTHER end (Esc cancels)." + self.grid_hint()
        return "Draw Arc: click a point the arc passes THROUGH (Esc cancels)." + self.grid_hint()

    # ── picks ───────────────────────────────────────────────────────
    def on_node_picked(self, node_id: int) -> None:
        if self._second_node_id is None:
            self._resolve_endpoint(node_id)
        elif (point := self._node_point(node_id)) is not None:
            self._finish(point)

    def on_empty_clicked(self, x: float, y: float, z: float, snapped: bool = True) -> None:
        if self._second_node_id is None:
            super().on_empty_clicked(x, y, z, snapped)
            return
        project = self._vm.project
        if project is not None:
            self._finish((x, 0.0 if project.ndm == 2 else y, z))

    def _resolve_endpoint(self, node_id: int) -> None:
        if self._first_node_id is None or node_id == self._first_node_id:
            super()._resolve_endpoint(node_id)
            return
        self._second_node_id = node_id
        self._set_snap_reference_to_node(None)
        self._canvas.selection.select_node(node_id)
        self._refresh_draw_preview()
        self.statusChanged.emit(self.prompt())

    # ── the arc ─────────────────────────────────────────────────────
    def _arc(self, through: Point) -> list[Point]:
        """The joints of the arc from the first end to the second, through ``through``."""
        assert self._first_node_id is not None and self._second_node_id is not None
        start, end = self._node_point(self._first_node_id), self._node_point(self._second_node_id)
        if start is None or end is None:
            raise CurvedMemberError("One end of the arc is no longer in the model.")
        return arc_through(start, end, through)

    def _finish(self, through: Point) -> None:
        project = self._vm.project
        if project is None or self._first_node_id is None or self._second_node_id is None:
            return
        chosen = next((s for s in project.sections if s.id == self.section_id), None)
        try:
            if chosen is not None and not isinstance(
                chosen, ElasticSection | FiberSection | SectionAggregator
            ):
                raise CurvedMemberError(
                    "A nonprismatic section would repeat its taper in every piece: "
                    "choose another section."
                )
            points = self._arc(through)
        except CurvedMemberError as exc:
            self.statusChanged.emit(f"Draw Arc: {exc}")
            return
        first_id = project.next_node_id()
        inner = [Node(id=first_id + k, coords=p) for k, p in enumerate(points[1:-1])]
        chain = [self._first_node_id, *(n.id for n in inner), self._second_node_id]
        stack = self._vm.undo_stack
        stack.beginMacro(f"Draw arc {chain[0]}-{chain[-1]}")
        try:
            self._vm.apply_command(AddNodesCommand(self._vm, inner))
            for a, b in pairwise(chain):
                self._create_frame(a, b)
        finally:
            stack.endMacro()
            self.reset()
        self.statusChanged.emit(self.prompt())

    # ── preview ─────────────────────────────────────────────────────
    def _refresh_draw_preview(self) -> None:
        """The arc through the pointer once both ends are placed, else the chord."""
        setter = getattr(self._canvas, "set_draw_preview", None)
        if self._second_node_id is None or self._cursor_point is None or setter is None:
            super()._refresh_draw_preview()
            return
        try:
            points = self._arc(self._cursor_point)
        except CurvedMemberError:
            self._clear_draw_preview()
            return
        setter(points, closed=False)
        self._preview_shown = True


__all__ = ["DrawArcTool"]
