"""Design → Record Suite: the dialog reads the ticked runs and shows the 16.4.1.2 check."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("openseespy")

from PySide6.QtCore import Qt

from opensees_studio.core import Storey, TransientCase
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.persistence import load_project
from opensees_studio.views.dialogs.record_suite import RecordSuiteDialog

EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "examples"
    / "ex4_portal2d_inelastic_fiber_section.osmodel"
)


@pytest.mark.gui
def test_the_dialog_checks_the_ticked_runs(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    project = load_project(EXAMPLE)
    project.storeys = [Storey(id=1, name="Roof", elevation=432.0)]
    case = next(c for c in project.analyses if isinstance(c, TransientCase))
    case = case.model_copy(update={"n_steps": 100})
    results = OpenSeesRunner(project).run(case, results_dir=tmp_path)
    dialog = RecordSuiteDialog(project, {case.id: results, 99: object()})
    qtbot.addWidget(dialog)
    assert dialog.cases.count() == 1
    summary = dialog.run_check()
    assert summary is not None and summary.limit == pytest.approx(0.04)
    assert dialog.table.model().rowCount() == 1
    dialog.cases.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.run_check() is None
    assert dialog.message.level == "error"
