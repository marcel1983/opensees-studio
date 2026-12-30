"""Two coupled composite plate shear walls on a solved model (AISC 341-22 H8).

The core of FEMA P-2192-V1 (2020 NEHRP Design Examples), chapter 5: 18 storeys, L-shaped
walls of 12 ft with 16 in. of thickness, 24 in. coupling beams with a clear span of 10 ft.
The model has one wall of each pair and one line of beams, so half of the loads.
"""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import (
    ElasticBeamColumn,
    LinearTimeSeries,
    NodalLoad,
    Node,
    PlainLoadPattern,
    Project,
    ProjectMeta,
    StaticCase,
    UnitSystem,
)
from opensees_studio.core.combinations import CombinationTerm, LoadCombination
from opensees_studio.core.constraints import RigidLink
from opensees_studio.core.design.composite_wall_model import (
    CompositeWall,
    CompositeWallSettings,
    FilledCouplingBeam,
    WallTies,
)
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.core.geometry.frame_options import FrameEndOffsets
from opensees_studio.services.composite_walls import (
    WALL_NOTE,
    analysis_section,
    composite_wall_check,
    coupled_systems,
    section_of,
    used_by,
    wall_lines,
)
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.steel_design import steel_frame_check

UNITS = UnitSystem.US_IN_KIP
WC = 0.150 / 1728.0
WALL = CompositeWall(
    name="CPW1",
    shape="L",
    length=144.0,
    thickness=16.0,
    plate=0.5,
    end_plate=0.5,
    flange=144.0,
    fy=50.0,
    fc=6.0,
    wc=WC,
    ties=WallTies(
        diameter=0.75,
        fy=50.0,
        vertical=14.0,
        horizontal=14.0,
        base_vertical=12.0,
        base_horizontal=12.0,
    ),
    system="coupled",
)
BEAM = FilledCouplingBeam(name="CB1", h=24.0, b=16.0, tf=0.5, tw=0.4375, fy=50.0, fc=6.0, wc=WC)
STOREYS, HEIGHT = 18, 168.0
APART = 324.0
CLEAR = 120.0


def _project(wall: CompositeWall = WALL, angles: tuple[float, float] = (0.0, 180.0)) -> Project:
    """Each wall starts, with its flange, at the outer side: local z points to the other wall."""
    walls = CompositeWallSettings(walls=[wall], beams=[BEAM])
    sections = [
        analysis_section(item, section_id=k, units=UNITS, ndm=3)
        for k, item in ((1, wall), (2, BEAM))
    ]
    nodes, elements = [], []
    fixed = (True,) * 6
    plane = (False, True, False, True, False, True)
    for level in range(STOREYS + 1):
        for side, x in enumerate((0.0, APART)):
            nodes.append(
                Node(
                    id=2 * level + side + 1,
                    coords=(x, 0.0, level * HEIGHT),
                    restraint=plane if level else fixed,
                )
            )
    for level in range(STOREYS):
        for side in (0, 1):
            elements.append(
                ElasticBeamColumn(
                    id=len(elements) + 1,
                    nodes=(2 * level + side + 1, 2 * level + side + 3),
                    section_id=1,
                    local_axis_angle=angles[side],
                )
            )
    zone = (APART - CLEAR) / 2.0
    for level in range(1, STOREYS + 1):
        elements.append(
            ElasticBeamColumn(
                id=len(elements) + 1,
                nodes=(2 * level + 1, 2 * level + 2),
                section_id=2,
                end_offsets=FrameEndOffsets(length_i=zone, length_j=zone),
            )
        )
    push = 619.0 / sum(range(1, STOREYS + 1)) / 2.0
    down = [
        NodalLoad(node_id=2 * k + s + 1, forces=(0.0, 0.0, -137.5, 0.0, 0.0, 0.0))
        for k in range(1, STOREYS + 1)
        for s in (0, 1)
    ]
    quake = [
        NodalLoad(node_id=2 * k + s + 1, forces=(push * k, 0.0, 0.0, 0.0, 0.0, 0.0))
        for k in range(1, STOREYS + 1)
        for s in (0, 1)
    ]
    return Project(
        meta=ProjectMeta(units=UNITS),
        ndm=3,
        ndf=6,
        nodes=nodes,
        sections=sections,
        elements=elements,
        time_series=[LinearTimeSeries(id=1)],
        load_patterns=[
            PlainLoadPattern(id=1, time_series_id=1, nodal_loads=down),
            PlainLoadPattern(id=2, time_series_id=1, nodal_loads=quake),
        ],
        analyses=[
            StaticCase(id=1, name="DEAD", pattern_ids=[1]),
            StaticCase(id=2, name="EX", pattern_ids=[2]),
        ],
        combinations=[
            LoadCombination(
                id=k,
                name=name,
                terms=[
                    CombinationTerm(source="case", ref_id=1, factor=dead),
                    CombinationTerm(source="case", ref_id=2, factor=sign),
                ],
            )
            for k, name, dead, sign in (
                (1, "1.2D+EX", 1.2, 1.0),
                (2, "0.9D+EX", 0.9, 1.0),
                (3, "0.9D-EX", 0.9, -1.0),
            )
        ],
        design=DesignSettings(
            load_sets=[DesignLoadSet(source="combination", ref_id=k) for k in (1, 2, 3)],
            p_delta=True,
            composite_walls=walls,
        ),
    )


