"""Composite beams on a solved floor: three W21X50 at 10 ft, 45 ft span.

The loads are those of AISC Design Example I.1 (dead 0.8 + 0.1 kip/ft, live
1.0 kip/ft at 10 ft spacing): Mu = 1.2 D + 1.6 L = 678 kip-ft, the construction
stage 1.4 D = 344 kip-ft with the slab's dead case only, b = 120 in. (L/8 and
half the spacing to the neighbours found in the model).
"""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import (
    ElasticBeamColumn,
    LinearTimeSeries,
    Node,
    PlainLoadPattern,
    Project,
    ProjectMeta,
    StaticCase,
    UniformElementLoad,
    UnitSystem,
)
from opensees_studio.core.aisc import get_shape, shape_to_elastic_section
from opensees_studio.core.combinations import CombinationTerm, LoadCombination
from opensees_studio.core.design.composite_model import (
    CompositeBeam,
    CompositeDeck,
    CompositeSettings,
)
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.services.composite_beams import (
    COMPOSITE_NOTE,
    composite_beam_check,
    propose_shapes,
)
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.steel_design import steel_frame_check

SPAN = 45.0 * 12.0
PIN = (True, True, True, True, False, False)
ROLLER = (False, True, True, False, False, False)


def _floor() -> tuple[Project, dict[int, object]]:
    units = UnitSystem.US_IN_KIP
    section = shape_to_elastic_section(
        get_shape("W21X50"), elastic_modulus=29000.0, shear_modulus=11200.0, units=units, ndm=3
    ).model_copy(update={"id": 1, "name": "W21X50"})
    nodes: list[Node] = []
    elements: list[ElasticBeamColumn] = []
    for y in (-120.0, 0.0, 120.0):
        first = len(nodes) + 1
        for k in range(5):
            restraint = PIN if k == 0 else ROLLER if k == 4 else (False,) * 6
            nodes.append(Node(id=first + k, coords=(SPAN * k / 4, y, 0.0), restraint=restraint))
        for k in range(4):
            elements.append(
                ElasticBeamColumn(
                    id=len(elements) + 1, nodes=(first + k, first + k + 1), section_id=1
                )
            )

    def pattern(pid: int, name: str, w: float) -> PlainLoadPattern:
        loads = [UniformElementLoad(element_id=e.id, wz=-w / 12.0) for e in elements]
        return PlainLoadPattern(id=pid, name=name, time_series_id=1, element_loads=loads)

    project = Project(
        meta=ProjectMeta(units=units),
        ndm=3,
        ndf=6,
        nodes=nodes,
        sections=[section],
        elements=elements,
        time_series=[LinearTimeSeries(id=1)],
        load_patterns=[pattern(1, "DEAD", 0.8), pattern(2, "SDL", 0.1), pattern(3, "LIVE", 1.0)],
        analyses=[
            StaticCase(id=1, name="DEAD", pattern_ids=[1]),
            StaticCase(id=2, name="SDL", pattern_ids=[2]),
            StaticCase(id=3, name="LIVE", pattern_ids=[3]),
        ],
        combinations=[
            LoadCombination(
                id=1,
                name="1.2D+1.6L",
                terms=[
                    CombinationTerm(ref_id=1, factor=1.2),
                    CombinationTerm(ref_id=2, factor=1.2),
                    CombinationTerm(ref_id=3, factor=1.6),
                ],
            )
        ],
    )
    results = {case.id: OpenSeesRunner(project).run(case) for case in project.analyses}
    return project, results


def _settings() -> DesignSettings:
    deck = CompositeDeck(
        name="Deck", hr=3.0, wr=6.0, pitch=12.0, tc=4.5, fc=4.0, wc=145.0 / 1728.0 / 1000.0
    )
    return DesignSettings(
        composite=CompositeSettings(
            decks=[deck],
            beams=[CompositeBeam(element_id=5, deck="Deck", strong_position=False)],
            construction_cases=[DesignLoadSet(source="case", ref_id=1)],
        )
    )


def test_composite_beam_of_a_solved_floor_matches_example_i1() -> None:
    project, results = _floor()
    report = composite_beam_check(project, results, _settings())
    assert len(report.rows) == 1
    row = report.rows[0]
    assert row.notes == []
    result = row.result
    assert result is not None
    assert result.b == pytest.approx(120.0)
    flexure = next(c for c in result.checks if c.name == "Positive flexure (composite)")
    assert flexure.demand / 12.0 == pytest.approx(678.4, rel=0.01)
    construction = next(c for c in result.checks if c.name.startswith("Construction"))
    assert construction.demand / 12.0 == pytest.approx(344.3, rel=0.01)
    assert result.ok
    assert result.camber == pytest.approx(2.0)


