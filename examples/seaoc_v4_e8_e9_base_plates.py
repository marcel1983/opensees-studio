"""SEAOC 2012 IBC SSDM Vol. 4, Design Examples 8 and 9: column base plates.

Run from the repository root:

    python examples/seaoc_v4_e8_e9_base_plates.py

Produces ``examples/seaoc_v4_e8_e9_base_plates.osmodel``: two independent
W14x211 columns, 12 ft tall, each with the base plate of one example saved in
Design → Base Plates, and static cases whose base reactions are the manual's
factored demands, so Design → Base Plates (AISC Design Guide 1 with ACI 318
anchors) can be compared with the manual. ``docs/validation/seaoc.md`` has the
comparison and ``tests/integration/test_seaoc_v4_e8_e9_base_plates.py`` checks
it. Only numbers and page references of the manual are reproduced here.

**Example 8, SMF base** (left column, fixed). Demands of pp. 257-258:
Pu = 0.7D + Ω0 QE = 142 kips with Mu = 1155 kip-ft and the capacity shear
Vu = 358 kips; and 1.2D + 1.6L = 317 kips (p. 263). Plate 32 x 32 x 2 3/4 in
A572 Gr. 50 on a 4 ft x 4 ft pedestal (A2 / A1 = 2.25), f'c = 4 ksi; eight 2 in
F1554 Gr. 55 rods, four in each row at f = 12 in, 4 in from the plate edges
(pp. 258-262). The manual anchors the rods with plates in a strut-and-tie
model; the embedment given here (36 in, to the pedestal's reinforcement) only
feeds the program's ACI breakout check.

**Example 9, BRBF base** (right column, pinned). Demands of Table 9-1
(p. 286): uplift 802 kips (0.7D - E with the BRB adjusted strengths) and
compression 1656 kips. Plate 28 x 22 x 2 1/2 in A572 Gr. 50 (p. 287), six
1 1/2 in F1554 Gr. 105 rods, three in each row at f = 10 in (p. 292), on a
12 ft square footing 3 ft deep (A2 / A1 = 4). The brace's horizontal force goes
to an HSS strut, not to the rods (p. 290), so the case has no shear.
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opensees_studio.core import (
    CoordinateGridSystem,
    ElasticBeamColumn,
    GridLine,
    GridSystem,
    LinearTimeSeries,
    NodalLoad,
    Node,
    PlainLoadPattern,
    Project,
    ProjectMeta,
    StaticCase,
    UnitSystem,
    make_grid_lines,
)
from opensees_studio.core.aisc import get_shape, shape_to_elastic_section
from opensees_studio.core.design.base_plate import BasePlateDesign
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.services import load_project, save_project

HEIGHT = 144.0  # in
COLUMN = "W14X211"
X_E8, X_E9 = 0.0, 360.0  # in

#: Example 8 (pp. 257-263): (name, Pu compression +, base Mu kip-in, Vu).
E8_CASES = (
    ("Ex 8: 0.7D + Ω0 QE", 142.0, 1155.0 * 12.0, 358.0),
    ("Ex 8: 1.2D + 1.6L", 317.0, 0.0, 0.0),
)
#: Example 9, Table 9-1 (p. 286): (name, Pu compression +).
E9_CASES = (("Ex 9: 0.7D - E", -802.0), ("Ex 9: 1.4D + 0.5L + E", 1656.0))


def build_base_plates() -> Project:
    fixed = (True,) * 6
    pinned = (True, False, True, False, False, False)
    nodes = [
        Node(id=1, name="E8-base", coords=(X_E8, 0.0, 0.0), restraint=fixed),
        Node(id=2, name="E8-top", coords=(X_E8, 0.0, HEIGHT)),
        Node(id=3, name="E9-base", coords=(X_E9, 0.0, 0.0), restraint=pinned),
        # The braced frame holds the top of the BRBF column laterally.
        Node(
            id=4,
            name="E9-top",
            coords=(X_E9, 0.0, HEIGHT),
            restraint=(True, False, False, False, False, False),
        ),
    ]
    elements = [
        ElasticBeamColumn(id=1, name="C-E8", nodes=(1, 2), section_id=1),
        ElasticBeamColumn(id=2, name="C-E9", nodes=(3, 4), section_id=1),
    ]
    patterns: list[PlainLoadPattern] = []
    # A lateral force V at the top gives a base moment V H; a top moment makes
    # up the difference to the manual's Mu (the reaction is what is checked).
    for name, pu, mu, vu in E8_CASES:
        patterns.append(
            PlainLoadPattern(
                id=len(patterns) + 1,
                name=name,
                time_series_id=1,
                nodal_loads=[
                    NodalLoad(node_id=2, forces=(vu, 0.0, -pu, 0.0, mu - vu * HEIGHT, 0.0))
                ],
            )
        )
    for name, pu in E9_CASES:
        patterns.append(
            PlainLoadPattern(
                id=len(patterns) + 1,
                name=name,
                time_series_id=1,
                nodal_loads=[NodalLoad(node_id=4, forces=(0.0, 0.0, -pu, 0.0, 0.0, 0.0))],
            )
        )
    cases = [StaticCase(id=p.id, name=p.name, pattern_ids=[p.id]) for p in patterns]
    plates = [
        BasePlateDesign(
            node_id=1,
            n_length=32.0,
            b_width=32.0,
            tp=2.75,
            plate_grade="A572-50",
            fc=4.0,
            a2_ratio=2.25,
            rod_diameter=2.0,
            rod_grade="F1554-55",
            rods_total=8,
            rods_tension=4,
            rod_offset=12.0,
            rod_spacing=8.0,
            edge_distance=12.0,
            embedment=36.0,
        ),
        BasePlateDesign(
            node_id=3,
            n_length=28.0,
            b_width=22.0,
            tp=2.5,
            plate_grade="A572-50",
            fc=4.0,
            a2_ratio=4.0,
            rod_diameter=1.5,
            rod_grade="F1554-105",
            rods_total=6,
            rods_tension=3,
            rod_offset=10.0,
            rod_spacing=7.0,
            edge_distance=60.0,
            embedment=30.0,
        ),
    ]
    grid = CoordinateGridSystem(
        name="Global",
        grid=GridSystem(
            x_grid_lines=[GridLine(id="E8", ordinate=X_E8), GridLine(id="E9", ordinate=X_E9)],
            z_grid_lines=make_grid_lines("Z", [0.0, HEIGHT]),
        ),
    )
    return Project(
        meta=ProjectMeta(
            name="SEAOC 2012 IBC SSDM Vol. 4, Examples 8 and 9: column base plates",
            description="The SMF and BRBF base plates of SEAOC Vol. 4 Design Examples 8 and 9.",
            location="San Francisco, CA",
            units=UnitSystem.US_IN_KIP,
        ),
        ndm=2,
        ndf=3,
        coord_systems=[grid],
        nodes=nodes,
        sections=[
            shape_to_elastic_section(
                get_shape(COLUMN),
                elastic_modulus=29_000.0,
                shear_modulus=11_200.0,
                section_id=1,
                name=COLUMN,
                units=UnitSystem.US_IN_KIP,
                ndm=2,
            )
        ],
        elements=elements,
        time_series=[LinearTimeSeries(id=1, name="Ramp")],
        load_patterns=patterns,
        analyses=cases,
        design=DesignSettings(
            fy=50.0,
            fu=65.0,
            load_sets=[DesignLoadSet(source="case", ref_id=c.id) for c in cases],
            base_plates=plates,
        ),
    )


def main() -> Path:
    out = Path(__file__).with_suffix(".osmodel")
    project = build_base_plates()
    save_project(project, out)
    again = load_project(out)
    assert len(again.elements) == len(project.elements)
    print(f"Wrote {out} ({len(project.nodes)} nodes, {len(project.elements)} elements).")
    return out


if __name__ == "__main__":
    main()
