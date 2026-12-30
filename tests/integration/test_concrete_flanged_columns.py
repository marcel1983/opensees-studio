"""A two-storey frame on T or L columns: designed, checked, scheduled and drawn."""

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
from opensees_studio.core.design.rc_detail_model import RcColumnDetail
from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
from opensees_studio.core.drawings.texts import drawing_language
from opensees_studio.core.sections.concrete import ConcreteSectionSpec, build_concrete_section
from opensees_studio.services.bar_schedule import TIE_LEGS, TIES, bar_schedule
from opensees_studio.services.concrete_design import concrete_frame_check
from opensees_studio.services.concrete_reinforcement import apply_design, design_reinforcement
from opensees_studio.services.opensees_runner import OpenSeesRunner


@pytest.fixture(autouse=True, scope="module")
def _in_spanish():  # type: ignore[no-untyped-def]
    """These read the Spanish sheets; ``test_drawing_language.py`` the English ones."""
    with drawing_language("es"):
        yield


BAY, WIDTH, HEIGHT = 6.0, 5.0, 3.2
FLEXURE = "Flexure (biaxial) with axial force"


def _frame(shape: str) -> tuple[Project, dict]:  # type: ignore[type-arg]
    beam = build_concrete_section(
        ConcreteSectionSpec(h=0.5, b=0.3, role="beam", name="V 30x50"),
        material_id=1,
        section_id=1,
        elastic=True,
    )
    column = build_concrete_section(
        ConcreteSectionSpec(shape=shape, h=0.7, b=0.3, bf=0.8, hf=0.3, role="column"),  # type: ignore[arg-type]
        material_id=4,
        section_id=3,
        elastic=True,
    )

    def node(i: int, j: int, s: int) -> int:
        return 100 * i + 10 * j + s + 1

    nodes, pairs = [], []
    for i in range(3):
        for j in range(2):
            for s in range(3):
                nodes.append(
                    Node(
                        id=node(i, j, s),
                        coords=(i * BAY, j * WIDTH, s * HEIGHT),
                        restraint=(s == 0,) * 6,
                    )
                )
            pairs += [(node(i, j, s), node(i, j, s + 1), 4, 0.0) for s in range(2)]
    columns = len(pairs)
    for s in (1, 2):
        pairs += [(node(i, j, s), node(i + 1, j, s), 2, 90.0) for i in range(2) for j in range(2)]
        pairs += [(node(i, 0, s), node(i, 1, s), 2, 90.0) for i in range(3)]
    elements = [
        ElasticBeamColumn(id=k, nodes=(a, b), section_id=section, local_axis_angle=angle)
        for k, (a, b, section, angle) in enumerate(pairs, 1)
    ]
    top = [node(i, j, 2) for i in range(3) for j in range(2)]
    gravity = PlainLoadPattern(
        id=1,
        time_series_id=1,
        element_loads=[UniformElementLoad(element_id=e.id, wy=-22e3) for e in elements[columns:]],
        nodal_loads=[NodalLoad(node_id=n, forces=(0, 0, -600e3, 0, 0, 0)) for n in top],
    )
    push = PlainLoadPattern(
        id=2,
        time_series_id=1,
        nodal_loads=[NodalLoad(node_id=n, forces=(60e3, 18e3, 0, 0, 0, 0)) for n in top],
    )
    project = Project(
        ndm=3,
        ndf=6,
        nodes=nodes,
        materials=[*beam.materials, *column.materials],
        sections=[beam.fiber, beam.elastic, column.fiber, column.elastic],
        elements=elements,
        time_series=[LinearTimeSeries(id=1)],
        load_patterns=[gravity, push],
        analyses=[
            StaticCase(id=1, name="D", pattern_ids=[1]),
            StaticCase(id=2, name="D + E", pattern_ids=[1, 2]),
        ],
    )
    return project, {c.id: OpenSeesRunner(project).run(c) for c in project.analyses}


@pytest.fixture(scope="module", params=["tee", "ell"])
def frame(request):  # type: ignore[no-untyped-def]
    return request.param, *_frame(request.param)


@pytest.mark.parametrize("system", ["ordinary", "special"])
def test_the_designed_columns_pass_their_check(frame, system: str) -> None:  # type: ignore[no-untyped-def]
    shape, project, results = frame
    settings = DesignSettings(concrete=ConcreteDesign.model_validate({"frame_system": system}))
    report = design_reinforcement(project, results, settings)
    columns = [r for r in report.rows if r.kind == "column"]
    assert len(columns) == 12 and all(r.status == "OK" for r in columns)
    for row in columns:
        detail = row.detail
        assert isinstance(detail, RcColumnDetail) and detail.n_flange is not None
        assert detail.overhangs == (2 if shape == "tee" else 1)
        assert (detail.spacing_end is not None) == (system == "special")
    designed = apply_design(settings, report)
    solved = project.model_copy(update={"design": designed})
    check = concrete_frame_check(solved, results, designed)
    members = {m.element_id: m for m in check.members}
    for row in columns:
        member = members[row.element_id]
        assert member.status == "OK", member.ratios
        assert member.ratios[FLEXURE] <= 1.0 and "Biaxial bending" not in member.ratios
        assert ("SMF column: capacity shear Ve" in member.ratios) == (system == "special")


def test_the_ties_of_the_web_and_of_the_flange_are_scheduled_and_drawn(
    frame, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.services.drawings.sheets import export_drawings

    _shape, project, results = frame
    settings = DesignSettings(concrete=ConcreteDesign(frame_system="special"))
    designed = apply_design(settings, design_reinforcement(project, results, settings))
    solved = project.model_copy(update={"design": designed})
    # A project keeps the new fields, and one without them does not write them.
    again = Project.model_validate_json(solved.model_dump_json())
    assert again.design == solved.design

    rows = [r for r in bar_schedule(solved).rows if r.member == "C-1"]
    hoops = [r for r in rows if r.use == TIES]
    # 50 mm to the bars and a 12 mm tie outside them: 76 mm less than each side.
    assert {r.shape.dims for r in hoops} == {(220.0, 620.0), (720.0, 220.0)}
    assert hoops[0].total == hoops[1].total
    detail = next(d for d in designed.concrete.members if d.element_id == 1)
    crossties = detail.n_side + detail.overhangs * detail.n_flange
    legs = sum(r.total for r in rows if r.use == TIE_LEGS)
    assert legs == crossties * hoops[0].total

    made = export_drawings(solved, tmp_path, sheets=["S-401"], size="A1", pdf=False)
    text = made.files[0].read_text(encoding="utf-8", errors="ignore")
    assert "300 x 700, PATÍN 800 x 300" in text and "ALMA Y PATÍN" in text
