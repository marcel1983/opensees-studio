"""Tools → Draw Arc: both ends, then a point the arc passes through."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from opensees_studio.core import ElasticSection, Node
from opensees_studio.core.design.members import design_members
from opensees_studio.viewmodels import ProjectViewModel
from opensees_studio.views.canvas3d.selection import SelectionState
from opensees_studio.views.tools import DrawArcTool

pytestmark = pytest.mark.gui


class _Canvas:
    def __init__(self) -> None:
        self.selection = SelectionState()
        self.preview: list[tuple[float, float, float]] = []

    def set_snap_preview_enabled(self, _enabled: bool) -> None: ...

    def set_snap_reference(self, _point: object) -> None: ...

    def set_draw_preview(self, points, *, closed: bool = False) -> None:  # type: ignore[no-untyped-def]
        self.preview = list(points)

    def clear_draw_preview(self) -> None:
        self.preview = []


def _armed() -> tuple[ProjectViewModel, _Canvas, DrawArcTool]:
    vm = ProjectViewModel()
    vm.new_project()
    vm.project.nodes.append(Node(id=1, coords=(0.0, 0.0, 0.0)))  # type: ignore[union-attr]
    canvas = _Canvas()
    tool = DrawArcTool(canvas, vm)  # type: ignore[arg-type]
    tool.activate()
    return vm, canvas, tool


def test_three_clicks_draw_one_curved_member_in_one_undo_step(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm, canvas, tool = _armed()
    project = vm.project
    assert project is not None
    tool.on_node_picked(1)
    tool.on_empty_clicked(10.0, 0.0, 0.0)
    assert not project.elements and len(project.nodes) == 2

    tool._on_preview_cursor((5.0, 0.0, 5.0, "grid"))
    assert len(canvas.preview) == 17
    tool.on_empty_clicked(5.0, 0.0, 5.0)

    assert len(project.elements) == 16 and len(project.nodes) == 17
    (member,) = design_members(project, curves=True)
    assert {member.node_ids[0], member.node_ids[-1]} == {1, 2}
    assert member.curve is not None and member.curve.rise == pytest.approx(5.0)
    assert canvas.preview == [] and "FIRST" in tool.prompt()

    vm.undo_stack.undo()
    assert not project.elements and len(project.nodes) == 2


def test_a_point_in_line_waits_for_another_one(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm, _canvas, tool = _armed()
    said: list[str] = []
    tool.statusChanged.connect(said.append)
    tool.on_node_picked(1)
    tool.on_empty_clicked(10.0, 0.0, 0.0)
    tool.on_empty_clicked(5.0, 0.0, 0.0)
    assert "in line" in said[-1] and not vm.project.elements  # type: ignore[union-attr]
    tool.on_empty_clicked(5.0, 2.0, 0.0)
    assert vm.project.elements  # type: ignore[union-attr]


def test_the_arc_takes_the_section_of_the_box(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._vm.new_project(ndm=3, ndf=6)
    values = {"E": 2e11, "A": 0.01, "Iz": 1e-4, "Iy": 1e-5, "G": 8e10, "J": 1e-6}
    project = window._vm.project
    project.sections.extend(ElasticSection(id=k, name=f"S{k}", **values) for k in (1, 2))
    window._refresh_action_enablement()
    window._act_tool_draw_arc.trigger()
    tool = window.drawing.arc_tool
    assert tool is not None and tool.is_active
    window.drawing.section_combo.setCurrentIndex(window.drawing.section_combo.findData(2))
    for point in ((0.0, 0.0, 0.0), (6.0, 0.0, 0.0), (3.0, 1.0, 0.0)):
        tool.on_empty_clicked(*point)
    assert {e.section_id for e in project.elements} == {2}
