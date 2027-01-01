"""Curved steel members: the examples of AISC Design Guide 33 (2018)."""

from __future__ import annotations

import itertools
import math
from typing import Any

from opensees_studio.services.verification.base import Case, Check, run_case
from opensees_studio.services.verification.sources import AISC_DG33, READ, Citation

_RADIUS = 480.0  # in
_BRACES = (-60.0, -41.4, -20.7, 0.0, 20.7, 41.4, 60.0)  # degrees from the crown
_POINT_LOADS = {0.0: 120.0, 41.4: 75.0, -41.4: 75.0}  # kip, factored
_SELF_WEIGHT = 1.2 * 0.086 / 12.0  # kip/in


def arch_model() -> Any:
    """Example 8.1: a W18X86 arch of 40 ft radius and 120 degrees, pinned, braced at five points."""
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
    from opensees_studio.core.aisc import get_shape, shape_to_elastic_section

    angles = [a + (b - a) * k / 6 for a, b in itertools.pairwise(_BRACES) for k in range(6)] + [
        _BRACES[-1]
    ]
    nodes = []
    for index, angle in enumerate(angles):
        t = math.radians(angle)
        end, braced = index in (0, len(angles) - 1), index % 6 == 0
        nodes.append(
            Node(
                id=index + 1,
                coords=(_RADIUS * math.sin(t), 0.0, _RADIUS * math.cos(t) - _RADIUS / 2.0),
                restraint=(end, braced, end, end, False, end),
            )
        )
    loads = [next((p for at, p in _POINT_LOADS.items() if abs(a - at) < 1e-9), 0.0) for a in angles]
    for k, (a, b) in enumerate(itertools.pairwise(nodes)):
        half = 0.5 * _SELF_WEIGHT * math.dist(a.coords, b.coords)
        loads[k] += half
        loads[k + 1] += half
    units = UnitSystem.US_IN_KIP
    return Project(
        meta=ProjectMeta(units=units),
        nodes=nodes,
        sections=[
            shape_to_elastic_section(
                get_shape("W18X86"),
                elastic_modulus=29000.0,
                shear_modulus=11200.0,
                units=units,
                ndm=3,
            )
        ],
        elements=[
            ElasticBeamColumn(id=k, nodes=(k, k + 1), section_id=1) for k in range(1, len(nodes))
        ],
        time_series=[LinearTimeSeries(id=1, name="Ramp")],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                name="Factored loads",
                time_series_id=1,
                nodal_loads=[
                    NodalLoad(node_id=k + 1, forces=(0.0, 0.0, -p, 0.0, 0.0, 0.0))
                    for k, p in enumerate(loads)
                ],
            )
        ],
        analyses=[StaticCase(id=1, name="LRFD", pattern_ids=[1])],
    )


def _arch() -> list[Check]:
    from opensees_studio.core.design.aisc360 import Steel, compression
    from opensees_studio.core.design.settings import DesignSettings
    from opensees_studio.services.steel_design import ishape_in_units, steel_frame_check

    project = arch_model()
    results = run_case(project, project.analyses[0])
    report = steel_frame_check(project, {1: results}, DesignSettings(code="AISC 360-16"))
    members = {m.element_id: m for m in report.members}
    support, crown = members[1], members[18]
    shape = ishape_in_units("W18X86", project.meta.units)
    steel = Steel(Fy=50.0, E=29000.0, G=11200.0, edition="AISC 360-16")

    def pn(member: Any, *, inside: bool) -> float:
        lx, ly, _lb = member.unbraced
        kx, ky = member.k_factors
        return compression(
            shape,
            steel,
            "LRFD",
            length_x=lx if inside else 0.0,
            length_y=0.0 if inside else ly,
            k_x=kx,
            k_y=ky,
        ).available

    return [
        Check("In-plane K", "-", support.k_factors[0], 0.55, 1e-9),
        Check("Out-of-plane K, span 1", "-", support.k_factors[1], 1.14, 5e-3),
        Check("Out-of-plane K, span 3", "-", crown.k_factors[1], 1.19, 5e-3),
        Check("φc Pn in plane", "kip", pn(support, inside=True), 783.0, 5e-3),
        Check("φc Pn out of plane, span 1", "kip", pn(support, inside=False), 815.0, 5e-3),
        Check("φc Pn out of plane, span 3", "kip", pn(crown, inside=False), 726.0, 5e-3),
        Check("Interaction at the crown", "-", crown.ratio, 0.886, 1.5e-2),
    ]


_PLAN_RADIUS, _PLAN_ANGLE, _PLAN_LOAD = 360.0, math.pi / 6.0, 1.5 / 12.0  # in, rad, kip/in


