"""A two-span circular beam on square columns: designed, checked, scheduled and drawn."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import (
    ElasticBeamColumn,
    LinearTimeSeries,
    NodalLoad,
    Node,
    PlainLoadPattern,
    Project,
    StaticCase,
    UniformElementLoad,
)
from opensees_studio.core.design.rc_detail_model import RcBeamDetail
from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
from opensees_studio.core.drawings.texts import drawing_language
from opensees_studio.core.sections.concrete import ConcreteSectionSpec, build_concrete_section
from opensees_studio.services.bar_schedule import STIRRUPS, bar_schedule
from opensees_studio.services.concrete_design import concrete_frame_check
from opensees_studio.services.concrete_reinforcement import apply_design, design_reinforcement
from opensees_studio.services.concrete_serviceability import concrete_service_check
from opensees_studio.services.opensees_runner import OpenSeesRunner


@pytest.fixture(autouse=True, scope="module")
def _in_spanish():  # type: ignore[no-untyped-def]
    """These read the Spanish sheets; ``test_drawing_language.py`` the English ones."""
    with drawing_language("es"):
        yield


BAY, HEIGHT, BEAMS = 6.0, 3.2, (4, 5, 6, 7)


@pytest.fixture(scope="module")
def frame() -> tuple[Project, dict]:  # type: ignore[type-arg]
    beam = build_concrete_section(
        ConcreteSectionSpec(shape="circ", h=0.5, role="beam", name="V D50"),
        material_id=1,
        section_id=1,
        elastic=True,
    )
    column = build_concrete_section(
        ConcreteSectionSpec(h=0.6, b=0.6, role="column", name="C"),
        material_id=4,
        section_id=3,
        elastic=True,
    )
    feet = [Node(id=k + 1, coords=(k * BAY, 0, 0), restraint=(True,) * 6) for k in range(3)]
    top = [Node(id=k + 11, coords=(k * BAY / 2, 0, HEIGHT)) for k in range(5)]
    pairs = [(1, 11, 4), (2, 13, 4), (3, 15, 4)]
    pairs += [(k, k + 1, 2) for k in range(11, 15)]
    elements = [
        ElasticBeamColumn(
            id=k, nodes=(i, j), section_id=s, local_axis_angle=90.0 if s == 2 else 0.0
        )
        for k, (i, j, s) in enumerate(pairs, 1)
    ]

    def spread(pattern: int, name: str, w: float, twist: float) -> PlainLoadPattern:
        return PlainLoadPattern(
            id=pattern,
            name=name,
            time_series_id=1,
            element_loads=[UniformElementLoad(element_id=b, wy=w) for b in BEAMS],
            # An arm at midspan twists the beam.
            nodal_loads=[NodalLoad(node_id=n, forces=(0, 0, 0, twist, 0, 0)) for n in (12, 14)],
        )

    project = Project(
        ndm=3,
        ndf=6,
        nodes=[*feet, *top],
        materials=[*beam.materials, *column.materials],
        sections=[beam.fiber, beam.elastic, column.fiber, column.elastic],
        elements=elements,
        time_series=[LinearTimeSeries(id=1)],
        load_patterns=[
            spread(1, "DEAD", -14e3, 0.0),
            spread(2, "LIVE", -7e3, 0.0),
            spread(3, "FACTORED", -28e3, 60e3),
        ],
        analyses=[
            StaticCase(id=k, name=name, pattern_ids=[k])
            for k, name in enumerate(("DEAD", "LIVE", "U"), 1)
        ],
    )
    return project, {c.id: OpenSeesRunner(project).run(c) for c in project.analyses}


@pytest.mark.parametrize("code", ["ACI 318-19", "ACI 318-25"])
def test_the_designed_beam_passes_its_check(frame, code: str) -> None:  # type: ignore[no-untyped-def]
    project, results = frame
    settings = DesignSettings(concrete=ConcreteDesign.model_validate({"code": code}))
    report = design_reinforcement(project, results, settings)
    assert {r.status for r in report.rows} == {"OK"}
    designed = apply_design(settings, report)
    solved = project.model_copy(update={"design": designed})
    assert Project.model_validate_json(solved.model_dump_json()).design == designed
    check = concrete_frame_check(solved, results, designed)
    for member in check.members:
        assert member.status == "OK", member.ratios
        if member.element_id in BEAMS:
            assert "(designed bars)" in member.section
            assert member.ratios["Torsion: longitudinal steel"] <= 1.0


def test_a_special_frame_leaves_it_out_with_a_reason(frame) -> None:  # type: ignore[no-untyped-def]
    project, results = frame
    settings = DesignSettings(concrete=ConcreteDesign(frame_system="special"))
    rows = {r.element_id: r for r in design_reinforcement(project, results, settings).rows}
    assert rows[4].status == "skipped" and "special moment frame" in rows[4].notes[0]


def test_its_deflection_schedule_and_sheet(frame, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.services.drawings.sheets import export_drawings

    project, results = frame
    designed = apply_design(DesignSettings(), design_reinforcement(project, results))
    solved = project.model_copy(update={"design": designed})

    service = concrete_service_check(solved, results, designed)
    assert len(service.spans) == 2 and not service.notes
    for span in service.spans:
        assert 0.0 < span.ie_total < span.ig == pytest.approx(3.14159 * 0.5**4 / 64.0, rel=1e-4)
        assert span.dead > 0.0 and span.cracks

    assert designed.concrete is not None
    detail = designed.concrete.detail_of(4)
    assert isinstance(detail, RcBeamDetail) and detail.n_round is not None
    rows = [r for r in bar_schedule(solved).rows if r.member == "V-1"]
    (hoop,) = [r for r in rows if r.use == STIRRUPS]
    assert hoop.shape.kind == "circular"
    made = export_drawings(solved, tmp_path, sheets=["S-301"], size="A1", pdf=False)
    text = made.files[0].read_text(encoding="utf-8", errors="ignore")
    assert f"{detail.n_round} {detail.bottom[1].bar}" in text
    assert "D = 500" in text and "VIGAS CIRCULARES" in text
