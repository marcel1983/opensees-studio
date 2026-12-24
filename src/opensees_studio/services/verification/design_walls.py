"""Concrete walls of shells designed by their pier label: ACI 318-19 Chapters 11 and 18.

Both walls are statically determinate, so what the shells give at each storey can be
compared with statics and with a published example whatever the mesh.
"""

from __future__ import annotations

import math
from typing import Any

from opensees_studio.services.verification.base import Case, Check, run_case
from opensees_studio.services.verification.sources import (
    ACI_318_19,
    READ,
    SEAOC_V3,
    Citation,
)

FT = 12.0


def shell_wall(
    *,
    name: str,
    units: Any,
    length: float,
    thickness: float,
    heights: tuple[float, ...],
    e: float,
    columns: int,
    rows: int,
    loads: dict[str, tuple[tuple[float, float], ...]],
    label: str = "P1",
) -> Any:
    """A cantilever wall in the X-Z plane of ``columns`` x ``rows`` shells per storey.

    ``loads`` holds, per static case, the horizontal and the vertical (downwards)
    force at the top of each storey, spread along the wall.
    """
    from opensees_studio.core import (
        ElasticMembranePlateSection,
        LinearTimeSeries,
        NodalLoad,
        Node,
        PlainLoadPattern,
        Project,
        ProjectMeta,
        ShellMITC4Element,
        StaticCase,
        Storey,
    )

    levels = [0.0]
    for height in heights:
        levels += [levels[-1] + height * (r + 1) / rows for r in range(rows)]
    across = columns + 1
    nodes = [
        Node(
            id=row * across + k + 1,
            coords=(round(length * k / columns, 9), 0.0, round(z, 9)),
            restraint=(True,) * 6 if row == 0 else (False, True, False, True, False, True),
        )
        for row, z in enumerate(levels)
        for k in range(across)
    ]
    elements: list[Any] = [
        ShellMITC4Element(
            id=row * columns + k + 1,
            nodes=(
                row * across + k + 1,
                row * across + k + 2,
                (row + 1) * across + k + 2,
                (row + 1) * across + k + 1,
            ),
            section_id=1,
            pier=label,
        )
        for row in range(len(levels) - 1)
        for k in range(columns)
    ]
    patterns: list[Any] = []
    for number, (case, forces) in enumerate(loads.items(), start=1):
        nodal = []
        for storey, (horizontal, down) in enumerate(forces, start=1):
            for k in range(across):
                share = (0.5 if k in (0, columns) else 1.0) / columns
                nodal.append(
                    NodalLoad(
                        node_id=storey * rows * across + k + 1,
                        forces=(horizontal * share, 0.0, -down * share, 0.0, 0.0, 0.0),
                    )
                )
        patterns.append(PlainLoadPattern(id=number, name=case, time_series_id=1, nodal_loads=nodal))
    return Project(
        meta=ProjectMeta(name=name, units=units),
        ndm=3,
        ndf=6,
        nodes=nodes,
        sections=[ElasticMembranePlateSection(id=1, name="Wall", E=e, nu=0.2, h=thickness)],
        elements=elements,
        storeys=[
            Storey(id=k, name=f"Story{k}", elevation=round(sum(heights[:k]), 9))
            for k in range(1, len(heights) + 1)
        ],
        time_series=[LinearTimeSeries(id=1, name="Linear")],
        load_patterns=patterns,
        analyses=[StaticCase(id=k, name=case, pattern_ids=[k]) for k, case in enumerate(loads, 1)],
    )


def _designed(project: Any, terms: dict[str, tuple[tuple[int, float], ...]], pier: Any) -> Any:
    """``project`` with its combinations and the one wall of its design settings."""
    from opensees_studio.core.combinations import CombinationTerm, LoadCombination
    from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings

    project.combinations = [
        LoadCombination(
            id=k,
            name=name,
            terms=[CombinationTerm(ref_id=case, factor=factor) for case, factor in parts],
        )
        for k, (name, parts) in enumerate(terms.items(), start=1)
    ]
    project.design = DesignSettings(concrete=ConcreteDesign(walls=[pier]))
    return project


def _checked(project: Any) -> Any:
    from opensees_studio.services.concrete_walls import concrete_wall_check

    results = {case.id: run_case(project, case) for case in project.analyses}
    return concrete_wall_check(project, results, project.design).walls[0]


