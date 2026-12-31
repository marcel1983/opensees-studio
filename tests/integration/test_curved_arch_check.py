"""The steel check of an arch no longer depends on how many pieces draw it."""

from __future__ import annotations

import math

import pytest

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
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.steel_design import steel_frame_check

E = 200e9
SPAN, RISE, LOAD = 24.0, 6.0, 20e3


def _arch(pieces: int) -> Project:
    xs = [SPAN * k / pieces for k in range(pieces + 1)]
    ends = (0, pieces)
    return Project(
        meta=ProjectMeta(name="Arch", units=UnitSystem.SI_M_N),
        nodes=[
            Node(
                id=k + 1,
                coords=(x, 0.0, 4.0 * RISE * x * (SPAN - x) / SPAN**2),
                restraint=(True, True, True, True, False, True) if k in ends else (False,) * 6,
            )
            for k, x in enumerate(xs)
        ],
        sections=[
            shape_to_elastic_section(
                get_shape("W10X49"), elastic_modulus=E, shear_modulus=77e9, section_id=1, ndm=3
            )
        ],
        elements=[
            ElasticBeamColumn(id=k, nodes=(k, k + 1), section_id=1) for k in range(1, pieces + 1)
        ],
        time_series=[LinearTimeSeries(id=1, name="Ramp")],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                name="Uniform on plan",
                time_series_id=1,
                nodal_loads=[
                    NodalLoad(node_id=k, forces=(0, 0, -LOAD * SPAN / pieces, 0, 0, 0))
                    for k in range(2, pieces + 1)
                ],
            )
        ],
        analyses=[StaticCase(id=1, name="D", pattern_ids=[1])],
    )


def test_an_unbraced_arch_is_checked_with_its_developed_length() -> None:
    ratios = []
    for pieces in (12, 24):
        project = _arch(pieces)
        results = OpenSeesRunner(project).run(project.analyses[0])
        report = steel_frame_check(project, {1: results}, DesignSettings())
        worst = max(report.members, key=lambda m: m.ratios["Compression"])
        assert worst.unbraced == pytest.approx((worst.member_length,) * 3)
        ratios.append(worst.ratios["Compression"])
    # By hand, elastic buckling about the minor axis (E3-3) over the developed length:
    # Pr = w L²/8H √(1 + 16 (H/L)²) (Design Guide 33, Eq. 6-2) = 339 kN at the support.
    developed = 0.5 * SPAN * (math.sqrt(2.0) + math.asinh(1.0))
    iy = 93.4 * 0.0254**4
    pr = LOAD * SPAN**2 / (8 * RISE) * math.sqrt(2.0)
    pc = 0.9 * 0.877 * math.pi**2 * E * iy / developed**2
    assert ratios[1] == pytest.approx(pr / pc, rel=0.03)
    assert ratios[0] == pytest.approx(ratios[1], rel=0.03)
    assert ratios[0] > 1.0
