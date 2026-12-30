"""Composite plate shear walls: AISC 360-22 I1.6 to I5 and AISC 341-22 H7 and H8.

The published numbers are those of FEMA P-2192-V1 (2020 NEHRP Provisions Design Examples),
chapter 5; the rest are closed forms.
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

from opensees_studio.core.design.composite_wall import (
    CouplingHinge,
    WallDemand,
    beam_requirements,
    beam_section,
    check_beam,
    check_wall,
    compression,
    coupled_demand,
    cracked_rigidity,
    foundation_moment,
    nominal_moment,
    requirements,
    seismic_requirements,
    shear_strength,
    tension,
    tie_alpha,
    tie_force,
    wall_ratios,
    wall_section,
)
from opensees_studio.core.design.composite_wall_model import (
    CompositeWall,
    CompositeWallSettings,
    FilledCouplingBeam,
    WallTies,
)

WC = 0.150 / 1728.0
TIES = {
    "diameter": 0.75,
    "fy": 50.0,
    "vertical": 14.0,
    "horizontal": 14.0,
    "base_vertical": 12.0,
    "base_horizontal": 12.0,
}


def _wall(**changes: object) -> CompositeWall:
    values: dict = dict(
        name="W", shape="L", length=144.0, thickness=16.0, plate=0.5, end_plate=0.5, flange=144.0,
        fy=50.0, fc=6.0, wc=WC, ties=WallTies(**TIES), system="coupled",
    )  # fmt: skip
    return CompositeWall(**{**values, **changes})


def _straight(**changes: object) -> CompositeWall:
    return _wall(**{"shape": "planar", "flange": 0.0, "system": "none", **changes})


def _section(wall: CompositeWall):  # type: ignore[no-untyped-def]
    return wall_section(wall, wc_pcf=150.0, inch=1.0, ksi=1.0)


def _beam(**changes: object):  # type: ignore[no-untyped-def]
    values: dict = dict(name="B", h=24.0, b=16.0, tf=0.5, tw=0.375, fy=50.0, fc=6.0, wc=WC)
    return beam_section(
        FilledCouplingBeam(**{**values, **changes}), wc_pcf=150.0, inch=1.0, ksi=1.0
    )


# ──────────────────────────── the published example ────────────────────────────
def test_the_l_walls_of_the_nehrp_example() -> None:
    """Two walls make its pair, so every number is of two."""
    s = _section(_wall())
    assert 2 * s.As == pytest.approx(604.0)
    assert 2 * s.Ag == pytest.approx(8704.0)
    assert 2 * s.rigidity(True) == pytest.approx(6.17e10, rel=0.01)
    assert 2 * tension(s, "LRFD").nominal == pytest.approx(30200.0)
    assert 2 * nominal_moment(s, 9219.0 / 2) == pytest.approx(1598236.0, rel=0.005)
    pressed = nominal_moment(s, -20644.0 / 2, positive=False)
    assert 2 * pressed == pytest.approx(1761166.0, rel=0.005)
    # The secant rigidities it reads from moment-curvature analyses at 0.6 Mmax.
    assert 2 * cracked_rigidity(s, 9219.0 / 2, positive=True) == pytest.approx(5.55e10, rel=0.02)
    assert 2 * cracked_rigidity(s, -20644.0 / 2, positive=False) == pytest.approx(7.21e10, rel=0.02)
    assert shear_strength(304.0, 8100.0, s.steel, 4500.0, "LRFD").nominal == pytest.approx(
        14787.0, rel=0.01
    )
    assert tie_alpha(16.0, 0.5, 0.75) == pytest.approx(10.07, abs=0.01)
    assert all(q.met for q in requirements(s))
    assert all(q.met for q in seismic_requirements(s, height=3700.0, ry=1.1, method="LRFD"))


def test_the_coupling_beam_of_the_nehrp_example() -> None:
    b = _beam()
    assert b.As == pytest.approx(33.25)
    assert b.plastic_moment() / 12 == pytest.approx(1407.0, rel=1e-3)
    assert b.plastic_moment(ry=1.1, rc=1.5) / 12 == pytest.approx(1582.6, rel=1e-3)
    assert b.shear_nominal() == pytest.approx(592.0, rel=2e-3)
    assert b.shear_nominal(ry=1.1, rc=1.5) == pytest.approx(657.0, rel=2e-3)
    found = check_beam(b, moment=835.0 * 12, shear=167.0, span=120.0, ry=1.1, method="LRFD", rc=1.5)
    assert found.moment_ratio == pytest.approx(0.66, abs=0.01)
    assert found.shear_ratio == pytest.approx(0.31, abs=0.01)
    assert found.connection_shear == pytest.approx(380.0, rel=2e-3)
    limits = beam_requirements(b, span=120.0, wall_thickness=16.0, ry=1.1, rc=1.5)
    # The example accepts 61.3 against 61.1; the check does not.
    assert [q.name for q in limits if not q.met] == ["H8-5 web, hc/tw"]


def test_the_mechanism_of_the_nehrp_example() -> None:
    hinges = [CouplingHinge(1583.0, 10.0, 835.0)] * 36  # two beams per storey, kip and ft
    found = coupled_demand(
        hinges, overturning=217217.0, distance=27.0, share_tension=5.55 / (5.55 + 7.21)
    )
    assert found.amplifier == pytest.approx(2.27, abs=0.01)
    assert found.axial == pytest.approx(13673.0, rel=1e-3)
    assert found.moment == pytest.approx(125077.0, rel=5e-3)
    assert found.tension_wall == pytest.approx(54403.0, rel=5e-3)
    assert found.compression_wall == pytest.approx(70675.0, rel=5e-3)


# ──────────────────────────── closed forms ────────────────────────────
def test_a_straight_wall_against_its_closed_form() -> None:
    s = _section(_straight())
    core, fc = 15.0, 0.85 * 6.0
    assert s.As == pytest.approx(2 * 144 * 0.5 + 2 * core * 0.5)
    assert s.centroid == pytest.approx((72.0, 0.0))
    # The neutral axis at c from the pressed end: 4 t c Fy + fc core (c - te) = 2 t L Fy.
    c = (2 * 0.5 * 144 * 50 + fc * core * 0.5) / (4 * 0.5 * 50 + fc * core)
    plates = 2 * 0.5 * 50 * (c * (72 - c / 2) + (144 - c) * (c / 2))
    ends = 2 * core * 0.5 * 50 * 71.75
    concrete = fc * core * (c - 0.5) * (72 - (c + 0.5) / 2)
    assert nominal_moment(s, 0.0) == pytest.approx(plates + ends + concrete, rel=1e-9)
    assert nominal_moment(s, 0.0, positive=False) == pytest.approx(nominal_moment(s, 0.0))


def test_half_round_ends_against_their_closed_form() -> None:
    s = _section(_straight(ends="half_round", ties=WallTies(**TIES)))
    r1, r0, b, fc = 8.0, 7.5, 144.0 - 16.0, 0.85 * 6.0
    ring, core = math.pi * (r1**2 - r0**2) / 2, math.pi * r0**2 / 2
    assert s.As == pytest.approx(2 * ring + 2 * b * 0.5, rel=1e-6)
    assert s.Ac == pytest.approx(2 * core + 15 * b, rel=1e-6)
    at_ring = 4 / (3 * math.pi) * (r1**3 - r0**3) / (r1**2 - r0**2)
    at_core = 4 * r0 / (3 * math.pi)
    # C-H7-2, with 0.85 f'c.
    c = (2 * b * 0.5 * 50 - core * fc) / (4 * 0.5 * 50 + 15 * fc)
    expected = 2 * ring * 50 * (b / 2 + at_ring) + core * fc * (b / 2 + at_core)
    expected += 2 * 0.5 * 50 * c * (b - c) + 15 * c * fc * (b - c) / 2
    assert nominal_moment(s, 0.0) == pytest.approx(expected, rel=1e-4)


def test_round_tubes_at_the_ends_add_their_areas() -> None:
    s = _section(_straight(ends="round", end_diameter=24.0))
    tubes = 2 * math.pi * (12.0**2 - 11.5**2)
    reach = math.sqrt(12.0**2 - 8.0**2)
    assert s.As == pytest.approx(tubes + 2 * 0.5 * (144 - 24 - 2 * reach), rel=1e-6)
    assert s.shear_areas(True)[0] == pytest.approx(2 * 0.5 * (144 - 48))


def test_the_curve_agrees_with_the_distribution_at_its_neutral_axis() -> None:
    s = _section(_wall(shape="C", length=240.0, flange=100.0))
    face, about = s.face(False)
    for axis in np.linspace(float(face.lo.min()) + 0.3, float(face.hi.max()) - 0.3, 17):
        n, m = face.forces(float(axis), 50.0, 5.1, about)
        assert face.plastic(n, 50.0, 5.1, about) == pytest.approx(max(m, 0.0), rel=1e-9, abs=1e-6)


def test_compression_buckles_between_floors() -> None:
    s = _section(_straight())
    pno = 50.0 * s.As + 0.85 * 6.0 * s.Ac
    assert compression(s, "LRFD", length=0.0).nominal == pytest.approx(pno)
    ei = 29000.0 * (16**3 - 15**3) / 12 + 0.35 * s.Ec * 15**3 / 12
    ratio = (50.0 + 0.85 * 6.0 * 15) / (math.pi**2 * ei / 204.0**2)
    assert compression(s, "ASD", length=204.0).available == pytest.approx(pno * 0.658**ratio / 1.67)
    assert compression(s, "LRFD", length=2000.0).equation.endswith("I2-3")


def test_many_demands_at_once_give_the_ratios_of_each() -> None:
    s = _section(_wall(shape="C", length=240.0, flange=100.0))
    rng = np.random.default_rng(3)
    n, m, v, ma, va = (rng.uniform(-1.0, 1.0, 25) * k for k in (9000.0, 6e5, 3000.0, 2e5, 2000.0))
    for method in ("LRFD", "ASD"):
        many = wall_ratios(s, n, m, v, ma, va, method, length=168.0)
        for k in range(25):
            demand = WallDemand(*(float(a[k]) for a in (n, m, v, ma, va)))
            one = check_wall(s, demand, method, length=168.0)
            assert many[k] == pytest.approx(one.ratio, rel=1e-9)


# ──────────────────────────── requirements ────────────────────────────
def test_thin_plates_and_wide_ties_are_refused() -> None:
    wide = WallTies(diameter=0.5, fy=50.0, vertical=20.0, horizontal=12.0)
    found = {q.name: q.met for q in requirements(_section(_straight(ties=wide)))}
    assert not found["I1-4 plate between ties, b/t"]
    assert not found["I1.6b tie spacing ≤ tsc"]
    assert not found["I1-5 tie spacing / t"]
    thin = _section(_straight(plate=0.05, end_plate=0.05))
    assert not requirements(thin)[0].met


def test_the_uncoupled_wall_with_round_ends() -> None:
    wall = _straight(ends="half_round", end_plate=0.75, system="uncoupled")
    s = _section(wall)
    found = seismic_requirements(s, height=500.0, ry=1.1, method="LRFD")
    assert [q.met for q in found] == [True, True, True, False]
    w = 12.0
    t1, t2 = 2 * 0.25 * 50, 0.5 * 50 * 16 / 4 * 6 / (18 * (16 / w) ** 2 + 1)
    assert tie_force(s) == pytest.approx(t1 + t2)
    low = seismic_requirements(s, height=400.0, ry=1.1, method="LRFD")
    assert not low[0].met
    assert seismic_requirements(_section(_straight()), height=1.0, ry=1.1, method="LRFD") == []


def test_the_foundation_takes_the_expected_moment() -> None:
    for system, factor in (("uncoupled", 1.1), ("coupled", 1.2)):
        s = _section(_straight(system=system))
        expected = factor * nominal_moment(s, -500.0, ry=1.1, rc=1.3)
        assert foundation_moment(s, -500.0, positive=True, ry=1.1) == pytest.approx(expected)


def test_stronger_beams_than_the_moment_needs_leave_nothing_to_the_walls() -> None:
    found = coupled_demand([CouplingHinge(100.0, 10.0, 200.0)], overturning=50.0, distance=20.0)
    assert found.amplifier == 1.0
    assert found.moment == 0.0


@pytest.mark.parametrize(
    "changes",
    [
        {"plate": 8.0},
        {"flange": 10.0},
        {"length": 16.0},
        {"ends": "half_round"},
        {"system": "uncoupled"},
        {"shape": "planar", "ends": "round", "end_diameter": 10.0},
        {"shape": "planar", "ends": "round", "end_diameter": 80.0},
        {"shape": "planar", "ends": "half_round"},
        {"shape": "C", "length": 32.0},
    ],
)
def test_impossible_walls(changes: dict) -> None:
    with pytest.raises(ValidationError):
        _wall(**changes)


def test_names_are_used_once() -> None:
    with pytest.raises(ValidationError):
        CompositeWallSettings(
            walls=[_wall()], beams=[replace(_beam()).beam.model_copy(update={"name": "w"})]
        )
