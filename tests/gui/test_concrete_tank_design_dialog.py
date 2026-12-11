"""Design → Concrete Tank Reinforcement: the dialog over one slab's resultants."""

from __future__ import annotations

import math

import numpy as np
import pytest

pytest.importorskip("PySide6")

from opensees_studio.core import (
    CombinationTerm,
    ElasticMembranePlateSection,
    LoadCombination,
    Node,
    Project,
    ProjectMeta,
    ShellMITC4Element,
    StaticCase,
    UnitSystem,
)
from opensees_studio.services.results import StaticResults
from opensees_studio.views.dialogs.concrete_tank_design import ConcreteTankDesignDialog

pytestmark = pytest.mark.gui


def _project() -> Project:
    return Project(
        meta=ProjectMeta(name="slab", units=UnitSystem.SI_M_N),
        ndm=3,
        ndf=6,
        nodes=[
            Node(id=1, coords=(0.0, 0.0, 0.0)),
            Node(id=2, coords=(4.0, 0.0, 0.0)),
            Node(id=3, coords=(4.0, 4.0, 0.0)),
            Node(id=4, coords=(0.0, 4.0, 0.0)),
        ],
        sections=[
            ElasticMembranePlateSection(
                id=1, name="Slab", E=4700.0 * math.sqrt(30.0) * 1e6, nu=0.2, h=0.3
            )
        ],
        elements=[ShellMITC4Element(id=10, nodes=(1, 2, 3, 4), section_id=1)],
        analyses=[StaticCase(id=1, name="DEAD", pattern_ids=[1])],
        combinations=[
            LoadCombination(id=1, name="D (service)", terms=[CombinationTerm(ref_id=1)]),
        ],
    )


def test_the_dialog_designs_and_follows_its_fields(qtbot) -> None:  # type: ignore[no-untyped-def]
    results = StaticResults(
        case_id=1,
        case_name="DEAD",
        n_steps=1,
        element_stresses={10: np.array([[0.0, 0.0, 0.0, 60e3, 0.0, 0.0, 0.0, 0.0]])},
    )
    dialog = ConcreteTankDesignDialog(_project(), {1: results})
    qtbot.addWidget(dialog)
    assert dialog.fc.value() == pytest.approx(30.0)
    assert dialog.joints.value() == pytest.approx(4.0)
    assert dialog.table.rowCount() == 4
    assert dialog.failing_elements() == {10}
    assert dialog.select_failing.isEnabled()
    dialog.spacing.setValue(75.0)
    assert dialog.failing_elements() == set()
    assert not dialog.select_failing.isEnabled()
    dialog.select_failing.setEnabled(True)
    dialog.select_failing.click()
    assert dialog.select_failing_requested


def test_without_results_the_dialog_says_so(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = ConcreteTankDesignDialog(_project(), {})
    qtbot.addWidget(dialog)
    assert dialog.table.rowCount() == 0
    assert "run the analysis" in dialog.notes.text().lower()