def test_steel_check_leaves_the_composite_beam_to_its_own_check() -> None:
    project, results = _floor()
    report = steel_frame_check(project, results, _settings())
    assert report.composite is not None
    assert [r.result.name for r in report.composite.rows if r.result] != []
    notes = [n for r in report.members if r.element_id == 5 for n in r.notes]
    assert COMPOSITE_NOTE in notes


def _two_spans() -> tuple[Project, dict[int, object]]:
    """The floor of the example with a second span of 45 ft: continuous over the middle."""
    project, _ = _floor()
    nodes, elements = list(project.nodes), list(project.elements)
    for line in range(3):
        last = 5 * (line + 1)
        previous = last
        for k in range(1, 5):
            node = Node(
                id=len(nodes) + 1,
                coords=(SPAN * (1.0 + k / 4), nodes[last - 1].coords[1], 0.0),
                restraint=ROLLER if k == 4 else (False,) * 6,
            )
            nodes.append(node)
            elements.append(
                ElasticBeamColumn(id=len(elements) + 1, nodes=(previous, node.id), section_id=1)
            )
            previous = node.id
    patterns = [
        p.model_copy(
            update={
                "element_loads": [
                    UniformElementLoad(element_id=e.id, wz=p.element_loads[0].wz) for e in elements
                ]
            }
        )
        for p in project.load_patterns
    ]
    project = project.model_copy(
        update={"nodes": nodes, "elements": elements, "load_patterns": patterns}
    )
    results = {case.id: OpenSeesRunner(project).run(case) for case in project.analyses}
    return project, results


def _continuous_settings(**beam: object) -> DesignSettings:
    settings = _settings()
    assert settings.composite is not None
    changed = settings.composite.beams[0].model_copy(update=beam)
    return settings.model_copy(
        update={"composite": settings.composite.model_copy(update={"beams": [changed]})}
    )


def test_continuous_beam_checks_the_negative_moment_of_the_support() -> None:
    project, results = _two_spans()
    report = composite_beam_check(project, results, _continuous_settings())
    # The two spans of the member, each by its first element.
    assert [r.element_ids for r in report.rows] == [(5, 6, 7, 8), (17, 18, 19, 20)]
    assert report.rows[1].ratio == pytest.approx(report.rows[0].ratio, rel=1e-6)
    result = report.rows[0].result
    assert result is not None
    assert result.b == pytest.approx(120.0)
    w = (1.2 * 0.9 + 1.6 * 1.0) / 12.0
    checks = {c.name: c for c in result.checks}
    # Two equal spans: w L² / 8 over the support and 9 w L² / 128 in the span.
    support = checks["Negative flexure at the supports"]
    assert support.demand == pytest.approx(w * SPAN**2 / 8.0, rel=0.01)
    assert checks["Positive flexure (composite)"].demand == pytest.approx(
        9.0 * w * SPAN**2 / 128.0, rel=0.01
    )
    assert "steel alone" in support.equation
    # C-F1-5 with Mo = -w L² / 8, M1 = 0 and MCL = w L² / 16.
    cb = next(s for s in support.steps if s.label == "Cb")
    assert cb.value == pytest.approx(3.0 + 8.0 / 3.0 * 0.5, rel=0.01)
    assert "Construction flexure at the supports (steel alone)" in checks


def test_bars_and_a_brace_near_the_support_raise_its_strength() -> None:
    project, results = _two_spans()
    plain = composite_beam_check(project, results, _continuous_settings()).rows[0].result
    barred = (
        composite_beam_check(
            project, results, _continuous_settings(bars_area=3.0, bottom_unbraced=36.0)
        )
        .rows[0]
        .result
    )
    assert plain is not None and barred is not None
    assert barred.phi_mn_negative > plain.phi_mn_negative
    assert barred.support_studs > 0
    assert barred.inertia > plain.inertia


def test_lightest_shape_passes_and_the_lighter_ones_do_not() -> None:
    project, results = _floor()
    settings = _settings()
    (proposal,) = propose_shapes(project, results, settings)
    assert proposal.proposed is not None
    assert proposal.weight <= 1.0
    assert proposal.ratio <= settings.ratio_limit
    (shallow,) = propose_shapes(project, results, settings, largest_depth=16.5)
    assert shallow.proposed is not None and shallow.proposed.startswith("W1")
    assert shallow.weight >= proposal.weight
    (none,) = propose_shapes(project, results, settings, largest_depth=8.0)
    assert none.proposed is None and none.note
