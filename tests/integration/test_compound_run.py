"""Boxes, cover plates and pairs through the analysis and the steel check."""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core.design.aisc360 import Steel
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.units import UnitSystem
from opensees_studio.services.compound_sections import analysis_section, default_section
from opensees_studio.services.steel_design import compound_shape, steel_frame_check
from tests.integration.test_steel_design_run import (
    SPAN,
    W_DEAD,
    W_LIVE,
    E,
    G,
    _beam,
    _results,
    span_cb,
)


@pytest.mark.parametrize("kind", ["box", "cover_plated", "double"])
def test_a_member_named_after_a_compound_section_is_checked_with_it(kind: str) -> None:
    units = UnitSystem.US_IN_KIP
    spec = default_section(kind, "MINE", units)
    project = _beam()
    assert project.meta.units is units
    project.sections[0] = analysis_section(
        spec, units, section_id=project.sections[0].id, ndm=project.ndm
    )
    settings = DesignSettings(compound_sections=[spec])
    report = steel_frame_check(project, _results(project), settings)
    middle = next(m for m in report.members if m.element_id == 2)
    assert middle.shape == "MINE" and middle.status in ("OK", "NG")
    fy = 36.0 if middle.grade == "ASTM A36" else 50.0
    moment = (1.2 * W_DEAD + 1.6 * W_LIVE) * SPAN**2 / 8
    strength = compound_shape(spec, units).flexure_major(
        Steel(fy, E, G), "LRFD", unbraced=SPAN, cb=span_cb()
    )
    assert middle.ratios["Major flexure"] == pytest.approx(moment / strength.available, rel=1e-6)
