"""Assign → Frame → Concrete Hinges, and the splices by member of both dialogs."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("openseespy")

pytestmark = pytest.mark.gui


def _frame():  # type: ignore[no-untyped-def]
    from tests.integration.test_concrete_hinges import _frame as frame

    project, results, push = frame()
    return project, {push.id: results}


def test_the_members_dialog_keeps_only_what_differs(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.core.design.nsp_model import MemberHinge
    from opensees_studio.views.dialogs.concrete_hinge_choices import (
        MemberHingesDialog,
        concrete_members,
    )

    project, _ = _frame()
    members = concrete_members(project)
    gone = MemberHinge(element_id=999, end_i="splice")
    dialog = MemberHingesDialog(members, [gone])
    qtbot.addWidget(dialog)
    dialog.table.selectRow(0)
    dialog.end_i.setCurrentIndex(3)  # an embedment: a column takes it as a short splice
    dialog.known.setChecked(True)
    dialog.length.setValue(20.0)
    dialog.apply()
    (choice,) = dialog.members()
    assert choice == MemberHinge(
        element_id=members[0].element.id, end_i="splice", end_j=None, length=20.0
    )
    dialog.table.selectRow(1)
    assert not dialog.known.isChecked()
    dialog.table.selectRow(0)
    assert dialog.length.value() == 20.0
    dialog.reset()
    assert dialog.members() == []


def test_the_command_puts_the_hinges_and_takes_them_out(qtbot, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QWidget

    from opensees_studio.core.design.nsp_model import MemberHinge
    from opensees_studio.services.hinge_model import hinged_ids
    from opensees_studio.viewmodels import ProjectViewModel
    from opensees_studio.views.controllers.members import MembersController
    from opensees_studio.views.dialogs import concrete_hinge_model as module

    project, results = _frame()
    before = project.model_dump_json()
    vm = ProjectViewModel()
    vm.adopt(project)
    sections = [s.id for s in project.sections]
    window = QWidget()
    qtbot.addWidget(window)
    canvas = SimpleNamespace(selection=SimpleNamespace(elements=set()))
    log: list[str] = []
    shell = SimpleNamespace(window=window, vm=vm, canvas=lambda: canvas, log=log.append)
    controller = MembersController(shell, results=lambda: results)  # type: ignore[arg-type]

    def fill(dialog):  # type: ignore[no-untyped-def]
        assert dialog.table.model().rowCount() == 4
        own = MemberHinge(element_id=1, end_i="splice", length=5.0)
        dialog.choices.set_members([own])
        dialog._put()
        return dialog.result()

    monkeypatch.setattr(module.ConcreteHingeModelDialog, "exec", fill)
    controller.assign_concrete_hinges()
    assert len(hinged_ids(vm.project)) == 2
    assert vm.project.design.nsp.concrete_hinges.members[0].length == 5.0
    assert vm.undo_stack.count() == 1
    vm.undo_stack.undo()
    assert vm.project.model_dump_json() == before
    vm.undo_stack.redo()

    def remove(dialog):  # type: ignore[no-untyped-def]
        dialog.take_out()
        return dialog.result()

    monkeypatch.setattr(module.ConcreteHingeModelDialog, "exec", remove)
    controller.assign_concrete_hinges()
    assert not hinged_ids(vm.project)
    assert [s.id for s in vm.project.sections] == sections
    assert "removed from 2" in log[-1]


def test_without_results_it_asks_for_the_gravity_case(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.dialogs.concrete_hinge_model import ConcreteHingeModelDialog

    project, _ = _frame()
    dialog = ConcreteHingeModelDialog(project, {}, set())
    qtbot.addWidget(dialog)
    assert dialog.plan is None
    assert not dialog.buttons.button(dialog.buttons.StandardButton.Ok).isEnabled()
