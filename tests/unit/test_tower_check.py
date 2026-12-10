"""TIA-222-H chapter 4 check of lattice tower members (core.towers.check, services.tower_check)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from opensees_studio.core.towers.check import (
    MemberDemand,
    MemberShape,
    TowerCheckError,
    check_member,
    equal_angle_rz,
    member_shape,
)
from opensees_studio.services.tower_check import _axial_tension, member_demands

E = 29000.0  # ksi, inches
FY = 36.0


def _angle() -> MemberShape:
    return MemberShape("angle", 4.0, 0.375, 2.86, equal_angle_rz(4.0, 0.375))


def test_rz_of_an_equal_angle_by_hand() -> None:
    b, t = 4.0, 0.375
    area = t * (2 * b - t)
    c = (b * t * b / 2 + (b - t) * t * t / 2) / area
    ix = t * b**3 / 3 + (b - t) * t**3 / 3 - area * c**2
    ixy = abs(b * t * (b / 2 - c) * (t / 2 - c) + (b - t) * t * (t / 2 - c) * ((b + t) / 2 - c))
    assert equal_angle_rz(b, t) == pytest.approx(math.sqrt((ix - ixy) / area), rel=1e-12)
    # AISC tabulates 0.776 in with the fillet; sharp corners give a little more.
    assert equal_angle_rz(b, t) == pytest.approx(0.776, rel=0.02)


def test_a_leg_takes_k_1_and_the_angle_curve() -> None:
    shape = _angle()
    length = 100.0 * shape.r_min  # L/r = 100
    check = check_member(1, "leg", "L4X4X3/8", shape, length, FY, E, MemberDemand(35.0, "C1"))
    # w/t = 8.67 < 0.47 sqrt(E/Fy): F'y = Fy; Fe = 28.62 ksi above pi^2/4.44^2 Fy.
    fe = math.pi**2 * E / 100.0**2
    assert check.klr == pytest.approx(100.0)
    assert check.compression_strength == pytest.approx((1 - 0.25 * FY / fe) * FY * 2.86)
    assert check.compression_strength == pytest.approx(70.585, rel=1e-4)
    assert check.compression_ratio == pytest.approx(35.0 / check.compression_strength)
    assert check.limit == 150.0 and check.governing == "C1" and check.ok


def test_half_of_an_x_uses_table_4_4() -> None:
    shape = _angle()
    length = 80.0 * shape.r_min
    demand = MemberDemand(1.0, "C", 0.0, "")
    plain = check_member(2, "diagonal", "L", shape, length, FY, E, demand)
    in_x = check_member(2, "diagonal", "L", shape, length, FY, E, demand, in_x=True)
    assert plain.klr == pytest.approx(60 + 0.5 * 80)
    assert in_x.klr == pytest.approx(30 + 0.75 * 80)
    assert plain.limit == 200.0


def test_tension_only_member() -> None:
    shape = _angle()
    check = check_member(
        3, "diagonal", "L", shape, 250.0 * shape.r_min, FY, E, MemberDemand(0.0, "", 50.0, "T")
    )
    assert check.tension_strength == pytest.approx(0.9 * FY * 2.86)
    assert check.limit == 300.0 and check.governing == "T" and not check.slender


def test_a_slender_leg_fails() -> None:
    shape = _angle()
    check = check_member(4, "leg", "L", shape, 151.0 * shape.r_min, FY, E, MemberDemand(1.0, "C"))
    assert check.slender and not check.ok


def test_unequal_angles_are_refused() -> None:
    from opensees_studio.core.sections import AngleShape, ElasticSection

    section = ElasticSection(
        id=1,
        name="L4X3",
        E=E,
        A=2.0,
        Iz=1.0,
        Iy=1.0,
        G=1.0,
        J=1.0,
        shape=AngleShape(d=4.0, b=3.0, t=0.25),
    )
    with pytest.raises(TowerCheckError, match="equal-leg"):
        member_shape(section)


def test_axial_force_signs() -> None:
    # Internal forces: N compression positive at both ends.
    assert _axial_tension(np.array([[5.0, 0, 0, 0, 0, 0, 4.0, 0, 0, 0, 0, 0]])) == (-5.0, -4.0)
    sets = [
        ("A", {7: np.array([[5.0] + [0.0] * 5 + [4.0] + [0.0] * 5])}),
        ("B", {7: np.array([[-3.0] + [0.0] * 5 + [-2.0] + [0.0] * 5])}),
    ]
    demand = member_demands([7], sets)[7]
    assert (demand.compression, demand.compression_by) == (5.0, "A")
    assert (demand.tension, demand.tension_by) == (3.0, "B")
