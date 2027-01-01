"""The twist in service of beams curved in plan, in Design → Steel Frame Check."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import Qt

from opensees_studio.core.combinations import CombinationTerm, LoadCombination
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.verification.design_curved import arch_model, service_twist_model
from opensees_studio.views.dialogs.steel_design import SteelDesignDialog

pytestmark = pytest.mark.gui


def _project() -> Any:
    project = service_twist_model()
    project.combinations = [
        LoadCombination(id=1, name="1.5 D", terms=[CombinationTerm(ref_id=1, factor=1.5)]),
        LoadCombination(id=2, name="ASD D", terms=[CombinationTerm(ref_id=1)]),
    ]
    return project


def test_the_box_checks_the_twist_and_keeps_the_limit(qtbot: Any) -> None:
    project = _project()
    results = OpenSeesRunner(project).run(project.analyses[0])
    dialog = SteelDesignDialog(project, {1: results})
    qtbot.addWidget(dialog)
    box = dialog.twist
    assert not box.isHidden()
    ticked = [
        box.sets.item(k).text()
        for k in range(box.sets.count())
        if box.sets.item(k).checkState() == Qt.CheckState.Checked
    ]
    assert ticked == ["Combination ASD D"]
    # Nothing touched: what is taken by default is not stored.
    assert dialog.settings().curved_twist_sets == []
    dialog.run_check()
    assert box.table.rowCount() == 1
    assert box.table.item(0, 7).text() == "OK"
    box.limit.setValue(1.0)
    report = dialog.run_check()
    assert report.plan_twist.failing
    assert box.table.item(0, 7).text() == "NG"
    assert dialog.settings().curved_twist_limit == 1.0
    box.sets.item(0).setCheckState(Qt.CheckState.Checked)
    assert [s.ref_id for s in dialog.settings().curved_twist_sets] == [1, 2]


def test_a_model_with_no_beam_curved_in_plan_has_no_box(qtbot: Any) -> None:
    dialog = SteelDesignDialog(arch_model(), {})
    qtbot.addWidget(dialog)
    assert dialog.twist.isHidden()
    assert dialog.settings().curved_twist_limit == 2.0
