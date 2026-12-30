"""Design → Composite Columns: sections, analysis sections, check, proposal, undo."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyvistaqt")

from PySide6.QtWidgets import QDialog, QDialogButtonBox

from opensees_studio.core import Project, ProjectMeta, UnitSystem
from opensees_studio.services.composite_columns import default_column
from opensees_studio.views.dialogs.composite_columns import CompositeColumnsDialog


def _project() -> Project:
    return Project(meta=ProjectMeta(units=UnitSystem.US_IN_KIP), ndm=3, ndf=6)


def _solved():  # type: ignore[no-untyped-def]
    pytest.importorskip("openseespy")
    from tests.integration.test_composite_columns_run import _model

    return _model()


@pytest.mark.gui
@pytest.mark.parametrize("kind", ["filled", "box", "encased"])
def test_a_new_section_is_possible_and_gets_its_analysis_section(qtbot, kind) -> None:  # type: ignore[no-untyped-def]
    project = _project()
    dialog = CompositeColumnsDialog(project, {})
    qtbot.addWidget(dialog)
    dialog.add_column(kind)
    columns = dialog.settings().composite_columns
    assert columns is not None
    expected = default_column("CC1", kind, project.meta.units)
    assert columns.columns == [expected]
    new, changed = dialog.sections()
    assert [s.name for s in new] == ["CC1"]
    assert not changed
    assert "NG" not in dialog.preview.toPlainText()
    dialog.update_sections.setChecked(False)
    assert dialog.sections() == ([], [])


@pytest.mark.gui
def test_an_impossible_section_cannot_be_accepted(qtbot) -> None:  # type: ignore[no-untyped-def]
    project = _project()
    dialog = CompositeColumnsDialog(project, {})
    qtbot.addWidget(dialog)
    ok = dialog._buttons.button(QDialogButtonBox.StandardButton.Ok)
    dialog.add_column("filled")
    dialog.steel.setCurrentText("HSS99X9")
    assert not ok.isEnabled()
    dialog.steel.setCurrentText("HSS8X8X1/2")
    assert ok.isEnabled()
    dialog.name.setText("W10X45")
    dialog.name.textEdited.emit("W10X45")
    assert not ok.isEnabled()
    dialog.name.setText("COL")
    dialog.name.textEdited.emit("COL")
    assert ok.isEnabled()
    dialog.add_column("encased")
    dialog.enc_h.setValue(1.0)
    assert not ok.isEnabled()


@pytest.mark.gui
def test_opening_and_accepting_changes_nothing(qtbot) -> None:  # type: ignore[no-untyped-def]
    project, results = _solved()
    dialog = CompositeColumnsDialog(project, results)
    qtbot.addWidget(dialog)
    assert dialog.settings() == project.design
    assert dialog.sections() == ([], [])
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, 9).text() == "OK"


@pytest.mark.gui
def test_the_proposed_steel_replaces_the_present_one(qtbot) -> None:  # type: ignore[no-untyped-def]
    project, results = _solved()
    dialog = CompositeColumnsDialog(project, results)
    qtbot.addWidget(dialog)
    dialog.largest.setValue(10.0)
    dialog.run_proposal()
    assert dialog.use_proposal.isEnabled()
    dialog.apply_proposal()
    columns = dialog.settings().composite_columns
    assert columns is not None
    assert columns.columns[0].steel != "HSS10X6X3/8"
    _new, changed = dialog.sections()
    assert [s.id for s in changed] == [1]
    report = dialog.report()
    assert report is not None
    assert not report.failing


@pytest.mark.gui
def test_the_command_is_one_undo_step(qtbot, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._vm.adopt(_project())

    def accept(dialog: CompositeColumnsDialog) -> int:
        dialog.add_column("filled")
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(CompositeColumnsDialog, "exec", accept)
    window.action("design.composite_columns").trigger()
    project = window._vm.project
    assert [c.name for c in project.design.composite_columns.columns] == ["CC1"]
    assert [s.name for s in project.sections] == ["CC1"]
    window._vm.undo_stack.undo()
    assert project.design is None
    assert project.sections == []


@pytest.mark.gui
def test_load_transfer_tab_checks_and_proposes(qtbot) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("openseespy")
    from tests.integration.test_composite_columns_run import _two_storeys

    project, results = _two_storeys()
    dialog = CompositeColumnsDialog(project, results)
    qtbot.addWidget(dialog)
    dialog.tabs.setCurrentIndex(2)
    tab = dialog.transfer
    assert tab.table.rowCount() == 2
    assert not tab.propose.isEnabled()  # bond has nothing to change
    report = dialog.report()
    assert report is not None and len(report.failing_transfers) == 2
    assert {2, 3} <= dialog.failing_elements()
    tab.mechanism.setCurrentIndex(tab.mechanism.findData("bearing"))
    tab.run_proposal()
    column = dialog.settings().composite_columns.columns[0]
    assert column.transfer is not None and column.transfer.plates is not None
    assert column.transfer.plates.thickness < 0.625
    report = dialog.report()
    assert report is not None and not report.failing_transfers
    assert "I6-3" in tab.detail.toPlainText()
    tab.connection_depth.setValue(9.0)
    assert dialog.settings().composite_columns.columns[0].transfer.connection_depth == 9.0
    tab.active.setChecked(False)
    assert dialog.settings().composite_columns.columns[0].transfer is None
    assert tab.table.rowCount() == 0


@pytest.mark.gui
def test_load_transfer_of_an_encased_shape_by_studs(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = CompositeColumnsDialog(_project(), {})
    qtbot.addWidget(dialog)
    dialog.add_column("encased")
    dialog.tabs.setCurrentIndex(2)
    tab = dialog.transfer
    assert tab.mechanism.findData("bond") < 0
    tab.active.setChecked(True)
    transfer = dialog.settings().composite_columns.columns[0].transfer
    assert transfer is not None and transfer.studs is not None and transfer.studs.count == 16
    tab.stud_d.setValue(0.0)
    assert tab.message.text()
    assert dialog.settings().composite_columns.columns[0].transfer == transfer


@pytest.mark.gui
def test_seismic_tab_of_an_encased_and_a_filled_section(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = CompositeColumnsDialog(_project(), {})
    qtbot.addWidget(dialog)
    dialog.add_column("encased")
    dialog.tabs.setCurrentIndex(3)
    tab = dialog.seismic
    tab.active.setChecked(True)
    seismic = dialog.settings().composite_columns.columns[0].seismic
    assert seismic is not None and seismic.ductility == "high"
    assert (seismic.end_spacing, seismic.end_length) == (4.0, 24.0)
    tab.ductility.setCurrentIndex(tab.ductility.findData("moderate"))
    tab.end_spacing.setValue(8.0)
    seismic = dialog.settings().composite_columns.columns[0].seismic
    assert (seismic.ductility, seismic.end_spacing) == ("moderate", 8.0)
    tab.clear_height.setValue(0.0)
    assert tab.message.text()
    assert dialog.settings().composite_columns.columns[0].seismic == seismic
    dialog.add_column("filled")
    dialog.check()
    tab.section.setCurrentIndex(1)
    assert not tab.active.isChecked() and tab.ties.isHidden()
    tab.active.setChecked(True)
    tab.role.setCurrentIndex(tab.role.findData("brace"))
    assert dialog.settings().composite_columns.columns[1].seismic.role == "brace"
    tab.active.setChecked(False)
    assert dialog.settings().composite_columns.columns[1].seismic is None


@pytest.mark.gui
def test_seismic_tab_shows_the_joints_of_a_portal(qtbot) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("openseespy")
    from tests.integration.test_composite_seismic_run import _portal

    dialog = CompositeColumnsDialog(*_portal(size=10.0))
    qtbot.addWidget(dialog)
    assert dialog.seismic.table.rowCount() == 2
    assert dialog.seismic.table.item(0, 6).text() == "NG"
    assert "D1.1b" in dialog.seismic.members.toPlainText()
    assert {1, 3} <= dialog.failing_elements()
