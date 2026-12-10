"""Design → Bridge Live Load on a planned truss bridge solved by OpenSees."""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy.opensees")

from opensees_studio.core import Project
from opensees_studio.core.analysis import InfluenceLineCase
from opensees_studio.core.bridges import aashto_lrfd as lrfd
from opensees_studio.core.bridges.truss import BridgeLoads, TrussBridgeSpec, plan_truss_bridge
from opensees_studio.core.default_materials import default_materials
from opensees_studio.services.bridge_live_load import (
    BridgeLiveLoadError,
    bridge_live_load,
    default_cases,
)
from opensees_studio.services.opensees_runner import OpenSeesRunner


def _solved() -> tuple[Project, object, dict[int, object]]:
    project = Project(ndm=3, ndf=6)
    project.materials.extend(default_materials(1, project.meta.units))
    spec = TrussBridgeSpec(panels=7)
    plan = plan_truss_bridge(project, spec, loads=BridgeLoads(barrier_weight=5.0))
    plan.model.apply(project)
    results = {
        case.id: OpenSeesRunner(project).run(case)
        for case in project.analyses
        if case.name in ("DEAD", "DW") or isinstance(case, InfluenceLineCase)
    }
    return project, plan, results


def test_hl93_lanes_and_the_strength_envelope_of_a_truss_bridge() -> None:
    project, plan, results = _solved()
    dc, dw = default_cases(project)
    report = bridge_live_load(project, results, dc_case=dc, dw_case=dw)
    spec = TrussBridgeSpec(panels=7)
    assert report.roadway == pytest.approx((-spec.roadway / 2.0, spec.roadway / 2.0))
    assert report.lanes == lrfd.design_lanes(spec.roadway)[0]
    assert len(report.members) == len(project.elements)
    rows = {m.element_id: m for m in report.members}

    chord = rows[plan.bridge.members["bottom_chords"][3]]
    assert chord.dc > 0.0 and chord.dw > 0.0
    assert chord.ll_max > 0.1 * chord.dc
    assert chord.ll_min == pytest.approx(0.0, abs=1e-6 * chord.ll_max)
    assert chord.strength_max == pytest.approx(
        1.25 * chord.dc + 1.5 * chord.dw + 1.75 * chord.ll_max
    )
    assert chord.strength_min == pytest.approx(0.9 * chord.dc + 0.65 * chord.dw)
    assert chord.service_max == pytest.approx(chord.dc + chord.dw + chord.ll_max)

    top = rows[plan.bridge.members["top_chords"][3]]
    assert top.dc < 0.0 and top.ll_min < 0.0
    assert top.strength_min == pytest.approx(1.25 * top.dc + 1.5 * top.dw + 1.75 * top.ll_min)

    # IM acts on the axles only: a larger IM gives more, no IM less.
    none = bridge_live_load(project, results, dc_case=dc, dw_case=dw, im=0.0)
    lower = {m.element_id: m for m in none.members}[chord.element_id]
    assert 0.0 < lower.ll_max < chord.ll_max


def test_without_the_influence_lines_it_says_what_to_run() -> None:
    project, _plan, results = _solved()
    statics = {k: v for k, v in results.items() if not hasattr(v, "distances")}
    with pytest.raises(BridgeLiveLoadError, match="Influence stringer"):
        bridge_live_load(project, statics, dc_case=None, dw_case=None)
