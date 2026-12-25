"""Existing concrete buildings: the hinges of ACI 369.1-22 (ASCE 41-23)."""

from __future__ import annotations

import math
from typing import Any

from opensees_studio.services.verification.base import Case, Check, run_case
from opensees_studio.services.verification.sources import ACI_369_1_22, READ, Citation

#: Table R4.2.2.2b: NUD/(Ag f'cE), ρt, VMCyDE/VOE, then a and b of a tied and of a spiral column.
COLUMN_HINGES = (
    (0.0, 0.0005, 0.2, 0.038, 0.090, 0.053, 0.120),
    (0.0, 0.0005, 1.5, 0.008, 0.090, 0.005, 0.120),
    (0.0, 0.0175, 0.2, 0.048, 0.090, 0.075, 0.120),
    (0.0, 0.0175, 1.5, 0.019, 0.090, 0.027, 0.120),
    (0.7, 0.0005, 0.2, 0.008, 0.008, 0.011, 0.011),
    (0.7, 0.0175, 0.2, 0.018, 0.018, 0.033, 0.033),
)


def _column_hinges() -> list[Check]:
    from opensees_studio.core.design.aci369 import column_limits

    out = []
    for n, rho, shear, *values in COLUMN_HINGES:
        for spiral, (a, b) in ((False, values[:2]), (True, values[2:])):
            found = column_limits(
                theta_y=0.0,
                axial_ratio=n,
                rho_t=rho,
                rho_l=0.02,
                fyt=1.0,
                fyl=1.0,
                fc=0.067,
                shear_ratio=shear,
                spiral=spiral,
            )
            kind = "spiral" if spiral else "ties"
            at = f"N = {n:g}, ρt = {rho:g}, V = {shear:g}"
            # The table prints three decimals: half a thousandth.
            out.append(Check(f"a, {kind} ({at})", "rad", found.a, a, 0.0005 / a + 1e-6))
            out.append(Check(f"b, {kind} ({at})", "rad", found.b, b, 0.0005 / b + 1e-6))
    return out


#: The wall: length, thickness and storey, m, and its second moment of area.
LW, TW, STOREY, WALL_INERTIA = 4.0, 0.3, 3.0, 0.3 * 4.0**3 / 12.0
SPRING = 1.0e9  # N·m/rad


def hinged_wall_project(horizontal: str = "φ12") -> Any:
    """Two storeys of nearly rigid bars on a rotational spring: every turn is at the base."""
    from opensees_studio.core import (
        ConstantTimeSeries,
        ElasticBeamColumn,
        ElasticSection,
        ElasticUniaxial,
        LinearTimeSeries,
        NodalLoad,
        Node,
        PlainLoadPattern,
        Project,
        ProjectMeta,
        UnitSystem,
        ZeroLengthElement,
    )
    from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
    from opensees_studio.core.design.wall_model import BarLine, WallPier, WallSection

    section = WallSection(
        length=LW,
        thickness=TW,
        cover=0.05,
        boundary_bar="φ20",
        boundary_lines=[BarLine(distance=0.05 + 0.15 * k) for k in range(4)],
        web_bar="φ12",
        web_spacing=0.2,
        horizontal_bar=horizontal,
        horizontal_spacing=0.2,
    )
    pier = WallPier(name="W", element_ids=[1, 2], section=section, fc=28e6, fy=420e6)
    fixed = (True,) * 6
    return Project(
        meta=ProjectMeta(units=UnitSystem.SI_M_N),
        ndm=2,
        ndf=3,
        nodes=[
            Node(id=1, coords=(0.0, 0.0, 0.0), restraint=fixed),
            Node(id=2, coords=(0.0, 0.0, 0.0)),
            Node(id=3, coords=(0.0, 0.0, STOREY)),
            Node(id=4, coords=(0.0, 0.0, 2 * STOREY)),
        ],
        materials=[
            ElasticUniaxial(id=1, name="Rigid", E=1e13),
            ElasticUniaxial(id=2, name="Hinge", E=SPRING),
        ],
        sections=[ElasticSection(id=1, E=1e14, A=LW * TW, Iz=WALL_INERTIA)],
        elements=[
            ElasticBeamColumn(id=1, nodes=(2, 3), section_id=1),
            ElasticBeamColumn(id=2, nodes=(3, 4), section_id=1),
            ZeroLengthElement(id=3, nodes=(1, 2), material_ids=(1, 1, 2), dofs=(1, 2, 6)),
        ],
        time_series=[LinearTimeSeries(id=1, name="L"), ConstantTimeSeries(id=2, name="C")],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                name="H",
                time_series_id=1,
                nodal_loads=[NodalLoad(node_id=4, forces=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0))],
            ),
            PlainLoadPattern(
                id=2,
                name="G",
                time_series_id=2,
                nodal_loads=[NodalLoad(node_id=4, forces=(0.0, 0.0, -1.0e6, 0.0, 0.0, 0.0))],
            ),
        ],
        design=DesignSettings(concrete=ConcreteDesign(walls=[pier])),
    )


