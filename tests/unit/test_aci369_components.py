"""The tables of ACI 369.1-22 for joints, walls, coupling beams and slab-column connections."""

from __future__ import annotations

import math

import pytest

from opensees_studio.core.design import aci369_components as t


def _line(found) -> tuple[float, ...]:  # type: ignore[no-untyped-def]
    return found.a, found.b, found.c, found.io, found.ls, found.cp


@pytest.mark.parametrize(
    ("interior", "axial", "hooped", "shear", "expected"),
    [
        (True, 0.0, True, 1.0, (0.015, 0.03, 0.2, 0.0, 0.02, 0.03)),
        (True, 0.5, True, 1.2, (0.015, 0.025, 0.2, 0.0, 0.015, 0.025)),
        (True, 0.1, False, 2.0, (0.005, 0.015, 0.2, 0.0, 0.01, 0.015)),
        (False, 0.1, True, 1.5, (0.01, 0.015, 0.2, 0.0, 0.01, 0.015)),
        (False, 0.4, False, 1.0, (0.0, 0.0075, 0.0, 0.0, 0.005, 0.0075)),
        # Half way in both: the mean of the four lines.
        (True, 0.25, True, 1.35, (0.015, 0.02375, 0.2, 0.0, 0.01625, 0.02375)),
    ],
)
def test_the_joint_table(interior, axial, hooped, shear, expected) -> None:  # type: ignore[no-untyped-def]
    found = t.joint_limits(interior=interior, axial_ratio=axial, hooped=hooped, shear_ratio=shear)
    assert _line(found) == pytest.approx(expected)


def test_no_table_accepts_more_at_a_better_level() -> None:
    """IO ≤ LS ≤ CP ≤ b everywhere, which the joint line printed with b = 0.2 also meets."""
    found = [
        t.joint_limits(interior=i, axial_ratio=n, hooped=h, shear_ratio=v)
        for i in (True, False)
        for h in (True, False)
        for n in (0.0, 0.2, 0.5)
        for v in (1.0, 1.3, 2.0)
    ]
    found += [t.slab_column_limits(g / 20.0, c) for g in range(15) for c in (True, False)]
    for detail in ("conforming", "nonconforming"):
        for v in (2.0, 4.0, 7.0):
            found.append(t.coupling_flexure_limits(0.004, detail, v))  # type: ignore[arg-type]
            found.append(t.coupling_shear_limits(detail, v))  # type: ignore[arg-type]
    for limits in found:
        assert limits.io <= limits.ls <= limits.cp <= limits.b + 1e-12
        assert limits.a <= limits.b + 1e-12


def test_the_joint_strength() -> None:
    common = {"hc_hb": 0.81, "axial_ratio": 0.42}
    assert t.joint_gamma("interior", transverse_beams=True, hooped=True, **common) == 20.0
    # 13 √0.81 (1 + 4/9 (0.42 - 0.15)) = 13 x 0.9 x 1.12
    found = t.joint_gamma("interior", transverse_beams=False, hooped=False, **common)
    assert found == pytest.approx(13.0 * 0.9 * 1.12)
    assert t.joint_gamma("knee", transverse_beams=True, hooped=False, **common) == 4.0
    # An aspect ratio above one does not count, nor strength above the joint with hoops.
    tall = t.joint_gamma(
        "exterior", transverse_beams=False, hooped=False, hc_hb=2.0, axial_ratio=0.9
    )
    assert tall == pytest.approx(12.0)
    # bb = 12, bc = hc = 24 in.: the least of 18, 12 + 2 x 6 and 24.
    assert t.joint_width(12.0, 24.0, 24.0) == pytest.approx(18.0)
    # 15 √4000 psi on 400 in² = 379.5 kip; one MPa is 0.1450377 ksi.
    ksi = 0.1450377377
    assert t.joint_strength(15.0, 400.0, 4.0, 1.0, ksi) == pytest.approx(
        15.0 * math.sqrt(4000.0) * 400.0 / 1000.0
    )
    assert t.joint_strength(15.0, 400.0, 4.0, 0.85, ksi) == pytest.approx(
        0.75 * 15.0 * math.sqrt(4000.0) * 400.0 / 1000.0
    )


