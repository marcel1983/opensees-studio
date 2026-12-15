"""ASCE 7-16 18.7.2 against SEAOC 2012 IBC SSDM Vol. 5, Design Example 2 (kips, inches).

The book follows ASCE 7-10 Chapter 18, whose equivalent lateral force
procedure is the one of 7-16 Section 18.7.2. The six levels have the linear
mode shape of the book's Table 2-13. Differences: the book rounds the
damping to two decimals before Table 18.7-1, and adds the hysteretic damping
βHD to the residual mode (7-16 takes μ = 1 there), which changes BR in Y.
"""

from __future__ import annotations

import pytest

from opensees_studio.core.design.asce7_dampers import damped_elf, damping_coefficient
from opensees_studio.core.design.damper_model import DampedLevel, DampedStructure

G = 386.1
LEVELS = [
    DampedLevel(name=n, weight=w, height=12.0 * h)
    for n, w, h in (
        ("2", 1266, 12),
        ("3", 1247, 24),
        ("4", 1238, 36),
        ("5", 1233, 48),
        ("6", 1228, 60),
        ("Roof", 614, 72),
    )
]


def _book(period: float, beta_v1: float, beta_vr: float) -> DampedStructure:
    return DampedStructure(
        levels=LEVELS,
        sds=1.0,
        sd1=0.6,
        sms=1.5,
        sm1=0.9,
        r=8.0,
        cd=5.5,
        omega0=3.0,
        period=period,
        beta_i=0.05,
        beta_v1=beta_v1,
        beta_vr=beta_vr,
        mu_d=1.5,
        mu_m=2.5,
        elf_period=1.2,
    )


def test_table_18_7_1():
    assert damping_coefficient(0.02) == 0.8
    assert damping_coefficient(0.30) == pytest.approx(1.8)
    assert damping_coefficient(0.46) == pytest.approx(2.28)
    assert damping_coefficient(0.63) == pytest.approx(2.79)
    assert damping_coefficient(1.5) == 4.0
    # below T0 linear from 1.0 at T = 0
    assert damping_coefficient(0.30, period=0.06, t0=0.12) == pytest.approx(1.4)


def test_x_direction_matches_the_book():
    r = damped_elf(_book(3.122, 0.25, 1.18), G)
    assert r.modes.w1 == pytest.approx(5495, abs=3)  # book 5495
    assert r.modes.gamma1 == pytest.approx(1.48, abs=0.005)  # book 1.48
    assert r.modes.wr == pytest.approx(1331, abs=3)
    assert r.beta_hd == pytest.approx(0.10, abs=0.005)  # book 0.10
    assert r.beta_1d == pytest.approx(0.46, abs=0.006)  # book 0.46
    assert r.b1d == pytest.approx(2.28, abs=0.03)  # book 2.28
    assert r.br == pytest.approx(4.0)  # book 4.00
    assert r.b1e == pytest.approx(1.81, abs=0.02)  # book 1.81
    assert r.cs1 == pytest.approx(0.033, abs=0.001)  # book 0.033
    assert r.csr == pytest.approx(0.12, abs=0.005)  # book 0.12
    assert r.v1 == pytest.approx(183, rel=0.015)  # book 183
    assert r.vr == pytest.approx(161, rel=0.01)  # book 161
    assert r.v == pytest.approx(244, rel=0.01)  # book 244
    assert r.v_min == pytest.approx(320, rel=0.01)  # book 320 = 0.75 x 425
    assert r.v_design == r.v_min
    assert r.d1d == pytest.approx(14.98, rel=0.01)  # book 14.98 in
    assert r.drd == pytest.approx(-0.88, abs=0.02)  # book -0.88 in
    assert r.dy == pytest.approx(9.73, rel=0.01)  # book 9.73 in
    assert r.levels[0].shear == pytest.approx(r.v_design)
    # book Table 2-21: drift ratios 1.76 to 1.98 %
    assert [round(lv.drift_ratio * 100, 2) for lv in r.levels] == pytest.approx(
        [1.98, 1.78, 1.78, 1.78, 1.78, 1.78], abs=0.02
    )
    assert any("Vmin" in n for n in r.notes)


def test_y_direction_matches_the_book():
    r = damped_elf(_book(2.055, 0.12, 0.59), G)
    assert r.b1d == pytest.approx(1.77, abs=0.03)  # book 1.77
    assert r.b1m == pytest.approx(2.13, abs=0.03)  # book 2.13
    assert r.b1e == pytest.approx(1.40, abs=0.02)  # book 1.40
    assert r.cs1 == pytest.approx(0.065, abs=0.001)  # book 0.065
    assert r.v1 == pytest.approx(359, rel=0.015)  # book 359
    assert r.d1d == pytest.approx(12.76, rel=0.01)  # book 12.76 in
    assert r.dy == pytest.approx(8.23, rel=0.01)  # book 8.23 in
    assert r.v > r.v_min  # book 414 > 320
    # 7-16: no hysteretic damping in the residual mode, so BR 2.82, not the book's 3.11
    assert r.br == pytest.approx(2.82, abs=0.01)


def test_effective_ductility_is_checked_against_eq_18_7_52():
    r = damped_elf(_book(3.122, 0.25, 1.18), G)
    # the elastic floor of Eq. 18.7-37 (B1E) governs D1D, so Eq. 18.7-52 gives 1.54 (book 1.54)
    assert r.d1d / r.dy == pytest.approx(1.54, abs=0.005)
    assert not any("18.7-52" in n for n in r.notes)  # within 5 % of the 1.5 given
    free = _book(3.122, 0.25, 1.18).model_copy(update={"mu_m": None})
    m = damped_elf(free, G)
    assert m.mu_m == pytest.approx(m.d1m / m.dy, rel=1e-6)


def test_ductility_over_mu_max_is_reported():
    d = _book(3.122, 0.25, 1.18).model_copy(update={"mu_d": 4.0})
    assert any("μmax" in n for n in damped_elf(d, G).notes)


def test_defaults_are_left_out_of_the_file():
    d = DampedStructure(
        levels=LEVELS[:1],
        sds=1,
        sd1=0.6,
        sms=1.5,
        sm1=0.9,
        r=8,
        cd=5.5,
        omega0=3,
        period=1.0,
        beta_v1=0.2,
    )
    dumped = d.model_dump()
    assert "mu_d" not in dumped and "elf_period" not in dumped and "beta_i" not in dumped
    assert DampedStructure.model_validate(dumped) == d
