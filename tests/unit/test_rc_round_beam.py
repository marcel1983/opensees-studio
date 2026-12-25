"""Circular beams: the ring of bars, its hoops and the cracked section."""

from __future__ import annotations

import math

import numpy as np
import pytest

from opensees_studio.core.design.aci318 import RcSection, beam_checks, interaction_curve
from opensees_studio.core.design.aci318_serviceability import RoundServiceSection, ServiceSection
from opensees_studio.core.design.rc_design import Bar, with_bars
from opensees_studio.core.design.rc_round import design_round_beam, round_bars, round_beam_ratio
from opensees_studio.core.design.rc_shapes import CircGeometry

BARS = [Bar(f"φ{d}", float(d), math.pi * d * d / 4.0) for d in (16, 20, 25, 32)]
HOOPS = BARS[:1] + BARS[1:2]
CIRCLE = CircGeometry(500.0, 0.0, 0.0, 50.0)


def _section() -> RcSection:
    axis = np.arange(-245.0, 250.0, 10.0)
    grid = [(y, z, 100.0) for y in axis for z in axis if math.hypot(y, z) < 250.0]
    bars = round_bars(CIRCLE, BARS[0], 6)
    return RcSection(np.array(grid), bars, fc=28.0, fy=420.0, es=200_000.0, mpa=1.0)


def _design(moment: float, v: tuple[float, float] = (1e5, 2e4), **options):  # type: ignore[no-untyped-def]
    twist = max(options.get("torsion", (0.0, 0.0)))
    demands = np.array([(0.0, moment, 0.0, twist), (0.0, -moment / 2.0, 0.0, twist)])
    return design_round_beam(
        _section(), CIRCLE, demands, v, fyt=420.0, mm=1.0, bars=BARS, hoops=HOOPS, **options
    )


def test_the_ring_is_even_and_carries_the_moment() -> None:
    found = _design(2.0e8)
    assert found.ok and found.bar is not None
    assert found.n >= 6 and found.n % 2 == 0
    trial = with_bars(_section(), round_bars(CIRCLE, found.bar, found.n))
    demands = np.array([(0.0, 2.0e8, 0.0, 0.0)])
    assert round_beam_ratio(trial, CIRCLE, demands) == pytest.approx(found.ratio, rel=1e-6)
    checks = beam_checks(trial, "y", interaction_curve(trial, "y"), {1.0: 2.0e8}, CIRCLE)
    assert all(c.ratio <= 1.0 for c in checks)


def test_torsion_adds_bars_and_brings_the_hoops_closer() -> None:
    plain, twisted = _design(1.5e8), _design(1.5e8, torsion=(3.0e7, 1.0e7))
    assert plain.ok and twisted.ok
    assert twisted.n * twisted.bar.area > plain.n * plain.bar.area
    assert twisted.spacing_end / twisted.hoop.area < plain.spacing_end / plain.hoop.area


def test_a_perimeter_beam_has_closer_hoops_at_its_ends() -> None:
    plain, edge = _design(1.5e8), _design(1.5e8, perimeter=True)
    assert edge.spacing_end <= 430.0 / 4.0 < plain.spacing_end
    assert edge.spacing_middle == plain.spacing_middle


def test_too_much_moment_or_shear_asks_for_a_larger_section() -> None:
    assert not _design(2.0e9).ok and "no ring of bars" in _design(2.0e9).notes[0]
    assert not _design(1.0e8, (2.0e6, 0.0)).ok and "hoops" in _design(1.0e8, (2.0e6, 0.0)).notes[0]


def test_a_circle_is_the_sum_of_its_strips() -> None:
    circle = RoundServiceSection(h=500.0, b=500.0, bars=((440.0, 900.0),), ec=25e3, es=2e5, fr=3.3)
    assert circle.gross == (pytest.approx(math.pi * 500.0**4 / 64.0), 250.0)
    for c in (60.0, 250.0, 430.0):
        at = (np.arange(20_000) + 0.5) * c / 20_000
        wide = 2.0 * np.sqrt(at * (500.0 - at)) * c / 20_000
        first, second = circle._compressed(c)
        assert first == pytest.approx(float((wide * (c - at)).sum()), rel=1e-4)
        assert second == pytest.approx(float((wide * (c - at) ** 2).sum()), rel=1e-4)
    square = ServiceSection(h=500.0, b=500.0, bars=((440.0, 900.0),), ec=25e3, es=2e5, fr=3.3)
    assert circle.cracked()[0] > square.cracked()[0]  # a narrower top: the axis goes down
