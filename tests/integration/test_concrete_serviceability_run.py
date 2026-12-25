"""Deflection and cracking of beams solved with OpenSees: spans, a cantilever, a girder."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import (
    ElasticBeamColumn,
    LinearTimeSeries,
    Node,
    PlainLoadPattern,
    Project,
    StaticCase,
    UniformElementLoad,
)
from opensees_studio.core.design.rc_detail_model import BarGroup, RcBeamDetail
from opensees_studio.core.design.settings import (
    ConcreteDesign,
    ConcreteServiceability,
    DesignSettings,
)
from opensees_studio.core.sections.concrete import ConcreteSectionSpec, build_concrete_section
from opensees_studio.services.concrete_serviceability import concrete_service_check
from opensees_studio.services.opensees_runner import OpenSeesRunner

DEAD, LIVE = 12e3, 8e3


def _solve(coords, restraints, spans, angle=90.0):  # type: ignore[no-untyped-def]
    beam = build_concrete_section(
        ConcreteSectionSpec(h=0.5, b=0.3, role="beam", name="V 30x50"),
        material_id=1,
        section_id=1,
        elastic=True,
    )
    elements = [
        ElasticBeamColumn(id=k, nodes=pair, section_id=2, local_axis_angle=angle)
        for k, pair in enumerate(spans, 1)
    ]
    project = Project(
        ndm=3,
        ndf=6,
        nodes=[
            Node(id=k, coords=c, restraint=restraints.get(k, (False,) * 6))
            for k, c in enumerate(coords, 1)
        ],
        materials=[*beam.materials],
        sections=[beam.fiber, beam.elastic],
        elements=elements,
    )
    project.time_series.append(LinearTimeSeries(id=1))
    for k, (name, load) in enumerate((("DEAD", DEAD), ("LIVE", LIVE)), 1):
        project.load_patterns.append(
            PlainLoadPattern(
                id=k,
                name=name,
                time_series_id=1,
                element_loads=[
                    UniformElementLoad(element_id=e.id, wy=-load, wz=0.0) for e in elements
                ],
            )
        )
        project.analyses.append(StaticCase(id=k, name=name, pattern_ids=[k]))
    results = {c.id: OpenSeesRunner(project).run(c) for c in project.analyses}
    return project, results


PIN = (True, True, True, True, False, False)
ROLLER = (False, True, True, False, False, False)
FIXED = (True,) * 6


@pytest.mark.parametrize("cut", [False, True])
def test_simple_span_is_five_w_l4_over_384_ec_ie(cut: bool) -> None:
    if cut:  # meshed, with a piece drawn backwards
        project, results = _solve(
            [(0, 0, 0), (2.5, 0, 0), (6, 0, 0)], {1: PIN, 3: ROLLER}, [(1, 2), (2, 3)]
        )
    else:
        project, results = _solve([(0, 0, 0), (6, 0, 0)], {1: PIN, 2: ROLLER}, [(1, 2)])
    report = concrete_service_check(project, results)
    (span,) = report.spans
    assert (span.length, span.held, span.cantilever) == (pytest.approx(6.0), "simple", False)
    fc = next(abs(m.fpc) for m in project.materials if hasattr(m, "fpc"))
    ec = 4700.0 * np.sqrt(fc / 1e6) * 1e6
    dead = 5.0 * DEAD * 6.0**4 / (384.0 * ec * span.ie_dead)
    total = 5.0 * (DEAD + LIVE) * 6.0**4 / (384.0 * ec * span.ie_total)
    assert span.dead == pytest.approx(dead, rel=5e-3)
    assert span.live == pytest.approx(total - dead, rel=1e-2)
    assert span.ie_total < span.ie_dead < span.ig
    assert span.long_term > span.live
    assert [c.face for c in span.cracks] == ["bottom"]


def test_a_pinned_end_with_round_off_is_not_hogging() -> None:
    project, results = _solve([(0, 0, 0), (6, 0, 0)], {1: PIN, 2: ROLLER}, [(1, 2)])
    for found in results.values():
        forces = found.element_forces[1] = np.array(found.element_forces[1])
        largest = float(np.abs(forces).max())
        for column in (4, 5, 10, 11):  # the end moments
            forces[..., column] += 1e-13 * largest * (1.0 if column < 6 else -1.0)
    (span,) = concrete_service_check(project, results).spans
    assert [c.face for c in span.cracks] == ["bottom"]


def test_continuous_beam_is_two_spans_and_cracks_on_top_of_the_support() -> None:
    project, results = _solve(
        [(0, 0, 0), (6, 0, 0), (12, 0, 0)],
        {1: PIN, 2: ROLLER, 3: ROLLER},
        [(1, 2), (2, 3)],
    )
    report = concrete_service_check(project, results)
    assert [s.held for s in report.spans] == ["one end", "one end"]
    left, right = report.spans
    assert left.live == pytest.approx(right.live, rel=1e-6)
    assert {c.face for c in left.cracks} == {"bottom", "top"}


def test_cantilever_is_measured_from_its_support() -> None:
    project, results = _solve([(0, 0, 0), (2, 0, 0)], {1: FIXED}, [(1, 2)])
    (span,) = concrete_service_check(project, results).spans
    assert span.cantilever and span.held == "cantilever"
    fc = next(abs(m.fpc) for m in project.materials if hasattr(m, "fpc"))
    ec = 4700.0 * np.sqrt(fc / 1e6) * 1e6
    assert span.dead == pytest.approx(DEAD * 2.0**4 / (8.0 * ec * span.ie_dead), rel=1e-2)
    assert span.live_limit == pytest.approx(4.0 / 360.0)


def test_designed_bars_and_settings_are_read() -> None:
    project, results = _solve([(0, 0, 0), (6, 0, 0)], {1: PIN, 2: ROLLER}, [(1, 2)])

    def checked(bars: int, **service: object):  # type: ignore[no-untyped-def]
        group = BarGroup(n=bars, bar="φ25")
        detail = RcBeamDetail(
            element_id=1,
            top=(BarGroup(n=2, bar="φ12"),) * 3,
            bottom=(group,) * 3,
            cover=0.05,
            spacing_end=0.1,
            spacing_middle=0.2,
            end_length=1.0,
        )
        design = DesignSettings(
            concrete=ConcreteDesign(
                members=[detail], serviceability=ConcreteServiceability(**service)
            )
        )
        return concrete_service_check(project, results, design).spans[0]

    few, many = checked(2), checked(4)
    assert many.ie_total > 1.3 * few.ie_total
    assert many.live < few.live
    assert many.cracks[0].spacing == pytest.approx((0.3 - 0.1 - 0.025) / 3.0, rel=0.02)
    assert checked(4, fs_two_thirds=True).cracks[0].stress > many.cracks[0].stress
    assert checked(4, months=0.0).long_term == pytest.approx(many.live)
    # Without dead cases there is only the live load.
    assert checked(4, dead_cases=[2], live_cases=[1]).dead < many.dead


def test_no_service_case_is_said() -> None:
    project, results = _solve([(0, 0, 0), (6, 0, 0)], {1: PIN, 2: ROLLER}, [(1, 2)])
    for case, name in zip(project.analyses, ("P", "Q"), strict=True):
        case.name = name
    report = concrete_service_check(project, results)
    assert not report.spans and "No dead or live" in report.notes[0]


def test_the_report_has_the_tables_once_the_settings_are_kept() -> None:
    from opensees_studio.services.report_concrete import SPANISH_RC, serviceability_section

    project, results = _solve([(0, 0, 0), (6, 0, 0)], {1: PIN, 2: ROLLER}, [(1, 2)])

    def table(headers, rows):  # type: ignore[no-untyped-def]
        assert all(len(row) == len(headers) for row in rows)
        return "|".join([*headers, *(str(cell) for row in rows for cell in row)])

    kept = ConcreteDesign(serviceability=ConcreteServiceability())
    text = serviceability_section(project, results, DesignSettings(concrete=kept), table)
    assert "DEAD" in text and "Bottom face" in text and "Long-term deflection" in SPANISH_RC
    assert serviceability_section(project, results, DesignSettings(), table) == ""
    assert "serviceability" not in ConcreteDesign().model_dump()
