"""Define → Create Curved Member: the wizard, the default section, one undo step."""

from __future__ import annotations

import math

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyvistaqt")

from PySide6.QtWidgets import QDialog

from opensees_studio.views.dialogs.curved_member_wizard import (
    RADIUS_AND_ANGLE,
    SPAN_AND_RISE,
    CurvedMemberWizard,
)

pytestmark = pytest.mark.gui


def test_the_command_builds_a_curved_beam_in_one_undo_step(qtbot, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._vm.new_project(ndm=3, ndf=6)

    def fake_exec(wizard: CurvedMemberWizard) -> int:
        wizard._plane.setCurrentIndex(wizard._plane.findData("XY"))
        wizard._given.setCurrentIndex(RADIUS_AND_ANGLE)
        wizard._radius.setValue(5.0)
        wizard._angle.setValue(90.0)
        wizard._support.setCurrentIndex(wizard._support.findData("fixed"))
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(CurvedMemberWizard, "exec", fake_exec)
    window._refresh_action_enablement()
    window.action("define.curved_member_wizard").trigger()

    project = window._vm.project
    assert len(project.elements) == 16 and len(project.nodes) == 17
    assert len(project.sections) == 1  # none to choose: the default one came with it
    assert project.nodes[-1].coords == pytest.approx((5.0 * math.sqrt(2.0), 0.0, 0.0))
    assert all(node.coords[2] == 0.0 for node in project.nodes)
    assert window._canvas.selection.elements == {e.id for e in project.elements}

    window._vm.undo_stack.undo()
    assert (project.nodes, project.elements, project.sections) == ([], [], [])


def test_the_fields_follow_the_form_and_a_bad_number_stops_the_page(qtbot) -> None:  # type: ignore[no-untyped-def]
    wizard = CurvedMemberWizard([], ndm=2)
    qtbot.addWidget(wizard)
    assert wizard._plane.count() == 1  # a 2D model has one plane
    assert wizard._preview.line_count() == 16
    assert wizard._page.isComplete()

    wizard._given.setCurrentIndex(RADIUS_AND_ANGLE)
    assert wizard._radius.isEnabled() and not wizard._span.isEnabled()
    wizard._form.setCurrentIndex(wizard._form.findData("parabolic"))
    assert wizard._given.currentIndex() == SPAN_AND_RISE and not wizard._given.isEnabled()
    assert wizard._span.isEnabled()

    wizard._rise.setValue(0.0)
    assert not wizard._page.isComplete()
    assert "must be positive" in wizard._summary.text()
    assert wizard._preview.line_count() == 0