def test_a_conforming_wall() -> None:
    corner = t.conforming_wall_limits(
        theta_y=0.004, slenderness=5.0, shear_ratio=3.0, axial_ratio=0.05
    )
    assert _line(corner) == pytest.approx((0.032, 0.040, 0.5, 0.0068, 0.030, 0.034))
    # Half way in lw c / b² (40), in shear (5) and in axial load (0.15).
    middle = t.conforming_wall_limits(
        theta_y=0.0, slenderness=40.0, shear_ratio=5.0, axial_ratio=0.15
    )
    d = (0.032 + 0.026 + 0.012 + 0.011) / 4.0
    e = (0.040 + 0.032 + 0.020 + 0.014) / 4.0
    assert _line(middle) == pytest.approx((d, e, 0.15, 0.1 * d, 0.75 * e, 0.85 * e))
    # e is not less than d: 0.014 against 0.018 with overlapping hoops.
    slender = t.conforming_wall_limits(
        theta_y=0.0, slenderness=70.0, shear_ratio=4.0, axial_ratio=0.2, overlapping_hoops=True
    )
    assert slender.a == slender.b == pytest.approx(0.018)


def test_a_nonconforming_wall() -> None:
    def found(**changes):  # type: ignore[no-untyped-def]
        values = {
            "theta_y": 0.0,
            "slenderness": 10.0,
            "axial_ratio": 0.0,
            "ash_ratio": 0.6,
            "spacing_ratio": 8.0,
            "rho_lw": 0.003,
            "boundary_ties": True,
        }
        return t.nonconforming_wall_limits(**(values | changes))

    assert (found().a, found().b) == pytest.approx((0.024, 0.035))
    # The poorer of the two details decides.
    assert found(spacing_ratio=12.0).a == pytest.approx((0.024 + 0.019) / 2.0)
    assert found(ash_ratio=0.2).a == pytest.approx(0.019)
    # Little web steel: 0.4 at 0.001, 1.0 at 0.0025 or once lw c / b² reaches 20.
    assert found(rho_lw=0.001).a == pytest.approx(0.4 * 0.024)
    assert found(rho_lw=0.00175).a == pytest.approx(0.7 * 0.024)
    assert found(rho_lw=0.001, slenderness=20.0).a == pytest.approx(found(slenderness=20.0).a)
    # No ties at the ends and more than 0.08 Ag f'c.
    bare = found(axial_ratio=0.09, boundary_ties=False, ash_ratio=0.0, spacing_ratio=math.inf)
    assert (bare.a, bare.b) == pytest.approx((0.019, 0.8 * 0.035))


def test_walls_controlled_by_shear() -> None:
    assert _line(t.shear_wall_limits(0.05))[3:] == (0.004, 0.015, 0.020)
    assert _line(t.shear_wall_limits(0.06))[3:] == (0.004, 0.0075, 0.010)


def test_coupling_beams() -> None:
    found = t.coupling_flexure_limits(0.004, "nonconforming", 4.5)
    assert _line(found) == pytest.approx((0.015, 0.030, 0.375, 0.0055, 0.015, 0.030))
    assert t.coupling_flexure_limits(0.0, "diagonal", 9.0).cp == pytest.approx(0.05)
    found = t.coupling_shear_limits("conforming", 9.0)
    assert _line(found) == pytest.approx((0.016, 0.024, 0.30, 0.005, 0.016, 0.024))
    assert (t.coupling_stiffness(2.0), t.coupling_stiffness(6.0)) == pytest.approx((0.10, 0.20))


def test_slab_column_connections() -> None:
    assert _line(t.slab_column_limits(0.3, True)) == pytest.approx(
        (0.025, 0.035, 0.2, 0.005, 0.025, 0.035)
    )
    assert t.slab_column_limits(0.7, True).cp == pytest.approx(0.02)
    assert not t.slab_column_limits(0.6, False).elastic
    assert t.slab_column_limits(0.61, False).elastic


def test_ratios_to_the_root_of_fc_are_in_psi() -> None:
    # 100 kip on 200 in² of 4 ksi: 500 psi over 63.2.
    assert t.root_psi_ratio(100.0, 200.0, 4.0, 0.1450377377) == pytest.approx(
        500.0 / math.sqrt(4000.0)
    )
    assert t.wall_conforming_steel(4.0, 60.0, 0.1450377377) == pytest.approx(
        6.0 * math.sqrt(4000.0) / 60000.0
    )