def special_wall_project() -> Any:
    """SEAOC 2012 IBC SSDM Vol. 3, Design Example 1, with the wall of shells."""
    from opensees_studio.core.design.wall_model import BarLine, WallPier, WallSection
    from opensees_studio.core.units import UnitSystem

    def steps(cumulative: tuple[float, ...]) -> list[float]:
        return [a - b for a, b in zip(cumulative, (*cumulative[1:], 0.0), strict=True)]

    # Table 1-1, level 2 to the roof: PD, PL and VE, kips, cumulative.
    dead = steps((1540.0, 1310.0, 1130.0, 945.0, 758.0, 573.0, 388.0, 193.0))
    live = steps((290.0, 253.0, 217.0, 181.0, 144.0, 108.0, 72.0, 37.0))
    shear = steps((1420.0, 1220.0, 987.0, 785.0, 595.0, 414.0, 244.0, 84.0))
    project = shell_wall(
        name="Special wall of shells, SEAOC 2012 Vol. 3 Example 1",
        units=UnitSystem.US_IN_KIP,
        length=366.0,
        thickness=20.0,
        heights=(17.9 * FT, *(11.07 * FT,) * 7),
        e=4030.0,
        columns=6,
        rows=2,
        loads={
            "DEAD": tuple((0.0, p) for p in dead),
            "LIVE": tuple((0.0, p) for p in live),
            "EQ X": tuple((v, 0.0) for v in shear),
        },
    )
    section = WallSection(
        length=366.0,
        thickness=20.0,
        cover=3.0,
        boundary_bar="#11",
        boundary_lines=[BarLine(distance=3.0, bars=3)]
        + [BarLine(distance=d) for d in (12.0, 21.0, 30.0, 39.0, 48.0, 57.0)],
        web_bar="#8",
        web_spacing=9.0,
        horizontal_bar="#7",
        horizontal_spacing=6.0,
        tie="#4",
        tie_spacing=6.0,
        tie_legs_long=7,
        tie_legs_thick=3,
    )
    combinations = {
        "1.41D + 0.5L + E": ((1, 1.41), (2, 0.5), (3, 1.0)),
        "1.41D + 0.5L - E": ((1, 1.41), (2, 0.5), (3, -1.0)),
        "0.686D + E": ((1, 0.686), (3, 1.0)),
        "0.686D - E": ((1, 0.686), (3, -1.0)),
    }
    return _designed(
        project,
        combinations,
        WallPier(name="P1", pier_label="P1", section=section, fc=5.0, fy=60.0, delta_u=7.75),
    )


def _special_wall_of_shells() -> list[Check]:
    wall = _checked(special_wall_project())
    base = wall.members[0]
    return [
        Check("Pu at the base, 0.686 PD", "kip", base.pu, 1060.0, 5e-3),
        Check("Mu at the base", "kip·ft", abs(base.mu) / FT, 73_000.0, 1e-2),
        Check("Vu at the base", "kip", abs(base.vu), 1420.0, 1e-3),
        Check("φMn at the base", "kip·ft", base.phi_mn / FT, 77_900.0, 1.5e-2),
        Check("ωv, eight storeys", "-", wall.omega_dyn, 1.57, 5e-3),
        Check("Web steel ratio ρl", "-", base.rho_l, 0.0088, 5e-3),
    ]


#: The ordinary wall: 4.0 x 0.20 m, two storeys of 3.5 m, one combination.
O_LENGTH, O_THICKNESS, O_HEIGHT = 4.0, 0.20, 3.5
O_FC, O_FY = 28e6, 420e6
O_SHEAR, O_LOAD = 700e3, 900e3
"""The horizontal and the vertical force at each floor, factored."""


def ordinary_wall_project() -> Any:
    from opensees_studio.core.design.wall_model import WallPier, WallSection
    from opensees_studio.core.units import UnitSystem

    project = shell_wall(
        name="Ordinary wall of shells",
        units=UnitSystem.SI_M_N,
        length=O_LENGTH,
        thickness=O_THICKNESS,
        heights=(O_HEIGHT, O_HEIGHT),
        e=24.87e9,
        columns=8,
        rows=4,
        loads={"WIND X": ((O_SHEAR, 0.0),) * 2, "DEAD": ((0.0, O_LOAD),) * 2},
    )
    section = WallSection(
        length=O_LENGTH,
        thickness=O_THICKNESS,
        cover=0.04,
        web_bar="φ16",
        web_spacing=0.2,
        horizontal_bar="φ12",
        horizontal_spacing=0.2,
    )
    return _designed(
        project,
        {"D + W": ((1, 1.0), (2, 1.0))},
        WallPier(
            name="P1",
            pier_label="P1",
            category="ordinary",
            section=section,
            fc=O_FC,
            fy=O_FY,
        ),
    )


