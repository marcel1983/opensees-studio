"""Design → Base Plate & Anchors and Bolted Connection: the calculators compute."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from opensees_studio.core import Project


@pytest.mark.gui
def test_base_plate_dialog_checks_as_you_type(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.dialogs.connection_calculators import BasePlateDialog

    dialog = BasePlateDialog(Project(ndm=3, ndf=6), {})
    qtbot.addWidget(dialog)
    dialog._pu.setValue(2.0e6)
    assert "Concrete bearing" in dialog._summary.text()
    dialog._pu.setValue(0.5e6)
    dialog._mu.setValue(0.2e6)
    assert "Anchor tension" in dialog._summary.text()
    assert dialog.governing_ratio() > 0.0


@pytest.mark.gui
def test_base_plate_dialog_solves_a_moment_with_uplift(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.dialogs.connection_calculators import BasePlateDialog

    dialog = BasePlateDialog(Project(ndm=3, ndf=6), {})
    qtbot.addWidget(dialog)
    dialog._pu.setValue(-50e3)
    dialog._mu.setValue(50e3)
    assert "Rod rows" in dialog._summary.text()
    assert "Concrete bearing C" in dialog._summary.text()
    assert dialog._message.level != "warning"
    assert dialog.governing_ratio() > 0.0


@pytest.mark.gui
def test_bolted_connection_dialog_reports_both(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.views.dialogs.connection_calculators import BoltedConnectionDialog

    dialog = BoltedConnectionDialog(Project(ndm=3, ndf=6))
    qtbot.addWidget(dialog)
    text = dialog._summary.text()
    assert "Prying: Q =" in text and "most loaded bolt" in text


@pytest.mark.gui
def test_the_edition_of_the_rods_starts_with_the_project_s(qtbot) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
    from opensees_studio.views.dialogs.connection_calculators import BasePlateDialog

    project = Project(ndm=3, ndf=6)
    project.design = DesignSettings(concrete=ConcreteDesign(code="ACI 318-19"))
    dialog = BasePlateDialog(project, {})
    qtbot.addWidget(dialog)
    assert dialog._edition.currentText() == "ACI 318-19"
    assert not dialog._redundant.isEnabled()
    dialog._pu.setValue(-50e3)
    before = dialog._summary.text()
    dialog._edition.setCurrentIndex(dialog._edition.findText("ACI 318-25"))
    assert dialog._redundant.isEnabled() and dialog._supplementary.isEnabled()
    assert dialog._summary.text() != before
    plain = dialog._summary.text()
    dialog._redundant.setChecked(True)
    assert dialog._summary.text() != plain
    assert project.design.concrete_code == "ACI 318-19"  # only this calculator
    fresh = BasePlateDialog(Project(ndm=3, ndf=6), {})
    qtbot.addWidget(fresh)
    assert fresh._edition.currentText() == "ACI 318-25"
