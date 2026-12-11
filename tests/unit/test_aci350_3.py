"""ACI 350.3-20, rectangular tanks: the equations of Chapters 4 and 9 by hand."""

from __future__ import annotations

import math

import pytest

from opensees_studio.core.tanks.aci350_3 import (
    Aci3503Error,
    RectangularTankSeismic,
    convective_coefficient,
    convective_height_ebp,
    convective_height_ibp,
    convective_per_height,
    convective_period,
    convective_ratio,
    effective_mass_coefficient,
    impulsive_height_ebp,
    impulsive_height_ibp,
    impulsive_per_height,
    impulsive_ratio,
    rectangular_tank_forces,
)


@pytest.mark.parametrize(
    ("ratio", "wi", "wc"),
    # Read off Fig. 9.2.1 (two decimals).
    [(0.5, 0.94, 0.13), (2.0, 0.54, 0.48), (8.0, 0.14, 0.79)],
)
def test_effective_weights_match_fig_9_2_1(ratio: float, wi: float, wc: float) -> None:
    assert impulsive_ratio(ratio) == pytest.approx(wi, abs=0.01)
    assert convective_ratio(ratio) == pytest.approx(wc, abs=0.01)


def test_heights_match_figs_9_2_2_and_9_2_3() -> None:
    assert impulsive_height_ebp(1.0) == pytest.approx(0.5 - 0.09375)
    assert impulsive_height_ebp(2.0) == 0.375
    assert convective_height_ebp(2.0) == pytest.approx(0.58, abs=0.01)
    assert convective_height_ebp(0.5) == pytest.approx(0.84, abs=0.01)
    assert impulsive_height_ibp(0.5) == 0.45
    assert impulsive_height_ibp(8.0) == pytest.approx(3.33, abs=0.03)
    assert convective_height_ibp(8.0) == pytest.approx(6.8, abs=0.1)


def test_convective_period_matches_fig_9_2_4() -> None:
    # L/HL = 2: 2π/λ = 0.65 in inch-pound units (L in ft); the same tank in metres.
    feet = 0.3048
    length = 20.0 * feet
    assert convective_period(length, length / 2.0) == pytest.approx(
        0.65 * math.sqrt(20.0), rel=0.01
    )


def test_epsilon_and_convective_coefficient() -> None:
    assert effective_mass_coefficient(2.0) == pytest.approx(0.0151 * 4 - 0.1908 * 2 + 1.021)
    assert effective_mass_coefficient(0.1) == 1.0
    assert convective_coefficient(0.4, 1.0, 2.0, 8.0) == pytest.approx(0.3)
    assert convective_coefficient(0.4, 0.1, 2.0, 8.0) == pytest.approx(0.15)
    assert convective_coefficient(0.4, 1.0, 10.0, 8.0) == pytest.approx(1.5 * 0.4 * 8.0 / 100.0)


def test_the_distributions_carry_half_the_force_at_its_height() -> None:
    depth, n = 4.0, 4000
    dy = depth / n
    for h, per in ((1.5, impulsive_per_height), (2.2, convective_per_height)):
        ys = [(k + 0.5) * dy for k in range(n)]
        values = [per(100.0, depth, h, y) for y in ys]
        assert sum(values) * dy == pytest.approx(50.0, rel=1e-6)
        assert sum(v * y for v, y in zip(values, ys, strict=True)) * dy == pytest.approx(
            50.0 * h, rel=1e-4
        )
    # A high convective centre (h ≥ 2/3 HL) loads only the top.
    assert convective_per_height(100.0, depth, 3.0, 0.5) == 0.0
    ys = [(k + 0.5) * dy for k in range(n)]
    total = sum(convective_per_height(100.0, depth, 3.0, y) for y in ys) * dy
    assert total == pytest.approx(50.0, rel=1e-3)


def test_forces_by_hand() -> None:
    tank = RectangularTankSeismic(
        length=12.0,
        width=8.0,
        liquid_depth=4.0,
        wall_height=5.0,
        wall_thickness=0.3,
        sds=1.0,
        sd1=0.6,
        importance=1.25,
        ri=2.25,
        roof_weight=200.0,
    )
    f = rectangular_tank_forces(tank)
    wl = 9.81 * 12 * 8 * 4
    assert f.liquid_weight == pytest.approx(wl)
    assert f.wi == pytest.approx(impulsive_ratio(3.0) * wl)
    k = 1.0 * 1.25 / 2.25
    assert f.pi == pytest.approx(k * f.wi)
    assert f.pr == pytest.approx(k * 200.0)
    eps = effective_mass_coefficient(3.0)
    assert f.pw == pytest.approx(k * eps * 24 * 0.3 * 8 * 5)
    assert f.pw_all == pytest.approx(k * eps * 24 * 0.3 * 5 * 2 * (8 + 12))
    assert f.pc == pytest.approx(convective_coefficient(0.6, 1.0, f.tc, 8.0) * 1.25 * f.wc)
    assert f.base_shear == pytest.approx(math.hypot(f.pi + f.pw_all + f.pr, f.pc))
    assert f.vertical_acceleration == pytest.approx(1.0 * 1.25 * (2 / 3) / 2.25)
    low = rectangular_tank_forces(
        RectangularTankSeismic(
            length=12, width=8, liquid_depth=4, wall_height=5, wall_thickness=0.3,
            sds=0.3, sd1=0.2, ri=3.5,
        )
    )  # fmt: skip
    assert low.vertical_acceleration == pytest.approx(0.2 * 0.3)


def test_bad_numbers_are_refused() -> None:
    with pytest.raises(Aci3503Error):
        rectangular_tank_forces(
            RectangularTankSeismic(
                length=12, width=8, liquid_depth=6, wall_height=5, wall_thickness=0.3,
                sds=1.0, sd1=0.5,
            )
        )  # fmt: skip