def _ordinary_wall() -> list[Check]:
    wall = _checked(ordinary_wall_project())
    base = wall.members[0]
    ratios = {c.name: c.ratio for c in wall.checks}
    acv = O_LENGTH * O_THICKNESS
    root = math.sqrt(28.0) * 1e6
    hw_lw = 2.0 * O_HEIGHT / O_LENGTH  # 1.75: αc halfway between 0.25 and 0.17
    alpha = 0.21
    rho_t = 2.0 * math.pi * 0.012**2 / 4.0 / (O_THICKNESS * 0.2)
    vu, pu = 2.0 * O_SHEAR, 2.0 * O_LOAD
    phi_vn = 0.75 * (alpha * root + rho_t * O_FY) * acv
    required = (vu / (0.75 * acv) - alpha * root) / O_FY
    phi_pn = 0.65 * 0.55 * O_FC * acv * (1.0 - (O_HEIGHT / (32.0 * O_THICKNESS)) ** 2)
    slope = 0.0025 + 0.5 * (2.5 - hw_lw) * (rho_t - 0.0025)
    # Bars of 16 mm at 0.2 m from 0.04 to 3.96 m: 21 per curtain, 0.196 m apart.
    rho_l = 2.0 * math.pi * 0.016**2 / 4.0 / (O_THICKNESS * 3.92 / 20.0)
    return [
        Check("Pu at the base", "N", base.pu, pu, 1e-6),
        Check("Mu at the base", "N·m", abs(base.mu), O_SHEAR * 3.0 * O_HEIGHT, 1e-6),
        Check("Vu at the base", "N", abs(base.vu), vu, 1e-6),
        Check("φVn", "N", base.phi_vn, phi_vn, 1e-6),
        Check("ρt the shear needs", "-", base.rho_t_required, required, 1e-6),
        Check(
            "ρl,min / ρl",
            "-",
            ratios["Vertical steel ρl, Story1"],
            max(min(slope, required), 0.0025) / rho_l,
            1e-6,
        ),
        Check(
            "Pu / φPn, out of plane",
            "-",
            ratios["Axial force, out of plane, Story1"],
            pu / phi_pn,
            1e-6,
        ),
        Check(
            "Horizontal bar spacing / its limit",
            "-",
            ratios["Horizontal bar spacing, Story1"],
            0.2 / 0.45,
            1e-6,
        ),
    ]


CASES: list[Case] = [
    Case(
        "D-39",
        "Special wall of shells, by its pier label",
        "Design, ACI 318-19",
        "The forces at the base, φMn, ωv and the web steel ratio printed in the example.",
        "The wall of D-19, 366 x 20 in. and eight storeys, modelled with 96 shells under one "
        "pier label, with the storey loads of Table 1-1.",
        _special_wall_of_shells,
        source=(Citation(SEAOC_V3, item="Design Example 1", page="4, 6, 10 and 19", checked=READ),),
        read="Design → Concrete Walls, tab Check: wall P1, member Story1",
    ),
    Case(
        "D-40",
        "Ordinary wall of shells",
        "Design, ACI 318-19",
        "Statics for the forces at the base; Vn = (αc √f'c + ρt fyt) Acv with αc = 0.21 for "
        "hw/lw = 1.75; Eq. (11.6.2) and Eq. (11.5.3.1) by hand.",
        "Cantilever of 4.0 x 0.20 m and two storeys of 3.5 m, 700 kN sideways and 900 kN down "
        "at each floor, f'c = 28 MPa, fy = 420 MPa; two curtains of φ16 and φ12 at 0.20 m.",
        _ordinary_wall,
        source=(
            Citation(
                ACI_318_19,
                item="Sections 11.5.3, 11.5.4, 11.6 and 11.7",
                page="174 to 176 of the Spanish edition",
                checked=READ,
            ),
        ),
        read="Design → Concrete Walls, tab Check: wall P1, member Story1",
    ),
]
