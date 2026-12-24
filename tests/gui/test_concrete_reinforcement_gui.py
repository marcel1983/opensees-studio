"""Design → Concrete Reinforcement Design: the dialog designs the bars and keeps them."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("openseespy")

from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.verification.design_concrete import aci_beam_project


@pytest.mark.gui
def test_the_dialog_designs_the_beam_and_keeps_its_bars(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.dialogs.concrete_reinforcement import (
        ConcreteReinforcementDialog,
    )

    project = aci_beam_project()
    results = {1: OpenSeesRunner(project).run(project.analyses[0])}
    dialog = ConcreteReinforcementDialog(project, results)
    qtbot.addWidget(dialog)
    assert dialog.settings() is project.design  # nothing designed yet: unchanged
    dialog.run()
    report = dialog.report()
    assert report is not None and [r.status for r in report.rows] == ["OK", "OK"]
    assert dialog._table.rowCount() == 2
    settings = dialog.settings()
    assert settings is not None and settings.concrete is not None
    assert [m.element_id for m in settings.concrete.members] == [1, 2]

    stored = project.model_copy(update={"design": settings})
    again = ConcreteReinforcementDialog(stored, results)
    qtbot.addWidget(again)
    assert again._clear.isEnabled()
    again._clear.setChecked(True)
    cleared = again.settings()
    assert cleared is not None and cleared.concrete is not None
    assert cleared.concrete.members == []


@pytest.mark.gui
def test_the_frame_system_is_kept_with_the_settings(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.dialogs.concrete_design import ConcreteDesignDialog
    from opensees_studio.views.dialogs.concrete_reinforcement import (
        ConcreteReinforcementDialog,
    )

    project = aci_beam_project()
    results = {1: OpenSeesRunner(project).run(project.analyses[0])}
    dialog = ConcreteReinforcementDialog(project, results)
    qtbot.addWidget(dialog)
    assert dialog._system.currentData() == "ordinary"
    dialog._system.setCurrentIndex(dialog._system.findData("special"))
    settings = dialog.settings()
    assert settings is not None and settings.concrete is not None
    assert settings.concrete.frame_system == "special"

    check = ConcreteDesignDialog(project.model_copy(update={"design": settings}), results)
    qtbot.addWidget(check)
    assert check._system.currentData() == "special"
    kept = check.settings().concrete
    assert kept is not None and kept.frame_system == "special"


def test_the_cells_of_side_bars_and_of_a_round_column() -> None:
    from opensees_studio.core.design.rc_detail_model import BarGroup, RcBeamDetail, RcColumnDetail
    from opensees_studio.views.dialogs.concrete_reinforcement import detail_cells

    three = [BarGroup(n=3, bar="φ20")] * 3
    beam = RcBeamDetail(
        element_id=1, top=three, bottom=three, cover=0.05, stirrup="φ10", spacing_end=0.1,
        spacing_middle=0.2, end_length=1.2, side=BarGroup(n=1, bar="φ12"),
    )  # fmt: skip
    assert detail_cells(beam, 1.0)[1].endswith("+ 2 × 1 φ12")
    column = RcColumnDetail(
        element_id=2, bar="φ25", n_top=2, n_side=0, n_round=8, cover=0.05, tie="φ10", spacing=0.1
    )
    assert detail_cells(column, 1.0) == ("8 φ25", "", "φ10 @ 0.1")


@pytest.mark.gui
def test_ok_enlarges_the_sections_in_one_undo_step_and_runs_the_cases(  # type: ignore[no-untyped-def]
    qtbot, monkeypatch
) -> None:
    from PySide6.QtWidgets import QDialog, QMainWindow

    from opensees_studio.viewmodels import ProjectViewModel
    from opensees_studio.views.controllers import Shell
    from opensees_studio.views.controllers.design import DesignController
    from opensees_studio.views.dialogs.concrete_reinforcement import (
        ConcreteReinforcementDialog,
    )

    project = aci_beam_project()
    for load in project.load_patterns[0].element_loads:
        load.wy *= 4.0
    results = {1: OpenSeesRunner(project).run(project.analyses[0])}
    parent = QMainWindow()
    qtbot.addWidget(parent)
    vm = ProjectViewModel()
    vm.adopt(project)
    before = [s.model_dump() for s in project.sections]
    logged: list[str] = []
    ran: list[int] = []

    def accept(dialog: ConcreteReinforcementDialog) -> int:
        assert not dialog._enlarge.isEnabled()  # nothing designed yet
        dialog.run()
        assert dialog._enlarge.isEnabled() and dialog.enlarged() is None
        dialog.enlarge()
        assert dialog.enlarged() is not None and dialog.run_after_apply()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ConcreteReinforcementDialog, "exec", accept)
    controller = DesignController(
        Shell(
            window=parent,
            vm=vm,
            canvas=lambda: None,  # type: ignore[arg-type,return-value]
            log=logged.append,
            refresh_actions=lambda: None,
        ),
        results=lambda: results,
        show_ratios=lambda *a, **k: None,
        run_all=lambda: ran.append(1),
    )
    controller.concrete_design()
    assert vm.project is not None and ran == [1]
    assert vm.project.sections[0].name != before[0]["name"]
    assert vm.project.design is not None and vm.project.design.concrete is not None
    assert [m.element_id for m in vm.project.design.concrete.members] == [1, 2]
    assert any(line.startswith("Section enlarged: Beam 300x500") for line in logged)
    vm.undo_stack.undo()
    assert [s.model_dump() for s in vm.project.sections] == before
    assert vm.undo_stack.index() == 0