@pytest.fixture(scope="module")
def solved() -> tuple[Project, dict]:
    project = _project()
    return project, {c.id: OpenSeesRunner(project).run(c) for c in project.analyses}


def test_the_overturning_moment_of_the_mechanism_is_that_of_the_loads(solved) -> None:  # type: ignore[no-untyped-def]
    project, results = solved
    report = composite_wall_check(project, results)
    assert not report.failing
    assert len(report.walls) == 2 * STOREYS
    (row,) = report.systems
    assert row.status == "OK"
    found = row.demand
    assert found is not None
    levels = range(1, STOREYS + 1)
    push = 619.0 / sum(levels)
    assert found.overturning == pytest.approx(push * HEIGHT * sum(k * k for k in levels), rel=1e-5)
    beam = section_of(BEAM, UNITS)
    pw = STOREYS * 2.4 * beam.plastic_moment(ry=1.1, rc=1.3) / CLEAR
    assert found.axial == pytest.approx(pw, rel=1e-9)
    assert found.amplifier == pytest.approx(2.27, rel=0.03)  # the example's, C-H8-1
    left = found.amplifier * found.overturning - pw * APART
    assert found.moment == pytest.approx(left, rel=1e-9)
    assert found.tension_wall + found.compression_wall == pytest.approx(left, rel=1e-9)
    assert found.tension_wall < found.compression_wall  # cracked concrete is softer
    assert row.tension is not None and row.compression is not None
    dead = 137.5 * STOREYS
    assert row.tension.demand.axial == pytest.approx(pw - 0.9 * dead, rel=1e-5)
    assert row.compression.demand.axial == pytest.approx(-pw - 0.9 * dead, rel=1e-5) or (
        row.compression.demand.axial == pytest.approx(-pw - 1.2 * dead, rel=1e-5)
    )
    # The wall in tension is pressed at its free end and the other one at its flange.
    assert row.tension.demand.moment > 0.0 > row.compression.demand.moment
    shears = row.tension.demand.shear + row.compression.demand.shear
    assert shears == pytest.approx(4.0 * 619.0, rel=1e-4)


def test_the_walls_take_four_times_the_shear_of_the_earthquake(solved) -> None:  # type: ignore[no-untyped-def]
    project, results = solved
    row = composite_wall_check(project, results).walls[0]
    assert row.check is not None
    assert row.check.demand.shear == pytest.approx(4.0 * 619.0 / 2.0, rel=1e-4)
    assert row.foundation == 0.0
    assert all(q.met for q in (*row.requirements, *row.seismic))


def test_the_earthquake_the_other_way_swaps_the_walls(solved) -> None:  # type: ignore[no-untyped-def]
    project, results = solved
    turned = []
    for combination in (2, 3):
        settings = project.design.model_copy(
            update={"load_sets": [DesignLoadSet(source="combination", ref_id=combination)]}
        )
        (row,) = composite_wall_check(project, results, settings).systems
        turned.append(row)
    assert turned[0].element_ids == (1, 2)
    assert turned[1].element_ids == (2, 1)
    assert turned[1].ratio == pytest.approx(turned[0].ratio, rel=1e-4)


