"""Design → Concrete Deflection and Cracking: the cases, the table and the kept settings."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("openseespy")

from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.verification.design_concrete import aci_beam_project


@pytest.mark.gui
def test_the_dialog_checks_the_span_and_keeps_the_settings(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.dialogs.concrete_service import ConcreteServiceDialog

    project = aci_beam_project()
    project.analyses[0].name = "SW"
    results = {1: OpenSeesRunner(project).run(project.analyses[0])}
    dialog = ConcreteServiceDialog(project, results)
    qtbot.addWidget(dialog)
    assert [combo.currentData() for _cid, combo in dialog._roles] == ["D"]
    dialog.run()
    report = dialog.report()
    assert report is not None and len(report.spans) == dialog._table.rowCount() == 1
    assert report.dead == ["SW"] and report.spans[0].live == pytest.approx(0.0)
    assert dialog.service().dead_cases == []  # the choice of the names is not written down

    dialog._roles[0][1].setCurrentIndex(2)
    dialog._live.setCurrentIndex(dialog._live.findData(180.0))
    settings = dialog.settings()
    assert settings.concrete is not None and settings.concrete.serviceability is not None
    assert settings.concrete.serviceability.live_cases == [1]
    again = ConcreteServiceDialog(project.model_copy(update={"design": settings}), results)
    qtbot.addWidget(again)
    assert again.service() == settings.concrete.serviceability
    again.run()
    checked = again.report()
    assert checked is not None and checked.spans[0].live > 0.0
