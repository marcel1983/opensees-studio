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