def test_two_c_walls_facing_each_other_bend_across_their_webs() -> None:
    wall = WALL.model_copy(update={"shape": "C", "length": 240.0, "flange": 120.0})
    project = _project(wall, (90.0, -90.0))  # local y, where the flanges go, to the other wall
    results = {c.id: OpenSeesRunner(project).run(c) for c in project.analyses}
    (row,) = composite_wall_check(project, results).systems
    assert row.tension is not None and row.compression is not None
    assert row.tension.demand.moment == 0.0
    assert row.tension.demand.moment_across > 0.0 > row.compression.demand.moment_across
    assert row.demand is not None
    assert row.demand.overturning == pytest.approx(1282568.0, rel=1e-4)


def test_an_uncoupled_wall_has_its_foundation_and_flexure_governs(solved) -> None:  # type: ignore[no-untyped-def]
    project, _ = solved
    alone = project.model_copy(deep=True)
    wall = CompositeWall(
        **WALL.model_dump(exclude={"shape", "flange", "system", "name"}),
        name="CPW1",
        system="uncoupled",
    )
    alone.design.composite_walls = CompositeWallSettings(walls=[wall])
    alone.sections = [analysis_section(wall, section_id=1, units=UNITS, ndm=3)]
    alone.elements = [e for e in alone.elements if e.section_id == 1]
    results = {c.id: OpenSeesRunner(alone).run(c) for c in alone.analyses}
    report = composite_wall_check(alone, results)
    assert report.systems == []
    base, above = report.walls[0], report.walls[2]
    assert any(q.name.startswith("H7.2") and q.met for q in base.seismic)
    assert not any(q.name.startswith("H7.2") for q in above.seismic)
    assert base.foundation > 0.0
    assert base.check is not None
    # A cantilever: the moment of its half of the storey loads.
    assert abs(base.check.demand.moment) == pytest.approx(1282568.0 / 2.0, rel=1e-4)


def test_the_steel_check_leaves_these_members_to_this_one(solved) -> None:  # type: ignore[no-untyped-def]
    project, results = solved
    report = steel_frame_check(project, results, project.design)
    assert report.composite_walls is not None
    assert len(report.composite_walls.systems) == 1
    notes = {n for r in report.members for n in r.notes}
    assert WALL_NOTE in notes


def test_the_walls_are_paired_over_rigid_pieces_too(solved) -> None:  # type: ignore[no-untyped-def]
    project, _ = solved
    used = used_by(project, project.design)
    lines = wall_lines(project, used)
    assert [len(line.elements) for line in lines] == [STOREYS, STOREYS]
    assert lines[0].height == pytest.approx(STOREYS * HEIGHT)
    (pair,) = coupled_systems(project, used, lines)
    assert len(pair.beams) == STOREYS
    split = project.model_copy(deep=True)
    beam = split.elements[2 * STOREYS]
    split.nodes.append(Node(id=900, coords=(102.0, 0.0, HEIGHT)))
    split.rigid_links = [RigidLink(retained_node=beam.nodes[0], constrained_node=900)]
    beam.nodes = (900, beam.nodes[1])
    (pair,) = coupled_systems(split, used, wall_lines(split, used))
    assert len(pair.beams) == STOREYS


def test_the_memory_and_the_quantities_have_the_walls(solved) -> None:  # type: ignore[no-untyped-def]
    from opensees_studio.services.calc_memory import build_member_memory
    from opensees_studio.services.material_quantities import composite_parts

    project, results = solved
    report = steel_frame_check(project, results, project.design)
    english = build_member_memory(project, report, fmt="markdown", language="en")
    spanish = build_member_memory(project, report, fmt="markdown", language="es")
    assert "Coupled walls (AISC 341-22 H8)" in english and "I4-2" in english
    assert "Muros acoplados (AISC 341-22 H8)" in spanish
    for word in ("wall", "Wall", "Shear", "Axial force", "Moment ", "spacing", "beam", "steel"):
        assert word not in spanish, [x for x in spanish.splitlines() if word in x][:3]
    parts = composite_parts(project, project.sections[0])
    assert parts is not None
    assert [(k, a) for k, a, _w in parts] == [("Steel", 302.0), ("Concrete", 4050.0)]