#: The joint: sections of 300 x 500 mm with four bars of 200 mm² at each face.
B, H, BAR = 300.0, 500.0, 200.0  # mm, mm²


def _rc(section_id: int, name: str) -> Any:
    from opensees_studio.core import (
        FiberSection,
        RectangularPatch,
        StraightLayer,
    )

    return FiberSection(
        id=section_id,
        name=name,
        patches=[
            RectangularPatch(
                material_id=1, n_fib_y=20, n_fib_z=4, y_i=-H / 2, z_i=-B / 2, y_j=H / 2, z_j=B / 2
            )
        ],
        layers=[
            StraightLayer(
                material_id=2,
                n_bars=4,
                bar_area=BAR,
                y_start=y,
                z_start=-B / 2 + 50.0,
                y_end=y,
                z_end=B / 2 - 50.0,
            )
            for y in (-H / 2 + 50.0, H / 2 - 50.0)
        ],
    )


def interior_joint_project() -> Any:
    """An interior joint: columns of 3 m and beams of 4 m to their inflection points."""
    from opensees_studio.core import (
        Concrete01,
        ForceBeamColumn,
        LinearTimeSeries,
        NodalLoad,
        Node,
        PlainLoadPattern,
        Project,
        ProjectMeta,
        Steel02,
        UnitSystem,
    )

    pin = (True, True, True, True, False, True)  # free to turn about Y
    roller = (False, True, True, True, False, True)
    line = LinearTimeSeries(id=1, name="L")
    return Project(
        meta=ProjectMeta(units=UnitSystem.SI_MM_N),
        ndm=2,
        ndf=3,
        nodes=[
            Node(id=1, coords=(0.0, 0.0, 0.0), restraint=pin),
            Node(id=2, coords=(0.0, 0.0, 1500.0)),
            Node(id=3, coords=(0.0, 0.0, 3000.0)),
            Node(id=4, coords=(-2000.0, 0.0, 1500.0), restraint=roller),
            Node(id=5, coords=(2000.0, 0.0, 1500.0), restraint=roller),
        ],
        materials=[
            Concrete01(id=1, name="C", fpc=-28.0, epsc0=-0.002, fpcu=-24.0, epsU=-0.02),
            Steel02(id=2, name="S", Fy=420.0, E0=2e5, b=0.01, R0=18, cR1=0.925, cR2=0.15),
        ],
        sections=[_rc(1, "C300x500"), _rc(2, "B300x500")],
        elements=[
            ForceBeamColumn(id=1, nodes=(1, 2), section_id=1),
            ForceBeamColumn(id=2, nodes=(2, 3), section_id=1),
            ForceBeamColumn(id=3, nodes=(4, 2), section_id=2),
            ForceBeamColumn(id=4, nodes=(2, 5), section_id=2),
        ],
        time_series=[line],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                name="H",
                time_series_id=1,
                nodal_loads=[NodalLoad(node_id=3, forces=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0))],
            )
        ],
    )


def _at_the_end(project: Any, target: float, steps: int) -> tuple[Any, Any]:
    """Push the project to ``target`` and assess it there, as the dialog does.

    The spectrum asks for more than that, so the last step of the push is the one read."""
    from opensees_studio.core import PushoverCase
    from opensees_studio.core.design.nsp_model import NspSettings
    from opensees_studio.core.design.settings import DesignSettings
    from opensees_studio.core.target_spectrum import TargetSpectrum
    from opensees_studio.services.concrete_components import at_target
    from opensees_studio.services.nsp_check import evaluate

    case = PushoverCase(
        id=1,
        name="Push",
        pattern_ids=[p.id for p in project.load_patterns],
        control_node=max(project.nodes, key=lambda n: n.coords[2]).id,
        control_dof=1,
        target_disp=target,
        step_size=target / steps,
        base_nodes=[1],
    )
    project.analyses.append(case)
    project.target_spectra.append(
        TargetSpectrum(id=1, name="BSE-2N", kind="asce7_16", sds=10.0, sd1=10.0)
    )
    design = project.design or DesignSettings()
    design.nsp = NspSettings(
        pushover_case_id=1, target_spectrum_id=1, ti=2.0, weight=1.0, stories=1
    )
    project.design = design
    results = {1: run_case(project, case)}
    delta_t = evaluate(project, results, design.nsp).delta_t
    states, _notes = at_target(project, results, design.nsp, max(delta_t, target))
    return results[1], states


