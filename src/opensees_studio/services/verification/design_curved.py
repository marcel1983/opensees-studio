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
]

__all__ = ["CASES", "arch_model"]