def plan_beam_model(pieces: int = 16) -> Any:
    """Example 8.3: a W21X83 of 30 ft radius over 30 degrees; its ends hold torsion alone."""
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
    from opensees_studio.core.aisc import get_shape, shape_to_elastic_section
    from opensees_studio.core.geometry.frame_options import EndRelease, FrameReleases

    angles = [_PLAN_ANGLE * k / pieces for k in range(pieces + 1)]
    ends = (0, pieces)
    each = _PLAN_LOAD * 2.0 * _PLAN_RADIUS * math.sin(angles[1] / 2.0)
    units = UnitSystem.US_IN_KIP
    hinge, none = EndRelease(released=("M2", "M3")), EndRelease()
    return Project(
        meta=ProjectMeta(units=units),
        nodes=[
            Node(
                id=k + 1,
                coords=(_PLAN_RADIUS * math.cos(a), _PLAN_RADIUS * math.sin(a), 0.0),
                restraint=(k in ends,) * 6,
            )
            for k, a in enumerate(angles)
        ],
        sections=[
            shape_to_elastic_section(
                get_shape("W21X83"),
                elastic_modulus=29000.0,
                shear_modulus=11200.0,
                units=units,
                section_id=1,
                ndm=3,
            )
        ],
        elements=[
            ElasticBeamColumn(
                id=k,
                nodes=(k, k + 1),
                section_id=1,
                releases=FrameReleases(
                    i=hinge if k == 1 else none, j=hinge if k == pieces else none
                ),
            )
            for k in range(1, pieces + 1)
        ],
        time_series=[LinearTimeSeries(id=1, name="Ramp")],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                name="Factored load",
                time_series_id=1,
                nodal_loads=[
                    NodalLoad(
                        node_id=k + 1,
                        forces=(0.0, 0.0, -each * (0.5 if k in ends else 1.0), 0.0, 0.0, 0.0),
                    )
                    for k in range(pieces + 1)
                ],
            )
        ],
        analyses=[StaticCase(id=1, name="LRFD", pattern_ids=[1])],
    )


def curved_beam_closed_form(gj: float, ecw: float) -> tuple[float, float, float]:
    """Midspan moment, end torque and midspan ``θ''`` of Example 8.3, by statics and by the
    solution of ``GJ θ' - E Cw θ''' = T`` with ends free to warp.

    From midspan, ``M = w R² (cos φ / cos α - 1)`` and ``T = w R² (sin φ / cos α - φ)``,
    with α half the angle of the beam.
    """
    r, half = _PLAN_RADIUS, _PLAN_ANGLE / 2.0
    scale = _PLAN_LOAD * r**2
    moment = scale * (1.0 / math.cos(half) - 1.0)
    torque = scale * (math.tan(half) - half)
    sine = scale / math.cos(half) / (gj + ecw / r**2)
    linear = scale / gj
    root = r * math.sqrt(gj / ecw)
    # θ' = sine sin φ - linear φ + c sinh(root φ), with θ'' = 0 at the end.
    c = (linear - sine * math.cos(half)) / (root * math.cosh(root * half))
    return moment, torque, (sine - linear + c * root) / r


def _plan_beam() -> list[Check]:
    from opensees_studio.core.design.aisc360 import Steel, flexure_major
    from opensees_studio.core.design.settings import DesignSettings, SteelMemberDesign
    from opensees_studio.services.plan_curves import BENDING
    from opensees_studio.services.steel_design import ishape_in_units, steel_frame_check

    project = plan_beam_model()
    results = run_case(project, project.analyses[0])
    # The example takes Cb = 1.0 for the straight beam, before Eq. 7-24.
    overrides = [SteelMemberDesign(element_id=e.id, cb=1.0) for e in project.elements]
    settings = DesignSettings(code="AISC 360-16", members=overrides)
    report = steel_frame_check(project, {1: results}, settings)
    middle = report.members[7]
    record = next(check for check in middle.checks if check.name == BENDING)
    warping = next(step.value or 0.0 for step in record.steps if step.label == "Warping stress")
    shape = ishape_in_units("W21X83", project.meta.units)
    steel = Steel(Fy=50.0, E=29000.0, G=11200.0, edition="AISC 360-16")
    moment, _torque, second = curved_beam_closed_form(11200.0 * shape.J, 29000.0 * shape.Cw)
    stress = 29000.0 * shape.ho * shape.bf / 4.0 * abs(second)
    # The Mn of the example, with Cb = 0.945 and Lb = 188 in.
    strength = flexure_major(shape, steel, "LRFD", unbraced=188.5, cb=0.945).available
    return [
        Check("φb Mn of the curved beam", "kip·in", strength, 6160.0, 5e-3),
        Check("Ratio of bending alone", "-", middle.ratios["Major flexure"], moment / 6160.0, 5e-3),
        Check("Warping stress at midspan", "ksi", warping, stress, 5e-3),
        Check(
            "Bending and warping",
            "-",
            middle.ratio,
            moment / 6160.0 + 16.0 / 27.0 * stress / 45.0,
            5e-3,
        ),
    ]