def _wall_strength(axial: float) -> float:
    """``My`` of the wall by hand: its bars one by one and the stress block, N·m."""
    fc, fy, big, small = 28e6, 420e6, math.pi * 0.020**2 / 4.0, math.pi * 0.012**2 / 4.0
    bars = [(0.05 + 0.15 * k, 2.0 * big) for k in range(4)]
    bars += [(LW - x, a) for x, a in bars]
    bars += [(0.5 + 0.2 * k, 2.0 * small) for k in range(1, 15)]
    low, high = 0.01, LW
    for _ in range(80):
        c = (low + high) / 2.0
        block = 0.85 * fc * TW * 0.85 * c
        steel = [
            (x, a * (max(-fy, min(fy, 600e6 * (c - x) / c)) - (0.85 * fc if x < 0.85 * c else 0.0)))
            for x, a in bars
        ]
        low, high = (c, high) if block + sum(f for _x, f in steel) < axial else (low, c)
    half = LW / 2.0
    return block * (half - 0.425 * c) + sum(f * (half - x) for x, f in steel)


def _wall_hinge() -> list[Check]:
    turn = 0.012
    _results, states = _at_the_end(hinged_wall_project(), turn * 2.0 * STOREY, 10)
    base = states[0]
    ei = 0.25 * 4700.0 * math.sqrt(28.0) * 1e6 * WALL_INERTIA
    lp = LW / 2.0
    my = _wall_strength(1.0e6)
    # The base has more than My, which caps its curvature; from there the moment falls in
    # a straight line to that of the next floor, half of the base's. Over lp, by trapezoids.
    s = [lp + (STOREY - lp) * k / 40.0 for k in range(41)]
    top = min(SPRING * turn / 2.0, my)
    m = [my + (top - my) * at / STOREY for at in s]
    rest = (sum(m) - (m[0] + m[-1]) / 2.0) * (STOREY - lp) / 40.0 / ei
    axial = 1.0e6 / (LW * TW * 28e6)
    return [
        Check("NUD / (Ag f'cE)", "-", base.axial_ratio, axial, 1e-6),
        Check("Yield rotation θyE", "rad", base.limits.theta_y, my * lp / ei, 0.01),
        Check("Rotation over lp", "rad", base.value, turn - rest, 0.01),
    ]


def _joint_shear() -> list[Check]:
    results, states = _at_the_end(interior_joint_project(), 60.0, 60)
    column = abs(float(results.base_shear[-1]))
    face = column * 3000.0 / 4000.0 * (2000.0 - H / 2.0)
    shear = 2.0 * face / (0.9 * (H - 50.0)) - column
    strength = 13.0 * math.sqrt(28.0 * 145.0377) / 145.0377 * B * H
    (joint,) = states
    return [
        Check("V / VJ", "-", joint.shear_ratio, shear / strength, 1e-3),
        Check("CP, Table 4.2.2.2.2d", "rad", joint.limits.cp, 0.02, 1e-9),
    ]


CASES = [
    Case(
        "D-57",
        "Hinges of concrete columns: plastic rotations",
        "Design, ACI 369.1-22",
        "Parameters a and b of Tables 4.2.2.2.2b and c, against the values the commentary "
        "prints for the ends of their range (three decimals). The rows that are zero are left out.",
        "Columns with ties and with spirals, f'cE / fytE = 0.067; N = NUD / (Ag f'cE), "
        "V = VMCyDE / VOE.",
        _column_hinges,
        source=(Citation(ACI_369_1_22, item="Table R4.2.2.2b", page="45", checked=READ),),
    ),
    Case(
        "D-59",
        "Hinge at the base of a concrete wall",
        "Design, ACI 369.1-22",
        "By hand: every turn is that of the spring; the rotation over lp = lw / 2 is that turn less "
        "the elastic one of the storey above lp, with 0.25 EcE Ig and the moment capped at My. My "
        "from the bars one by one and the stress block.",
        "A wall of 4.0 x 0.3 m and two storeys of 3 m, of nearly rigid members on a rotational "
        "spring of 1e9 N·m/rad, with 1000 kN, pushed until the base turns 0.012.",
        _wall_hinge,
        source=(
            Citation(
                ACI_369_1_22, item="Section 7.4.1.1.1, Table 3.1.2.2.4", page="27, 88", checked=READ
            ),
        ),
        read="Design → Target Displacement, tab Joints, walls and slabs: wall W, bottom",
    ),
    Case(
        "D-60",
        "Shear of an interior beam-column joint",
        "Design, ACI 369.1-22",
        "Statics from the base shear V: the beams bring 0.75 V each to the joint, "
        "Vj = 2 (0.75 V) (2.0 - hc/2) / (0.9 d) - V; and VJ = 13 √f'c bj hc (psi), an interior joint "
        "without beams across nor hoops.",
        "Columns of 3 m and beams of 4 m between inflection points, 300 x 500 mm with four bars of "
        "200 mm² at each face, f'c = 28 MPa, pushed 60 mm.",
        _joint_shear,
        source=(
            Citation(
                ACI_369_1_22,
                item="Eq. (4.2.3.2.2a), Tables 4.2.3.2.2 and 4.2.2.2.2d",
                page="47 and 53",
                checked=READ,
            ),
        ),
        read="Design → Target Displacement, tab Joints, walls and slabs: joint N2",
    ),
]
