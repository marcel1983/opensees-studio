"""Masonry walls in the interface (phase M2): Draw Wall, Define → Masonry Walls, the canvas."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from opensees_studio.commands import SetMasonryWallsCommand
from opensees_studio.core.masonry import MasonryWall, Opening
from opensees_studio.core.masonry import layout as lay
from opensees_studio.viewmodels import ProjectViewModel
from opensees_studio.views.canvas3d import SelectionState
from opensees_studio.views.dialogs.masonry_elevation import element_tip
from opensees_studio.views.dialogs.masonry_walls import MasonryWallsDialog
from opensees_studio.views.tools.draw_wall import DrawWallTool


class _CanvasStub:
    def __init__(self) -> None:
        self.selection = SelectionState()
        self.snap_reference: tuple[float, float, float] | None = None

    def set_snap_preview_enabled(self, _enabled: bool) -> None:
        pass

    def set_snap_reference(self, point: tuple[float, float, float] | None) -> None:
        self.snap_reference = point


def _vm() -> ProjectViewModel:
    vm = ProjectViewModel()
    vm.new_project()
    assert vm.project is not None and vm.project.ndm == 3
    return vm


def _wall(wall_id: int = 1, **kw: object) -> MasonryWall:
    values: dict[str, object] = {
        "id": wall_id,
        "name": f"Wall {wall_id}",
        "start": (0.0, 0.0),
        "end": (5.0, 0.0),
        "height": 2.7,
        "thickness": 0.15,
    }
    values.update(kw)
    return MasonryWall(**values)  # type: ignore[arg-type]


@pytest.mark.gui
def test_draw_wall_chains_walls_from_click_to_click(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm = _vm()
    tool = DrawWallTool(_CanvasStub(), vm)  # type: ignore[arg-type]
    tool.activate()
    for point in ((0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 3.0, 0.0)):
        tool.on_empty_clicked(*point)
    project = vm.project
    assert project is not None
    walls = project.masonry_walls
    assert [(w.start, w.end) for w in walls] == [((0.0, 0.0), (4.0, 0.0)), ((4.0, 0.0), (4.0, 3.0))]
    assert all(w.height == pytest.approx(2.7) and w.thickness == pytest.approx(0.15) for w in walls)
    assert project.nodes == []  # a wall is not an element: no joint
    tool.reset()  # Esc ends the chain
    tool.on_empty_clicked(10.0, 0.0, 0.0)
    assert len(project.masonry_walls) == 2
    vm.undo_stack.undo()
    assert len(project.masonry_walls) == 1


@pytest.mark.gui
def test_draw_wall_ignores_a_click_on_its_start(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm = _vm()
    tool = DrawWallTool(_CanvasStub(), vm)  # type: ignore[arg-type]
    messages: list[str] = []
    tool.statusChanged.connect(messages.append)
    tool.activate()
    tool.on_empty_clicked(1.0, 1.0, 0.0)
    tool.on_empty_clicked(1.0, 1.0, 3.0)  # straight above: no length in plan
    assert vm.project is not None and vm.project.masonry_walls == []
    assert "on the start" in messages[-1]


@pytest.mark.gui
def test_the_command_refuses_repeated_ids(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm = _vm()
    with pytest.raises(ValueError, match="id 1"):
        vm.apply_command(SetMasonryWallsCommand(vm, [_wall(1), _wall(1, start=(0.0, 2.0))]))


@pytest.mark.gui
def test_the_dialog_edits_a_wall_and_shows_its_confinement(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm = _vm()
    project = vm.project
    assert project is not None
    project.masonry_walls.append(_wall())
    dlg = MasonryWallsDialog(project)
    qtbot.addWidget(dlg)
    assert dlg.wall_list.count() == 1
    # 5 m: columns at both ends and one for the spacing.
    assert dlg.confinement.rowCount() >= 3
    dlg.add_window_button.click()
    dlg.extra_edit.setText("4.2")
    walls = dlg.walls()
    assert len(walls[0].openings) == 1
    assert walls[0].extra_castillos == [4.2]
    reasons = {r for c in dlg.layout_plan().castillos for r in c.reasons}
    assert {lay.OPENING, lay.MANUAL} <= reasons
    # The project is untouched until the controller pushes the command.
    assert project.masonry_walls[0].openings == []


@pytest.mark.gui
def test_the_dialog_refuses_an_opening_past_the_wall(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm = _vm()
    project = vm.project
    assert project is not None
    project.masonry_walls.append(_wall())
    dlg = MasonryWallsDialog(project)
    qtbot.addWidget(dlg)
    dlg.add_door_button.click()
    dlg.openings.item(0, 2).setText("4.5")  # 4.5 + 0.9 > 5
    assert not dlg.ok_button.isEnabled()
    assert "past the end" in dlg.message.text()
    dlg.openings.item(0, 2).setText("1.0")
    assert dlg.ok_button.isEnabled()
    assert dlg.walls()[0].openings[0].x == pytest.approx(1.0)


@pytest.mark.gui
def test_add_and_remove_walls_in_the_dialog(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm = _vm()
    project = vm.project
    assert project is not None
    dlg = MasonryWallsDialog(project)
    qtbot.addWidget(dlg)
    dlg.add_button.click()
    dlg.add_button.click()
    walls = dlg.walls()
    assert [w.id for w in walls] == [1, 2]
    assert walls[1].start == walls[0].end
    dlg.remove_button.click()
    assert [w.id for w in dlg.walls()] == [1]


@pytest.mark.gui
def test_the_tool_tip_says_why_and_the_clause(qtbot) -> None:  # type: ignore[no-untyped-def]
    vm = _vm()
    project = vm.project
    assert project is not None
    project.masonry_walls.append(
        _wall(openings=[Opening(kind="door", x=1.0, width=0.9, height=2.1)])
    )
    dlg = MasonryWallsDialog(project)
    qtbot.addWidget(dlg)
    column = next(c for c in dlg.layout_plan().castillos if lay.OPENING in c.reasons)
    tip = element_tip(column)
    assert "door or window" in tip
    assert "8.6" in tip


@pytest.mark.gui
def test_the_canvas_draws_panels_columns_and_beams(qtbot) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("pyvista")
    from opensees_studio.views.canvas3d.masonry_layer import masonry_meshes

    vm = _vm()
    project = vm.project
    assert project is not None
    assert masonry_meshes(project) == {}
    project.masonry_walls.append(_wall())
    meshes = masonry_meshes(project)
    assert set(meshes) == {"walls", "castillos", "dalas"}
    assert meshes["castillos"].n_lines == 3
