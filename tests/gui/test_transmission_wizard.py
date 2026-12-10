"""Define → Create Transmission Tower: arms, load trees, the plan and one undo step."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyvistaqt")

from PySide6.QtWidgets import QDialog, QMessageBox, QTableWidgetItem

from opensees_studio.views.dialogs.transmission_wizard import TransmissionTowerWizard

pytestmark = pytest.mark.gui


def test_arms_and_wire_rows(qtbot) -> None:  # type: ignore[no-untyped-def]
    wizard = TransmissionTowerWizard([])
    qtbot.addWidget(wizard)
    arms = wizard.arms()
    assert [a.name for a in arms] == ["C1", "C2", "G"]
    assert wizard._page_arms.isComplete()
    wizard.fill_wire_rows()
    hypotheses = wizard.hypotheses()
    assert len(hypotheses) == 1
    assert {w.attachment for w in hypotheses[0].wires} == {
        "C1 +Y",
        "C1 -Y",
        "C2 +Y",
        "C2 -Y",
        "G +Y",
        "G -Y",
    }
    wizard.fill_wire_rows()  # nothing twice
    assert len(wizard.hypotheses()[0].wires) == 6
    wizard._wires.table.setItem(0, 2, QTableWidgetItem("heavy"))
    assert not wizard._page_loads.isComplete()
    wizard._wires.table.setItem(0, 2, QTableWidgetItem("12.5"))
    assert wizard._page_loads.isComplete()
    assert wizard.hypotheses()[0].wires[0].vertical == 12.5
    wizard._arms.table.setItem(0, 1, QTableWidgetItem("99"))
    assert not wizard._page_arms.isComplete()


def test_the_menu_builds_the_tower_in_one_undo_step(qtbot, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.main_window import MainWindow

    mw = MainWindow()
    qtbot.addWidget(mw)
    mw._vm.new_project(ndm=3, ndf=6, dead_case=True, default_materials=True)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: pytest.fail(str(a[2])))

    def accept(self: TransmissionTowerWizard) -> int:
        self.fill_wire_rows()
        self._wires.table.setItem(0, 2, QTableWidgetItem("10"))
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(TransmissionTowerWizard, "exec", accept)
    project = mw._vm.project
    index = mw._vm.undo_stack.index()
    mw._refresh_action_enablement()
    action = mw.action("define.transmission_wizard")
    assert action.isEnabled() and action is mw._act_transmission_wizard

    action.trigger()

    assert mw._vm.undo_stack.index() == index + 1
    assert mw._vm.undo_stack.undoText() == "Create transmission tower"
    assert any(g.name.startswith("Crossarm chords") for g in project.groups)
    assert {c.name for c in project.combinations} >= {"H1"}
    assert any(c.name == "WIRES H1" for c in project.analyses)
    mw._vm.undo_stack.undo()
    assert not project.elements


def test_wire_loads_from_conductors(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.core.towers import mop74
    from opensees_studio.views.dialogs.conductor_loads import ConductorLoadsDialog

    wizard = TransmissionTowerWizard([])
    qtbot.addWidget(wizard)
    heights = wizard._heights
    assert set(heights) == set(wizard._attachments)
    assert heights["G +Y"] > heights["C1 +Y"] > 0.0
    dialog = ConductorLoadsDialog(heights, wizard)
    qtbot.addWidget(dialog)
    ok = dialog._buttons.button(dialog._buttons.StandardButton.Ok)
    assert not ok.isEnabled()  # no wire yet
    names = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    for row, name in enumerate(names):
        if name.startswith("G"):
            dialog.set_row(row, 9.8, 3.8, 12.0, 0.25)
        else:
            dialog.set_row(row, 29.6, 15.7, 38.0, 0.9)
    assert ok.isEnabled()
    loads = dialog.loads()
    wires = dialog.wires()
    expected = mop74.attachment_loads_kn(wires, dialog.weather(), heights)
    assert loads == expected
    wizard.apply_conductor_loads(dialog.hypothesis_name(), dialog.azimuth(), loads)
    hypotheses = {h.name: h for h in wizard.hypotheses()}
    mop = hypotheses["MOP 74 wind"]
    assert mop.wind_azimuth == 0.0 and mop.dead_factor == 1.0
    assert len(mop.wires) == 6
    assert mop.wires[0].vertical == pytest.approx(loads[mop.wires[0].attachment][0])
    # Again replaces, never doubles.
    wizard.apply_conductor_loads("MOP 74 wind", "45", loads)
    assert len({h.name: h for h in wizard.hypotheses()}["MOP 74 wind"].wires) == 6
    assert len(wizard.hypotheses()) == 2
    assert wizard._code.currentText() == "ASCE 7-22 / MOP 74"
