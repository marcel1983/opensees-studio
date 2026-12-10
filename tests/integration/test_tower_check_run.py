"""Tower Members (TIA-222-H) on a planned tower solved by OpenSees."""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy.opensees")

from opensees_studio.core import Project
from opensees_studio.core.lattice_tower import Bracing, LatticeTowerSpec, uniform_panels
from opensees_studio.core.towers import TowerLoads, TowerWind, plan_tower
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.tower_check import (
    _axial_tension,
    _internal,
    crossing_joints,
    tower_check,
    tower_roles,
)


def test_the_check_reads_every_combination() -> None:
    spec = LatticeTowerSpec(
        legs=4,
        base_width=3.0,
        top_width=1.5,
        taper_height=12.0,
        panels=uniform_panels(18.0, 6, Bracing.X),
    )
    project = Project()
    plan = plan_tower(
        project, spec, loads=TowerLoads(wind=TowerWind(speed=45.0, service_speed=None))
    )
    plan.model.apply(project)
    results = {case.id: OpenSeesRunner(project).run(case) for case in project.analyses}
    report = tower_check(project, results)
    roles = tower_roles(project)
    assert {m.role for m in report.members} == {"leg", "diagonal", "horizontal"}
    assert len(report.members) == len(roles) == len(project.elements)
    assert not report.notes

    # Six panels of X on four faces: a crossing per face and panel.
    assert len(crossing_joints(project, roles)) == 6 * 4

    # The most compressed leg: its demand is the combination of the cases by hand.
    leg = max((m for m in report.members if m.role == "leg"), key=lambda m: m.compression)
    combo = next(c for c in project.combinations if c.name == leg.governing)
    total = [0.0, 0.0]
    for term in combo.terms:
        ends = _axial_tension(_internal(results[term.ref_id])[leg.element_id])
        total = [t + term.factor * v for t, v in zip(total, ends, strict=True)]
    assert leg.compression == pytest.approx(-min(total), rel=1e-9)
    assert leg.compression > 0.0 and leg.compression_strength > 0.0
