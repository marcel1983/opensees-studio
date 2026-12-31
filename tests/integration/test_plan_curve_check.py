"""A steel beam curved in plan: torsion with warping (AISC Design Guide 33, Chapter 7)."""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np
import pytest

from opensees_studio.core.design.curved_torsion import (
    WarpingResponse,
    critical_moment,
    lateral_buckling_factor,
    torsion_amplifier,
    warping_section,
)
from opensees_studio.core.design.settings import DesignSettings, SteelMemberDesign
from opensees_studio.core.units import UnitSystem
from opensees_studio.services import steel_design
from opensees_studio.services.design_i18n import translate_design
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.plan_curves import BENDING, SHEAR
from opensees_studio.services.steel_design import MemberResult, ishape_in_units, steel_frame_check
from opensees_studio.services.verification.design_curved import (
    curved_beam_closed_form,
    plan_beam_model,
)

W21X83 = ishape_in_units("W21X83", UnitSystem.US_IN_KIP)
GJ, ECW = 11200.0 * W21X83.J, 29000.0 * W21X83.Cw


def _check(project, settings=None) -> dict[int, MemberResult]:  # type: ignore[no-untyped-def]
    results = OpenSeesRunner(project).run(project.analyses[0])
    report = steel_frame_check(project, {1: results}, settings or DesignSettings())
    return {m.element_id: m for m in report.members}


def _stations(length: float, elements: int) -> list[np.ndarray]:
    edges = np.linspace(0.0, length, elements + 1)
    return [np.linspace(a, b, 25) for a, b in pairwise(edges)]


def test_warping_against_closed_forms() -> None:
    length = 188.0
    stations = _stations(length, 8)
    s = np.concatenate(stations)
    free = WarpingResponse(stations, gj=GJ, ecw=ECW)
    k = math.pi / length
    first, second, third = free.solve(np.cos(k * s))
    size = 1.0 / (GJ + ECW * k**2)
    assert first == pytest.approx(size * np.cos(k * s), abs=1e-4 * size)
    assert second == pytest.approx(-size * k * np.sin(k * s), abs=1e-4 * size * k)
    assert third == pytest.approx(-size * k**2 * np.cos(k * s), abs=1e-4 * size * k**2)
    # A constant torque with one end held: θ'' = T tanh(L/a) / (GJ a) there.
    held = WarpingResponse(stations, gj=GJ, ecw=ECW, held=(True, False))
    first, second, _third = held.solve(np.ones_like(s))
    a = math.sqrt(ECW / GJ)
    assert first[0] == pytest.approx(0.0, abs=1e-12)
    assert first[-1] * GJ == pytest.approx(1.0 - 1.0 / math.cosh(length / a), rel=1e-4)
    assert second[0] * GJ * a == pytest.approx(math.tanh(length / a), rel=1e-4)


def test_the_stresses_of_example_8_3() -> None:
    """A uniform torque of 1.15 kip-in/in, as the example takes it."""
    length = 188.0
    stations = _stations(length, 8)
    torque = 1.15 * (length / 2.0 - np.concatenate(stations))
    first, second, third = WarpingResponse(stations, gj=GJ, ecw=ECW).solve(torque)
    section = warping_section(W21X83)
    assert (section.wno, section.sw1, section.qw) == pytest.approx((43.0, 75.0, 98.0), rel=1e-3)
    assert 29000.0 * section.wno * np.max(np.abs(second)) == pytest.approx(14.7, abs=0.06)
    ends = 29000.0 * section.sw1 / W21X83.tf * np.max(np.abs(third))
    assert ends == pytest.approx(0.742, abs=0.002)
    # The example reads 0.117 for the function of θ' and goes on with 0.177: 6.63 ksi in the
    # web, which with the 0.117 it read is 4.38.
    assert 11200.0 * W21X83.tw * np.max(np.abs(first)) == pytest.approx(4.38, abs=0.02)
    critical = critical_moment(length, ei=29000.0 * W21X83.Iy, gj=GJ, ecw=ECW)
    assert critical * lateral_buckling_factor(math.pi / 6) == pytest.approx(8330.0, rel=5e-3)
    assert lateral_buckling_factor(math.pi / 4) == pytest.approx(0.879, abs=5e-4)
    assert lateral_buckling_factor(math.pi / 8) == 1.0
    assert torsion_amplifier(552.0, 8330.0, alpha=1.0) == 1.0
    assert torsion_amplifier(5000.0, 10000.0, alpha=1.0) == pytest.approx(1.70)
    assert torsion_amplifier(10000.0, 10000.0, alpha=1.0) == 1e6


def test_the_curved_beam_of_example_8_3() -> None:
    project = plan_beam_model()
    # The example takes Cb = 1.0 for the straight beam, before Eq. 7-24.
    overrides = [SteelMemberDesign(element_id=e.id, cb=1.0) for e in project.elements]
    found = _check(project, DesignSettings(members=overrides))
    moment, torque, second = curved_beam_closed_form(GJ, ECW)
    middle, end = found[8], found[1]
    stress = 29000.0 * warping_section(W21X83).wno * abs(second)
    assert middle.check == BENDING
    assert middle.ratio == pytest.approx(moment / 6160 + 16 / 27 * stress / 45, rel=6e-3)
    # The torque that the analysis gives at the support is that of statics.
    assert torque == pytest.approx(0.125 * 188.5**3 / (24 * 360), rel=0.04)
    assert end.check == SHEAR
    assert end.ratio > end.ratios["Major shear"]
    assert not any("Torsion (H3) is not checked" in note for note in middle.notes)
    for note in middle.notes[:4]:
        assert translate_design(note, "es").startswith("Barra curva")


def test_the_screen_and_the_station_loop_agree(monkeypatch: pytest.MonkeyPatch) -> None:
    fast = _check(plan_beam_model())
    monkeypatch.setattr(steel_design, "screen", lambda *_: None)
    slow = _check(plan_beam_model())
    for k, member in fast.items():
        assert member.ratios == slow[k].ratios


def test_reversed_elements_and_symmetry() -> None:
    reference = _check(plan_beam_model())
    project = plan_beam_model()
    for k, element in enumerate(project.elements):
        if 0 < k < 15 and k % 2:
            element.nodes = element.nodes[::-1]
    for k, member in _check(project).items():
        assert member.ratio == pytest.approx(reference[k].ratio, rel=1e-6)
        assert reference[17 - k].ratio == pytest.approx(reference[k].ratio, rel=1e-6)


def test_a_fixed_end_is_also_checked_against_warping() -> None:
    project = plan_beam_model()
    for element in project.elements:
        element.releases = type(element.releases)()
    # A balcony: held at one end alone.
    project.nodes[-1].restraint = (False,) * 6
    found = _check(project)
    root = found[1]
    assert any("held against warping" in note for note in root.notes)
    assert root.ratios[BENDING] > 2.0 * root.ratios["P-M interaction"]
    assert root.ratios[SHEAR] > root.ratios["Major shear"]
