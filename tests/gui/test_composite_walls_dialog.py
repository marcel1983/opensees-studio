"""Design → Composite Plate Walls: sections, analysis sections, check, pairs, proposal, undo."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyvistaqt")

from PySide6.QtWidgets import QDialog, QDialogButtonBox

from opensees_studio.core import Project, ProjectMeta, UnitSystem
from opensees_studio.services.composite_walls import default_item
from opensees_studio.views.dialogs.composite_walls import CompositeWallsDialog


def _project() -> Project:
    return Project(meta=ProjectMeta(units=UnitSystem.US_IN_KIP), ndm=3, ndf=6)


@pytest.fixture(scope="module")
def solved():  # type: ignore[no-untyped-def]
    pytest.importorskip("openseespy")
    from opensees_studio.services.opensees_runner import OpenSeesRunner
    from tests.integration.test_composite_walls_run import _project as model

    project = model()
    return project, {c.id: OpenSeesRunner(project).run(c) for c in project.analyses}


@pytest.mark.gui
@pytest.mark.parametrize("kind", ["planar", "C", "beam"])
def test_a_new_section_is_possible_and_gets_its_analysis_section(qtbot, kind) -> None:  # type: ignore[no-untyped-def]
    project = _project()
    dialog = CompositeWallsDialog(project, {})
    qtbot.addWidget(dialog)
    dialog.add_item(kind)
    found = dialog.settings().composite_walls
    assert found is not None
    name = "CB1" if kind == "beam" else "CPW1"
    assert [*found.walls, *found.beams] == [default_item(name, kind, project.meta.units)]
    new, changed = dialog.sections()
    assert [s.name for s in new] == [name]
    assert not changed
    assert "NG" not in dialog.preview.toPlainText()


@pytest.mark.gui
def test_the_shape_shows_only_its_fields(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = CompositeWallsDialog(_project(), {})
    qtbot.addWidget(dialog)
    dialog.add_item("planar")
    form = dialog._wall_form
    assert not form.isRowVisible(dialog.wall["flange"])
    assert not form.isRowVisible(dialog.wall["end_diameter"])
    dialog.ends.setCurrentIndex(dialog.ends.findData("round"))
    assert form.isRowVisible(dialog.wall["end_diameter"])
    ok = dialog._buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert not ok.isEnabled()  # a tube narrower than the wall
    dialog.wall["end_diameter"].setValue(20.0)
    assert ok.isEnabled()
    dialog.shape.setCurrentIndex(dialog.shape.findData("L"))
    assert not ok.isEnabled()  # no flange yet
    dialog.wall["flange"].setValue(72.0)
    assert ok.isEnabled()
    assert dialog.settings().composite_walls.walls[0].ends == "closure"


@pytest.mark.gui
def test_opening_and_accepting_changes_nothing(qtbot, solved) -> None:  # type: ignore[no-untyped-def]
    project, results = solved
    dialog = CompositeWallsDialog(project, results)
    qtbot.addWidget(dialog)
    assert dialog.settings() == project.design
    assert dialog.sections() == ([], [])
    assert dialog.table.rowCount() == 54
    assert dialog.pairs.rowCount() == 1
    assert dialog.pairs.item(0, 8).text() == "OK"
    dialog.table.setCurrentCell(0, 0)
    dialog.table.setCurrentCell(40, 0)
    assert "0.030" in dialog.detail.toPlainText()
    dialog.pairs.setCurrentCell(0, 0)
    assert "C-H8-1" in dialog.pair_detail.toPlainText()


@pytest.mark.gui
def test_the_proposed_plates_replace_the_present_ones(qtbot, solved) -> None:  # type: ignore[no-untyped-def]
    project, results = solved
    dialog = CompositeWallsDialog(project, results)
    qtbot.addWidget(dialog)
    dialog.list.setCurrentRow(1)
    dialog.beam["tf"].setValue(0.1875)
    dialog.beam["tw"].setValue(0.1875)
    dialog.check()
    assert dialog.failing_elements()
    dialog.run_proposal()
    dialog.apply_proposal()
    beam = dialog.settings().composite_walls.beams[0]
    assert beam.tw >= 0.4375  # H8-5 on a clear web of about 23 in.
    assert not dialog.failing_elements()


@pytest.mark.gui
def test_the_command_is_one_undo_step(qtbot, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._vm.adopt(_project())

    def accept(dialog: CompositeWallsDialog) -> int:
        dialog.add_item("C")
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(CompositeWallsDialog, "exec", accept)
    window.action("design.composite_walls").trigger()
    project = window._vm.project
    assert [w.name for w in project.design.composite_walls.walls] == ["CPW1"]
    assert [s.name for s in project.sections] == ["CPW1"]
    window._vm.undo_stack.undo()
    assert project.design is None
    assert project.sections == []
