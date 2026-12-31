"""The equations of Design Guide 33, Chapter 6, against its Example 8.1 and closed forms."""

from __future__ import annotations

import math

import numpy as np
import pytest

from opensees_studio.core.design import arch
from opensees_studio.services import arch_design
from opensees_studio.services.arch_design import arch_form
from opensees_studio.services.design_i18n import translate_design

# Example 8.1: W18X86, E = 29,000 ksi, G = 11,200 ksi, R = 480 in.
E, G, IY, J, CW, R = 29000.0, 11200.0, 175.0, 4.10, 13600.0, 480.0


@pytest.mark.parametrize(("angle", "ko", "closing"), [(18.6, 1.14, 1.30), (20.7, 1.19, 1.36)])
def test_the_factors_of_example_8_1(angle: float, ko: float, closing: float) -> None:
    theta = math.radians(angle)
    length = R * theta
    k = arch.out_of_plane_k(theta, length=length, inertia=IY, gj_over_e=G * J / E, warping=CW)
    assert k == pytest.approx(ko, abs=0.006)
    found, opening = arch.ltb_factors(theta, R, length=length, ei=E * IY, gj=G * J, ecw=E * CW)
    assert found == pytest.approx(closing, abs=0.006)
    if angle == 20.7:
        assert opening == pytest.approx(1.73 / 2.39, abs=0.004)
    # Eq. 6-11a: the two moments are the roots of one quadratic, so with Mes they multiply to
    # 1 - (θb / π)².
    assert found * opening == pytest.approx(1.0 - (theta / math.pi) ** 2)


def test_in_plane_factors_and_snap_through_limits() -> None:
    assert arch.in_plane_k("circular", 0.288, fixed=False) == 0.55
    assert arch.in_plane_k("circular", 0.35, fixed=False) == 0.60
    assert arch.in_plane_k("circular", 0.2, fixed=True) == 0.40
    assert arch.in_plane_k("parabolic", 0.7, fixed=False) == 0.50
    assert arch.in_plane_k("parabolic", 0.3, fixed=True) == 0.35
    assert arch.in_plane_k("circular", 0.05, fixed=False) is None
    assert arch.in_plane_k("circular", 0.6, fixed=False) is None
    assert arch.minimum_span_slenderness(0.10, fixed=False) == 59.0
    assert arch.minimum_span_slenderness(0.125, fixed=True) == pytest.approx(110.5)
    assert arch.minimum_span_slenderness(0.25, fixed=True) == 0.0


def test_the_amplifier_and_the_local_factors() -> None:
    assert arch.amplifier(182.0, 1420.0, alpha=1.0) == pytest.approx(1.15, abs=0.004)
    assert arch.amplifier(121.0, 1420.0, alpha=1.6) == pytest.approx(1.16, abs=0.004)
    assert arch.amplifier(-5.0, 10.0, alpha=1.0) == 1.0
    assert arch.amplifier(20.0, 10.0, alpha=1.0) == 1e6
    # Eq. 6-28 gives 1.01 in the example, taken as 1.
    assert arch.flange_factor_i(11.1, 0.770, R) == 1.0
    assert arch.flange_factor_i(11.1, 0.770, 60.0) == pytest.approx(9.20 / (8.80 + 2.667), rel=1e-3)
    ks, kz = arch.ovalization_factors(10.0, 0.25, 40.0)
    cr = 4.0 * 40.0 * 0.25 / 9.75**2
    assert (ks, kz) == pytest.approx((1.19 * cr ** (2 / 3), cr / math.sqrt(1 + cr**2)))


def test_the_equivalent_circle_of_a_segment_is_the_circle_itself() -> None:
    theta = 1.1
    rise, chord = R * (1 - math.cos(theta / 2)), 2 * R * math.sin(theta / 2)
    assert arch.equivalent_angle(rise, chord) == pytest.approx(theta)
    assert arch.equivalent_radius(rise, chord) == pytest.approx(R)


def _points(z: list[float], x: list[float]) -> np.ndarray:
    return np.array([[a, 0.0, b] for a, b in zip(x, z, strict=True)])


def test_the_form_of_an_arch_is_recognised() -> None:
    normal = np.array([0.0, 1.0, 0.0])
    x = [float(k) for k in range(0, 25, 2)]
    parabola = _points([4 * 6 * a * (24 - a) / 24**2 for a in x], x)
    form = arch_form(parabola, normal)
    assert form is not None and form[0] == "parabolic" and form[1] == pytest.approx(6.0)
    t = [math.radians(a) for a in range(-60, 61, 10)]
    circle = _points([10 * math.cos(a) - 5 for a in t], [10 * math.sin(a) for a in t])
    form = arch_form(circle, normal)
    assert form is not None and form[0] == "circular" and form[1] == pytest.approx(5.0)
    lopsided = _points([4 * 6 * a * (24 - a) / 24**2 * (1 + a / 48) for a in x], x)
    assert arch_form(lopsided, normal) is None


def test_every_note_of_an_arch_has_its_spanish() -> None:
    reasons = [
        arch_design.SUPPORTS,
        arch_design.INTERMEDIATE,
        arch_design.FORM,
        arch_design.RISE.format(ratio="0.05"),
        arch_design.SNAP.format(found="40", limit="59"),
    ]
    notes = [
        *(arch_design.NO_KI.format(reason=reason) for reason in reasons),
        *(
            arch_design.KI_NOTE.format(form=form, ends=ends, k=0.4, ratio="0.25")
            for form in ("circular", "parabolic")
            for ends in ("fixed", "pinned")
        ),
        arch_design.KO_NOTE.format(k="1.19", length="4.4", unit="m"),
        arch_design.CB_NOTE.format(closing="1.36", opening="0.72"),
        arch_design.LOCAL_NOTE.format(k="0.9"),
        arch_design.MOMENTS_NOTE,
        arch_design.WEB_NOTE,
        arch_design.WIDE_NOTE,
    ]
    for note in notes:
        assert translate_design(note, "es").startswith("Arco"), note