def curved_beam_twist(gj: float, ecw: float, ei: float, load: float = 1.0 / 12.0) -> float:
    """Midspan rotation (rad) of the beam of Example 8.3 under ``load``, with warping.

    The rotation vector of a section grows along the beam by ``θ'`` about its tangent and
    by ``M / EI`` about its radius. By symmetry it is a twist at midspan, and the supports
    hold the twist at the ends. ``θ'`` is that of :func:`curved_beam_closed_form`; the sum
    along the beam is Simpson's rule.
    """
    r, half = _PLAN_RADIUS, _PLAN_ANGLE / 2.0
    scale = load * r**2
    sine = scale / math.cos(half) / (gj + ecw / r**2)
    linear = scale / gj
    root = r * math.sqrt(gj / ecw)
    c = (linear - sine * math.cos(half)) / (root * math.cosh(root * half))

    def growth(angle: float) -> float:
        """What a length at ``angle`` adds to the twist at the support."""
        rate = sine * math.sin(angle) - linear * angle + c * math.sinh(root * angle)
        bending = scale * (math.cos(angle) / math.cos(half) - 1.0) / ei
        return rate * math.cos(half - angle) + bending * math.sin(half - angle)

    count = 200
    step = half / count
    total = sum(
        (1.0 if k in (0, count) else 4.0 if k % 2 else 2.0) * growth(k * step)
        for k in range(count + 1)
    )
    return total * step / 3.0 * r / math.cos(half)


def service_twist_model() -> Any:
    """The beam under its service load of 1.0 kip/ft."""
    project = plan_beam_model()
    pattern = project.load_patterns[0]
    for load in pattern.nodal_loads:
        load.forces = tuple(f / 1.5 for f in load.forces)
    pattern.name = project.analyses[0].name = "Service"
    return project


def _service_twist() -> list[Check]:
    from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
    from opensees_studio.services.steel_design import ishape_in_units, steel_frame_check

    project = service_twist_model()
    results = run_case(project, project.analyses[0])
    settings = DesignSettings(
        code="AISC 360-16", curved_twist_sets=[DesignLoadSet(source="case", ref_id=1)]
    )
    report = steel_frame_check(project, {1: results}, settings)
    row = report.plan_twist.rows[0]
    shape = ishape_in_units("W21X83", project.meta.units)
    gj, ecw, ei = 11200.0 * shape.J, 29000.0 * shape.Cw, 29000.0 * shape.Ix
    moment, _torque, second = curved_beam_closed_form(gj, ecw)
    stress = (moment / shape.Sx + 29000.0 * shape.ho * shape.bf / 4.0 * abs(second)) / 1.5
    exact = math.degrees(curved_beam_twist(gj, ecw, ei))
    return [
        Check("Twist at midspan", "°", row.twist, exact, 1e-2),
        Check("Elastic stress at midspan", "ksi", row.stress, stress, 1e-2),
    ]


CASES: list[Case] = [
    Case(
        "D-78",
        "AISC Design Guide 33: vertically curved member",
        "Design, AISC 360-16",
        "Ki = 0.55, Ko = 1.14 and 1.19; φcPn = 783, 815 and 726 kips; interaction 0.886 at the "
        "crown (Example 8.1, LRFD).",
        "W18X86 bent the hard way to a 40 ft radius over 120 degrees, both ends pinned, held out "
        "of its plane at five points; 120 kip at the crown and 75 kip at 41.4 degrees on each "
        "side, plus 1.2 times the self-weight, which the example does not list.",
        _arch,
        source=(Citation(AISC_DG33, item="Example 8.1", page="89-105", checked=READ),),
        read="Design → Steel Frame Check, with AISC 360-16: elements 1 and 18",
    ),
    Case(
        "D-79",
        "AISC Design Guide 33: beam curved in plan",
        "Design, AISC 360-16",
        "φbMn = 6,160 kip-in (Example 8.3). Statics of the curved beam and the solution of "
        "GJ θ' - ECw θ''' = T for the moment and the warping stress; the example takes a "
        "uniform torque of the same load instead, which gives 14.7 ksi and a ratio of 0.284.",
        "W21X83 on a 30 ft radius over 30 degrees, 1.5 kip/ft; the ends hold it against twist "
        "and are free to bend and to warp.",
        _plan_beam,
        source=(Citation(AISC_DG33, item="Example 8.3", page="133-142", checked=READ),),
        read="Design → Steel Frame Check, with AISC 360-16: element 8",
    ),
    Case(
        "D-80",
        "AISC Design Guide 33: twist in service of a beam curved in plan",
        "Design, AISC 360-16",
        "Statics of the curved beam, the solution of GJ θ' - ECw θ''' = T and the sum of its "
        "twist and bending along the beam. The example takes a uniform torque instead, which "
        "gives 1.67 degrees; its limit is 2 degrees.",
        "The beam of D-79 under its service load of 1.0 kip/ft. The analysis alone, with St. "
        "Venant torsion, gives 4.7 degrees.",
        _service_twist,
        source=(Citation(AISC_DG33, item="Example 8.3", page="133-142", checked=READ),),
        read="Design → Steel Frame Check: Twist in service of beams curved in plan",
    ),
]

__all__ = [
    "CASES",
    "arch_model",
    "curved_beam_closed_form",
    "curved_beam_twist",
    "plan_beam_model",
    "service_twist_model",
]
