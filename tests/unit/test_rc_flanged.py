"""T and L columns: the biaxial surface, the layout of the bars and their design."""

from __future__ import annotations

import math

import numpy as np
import pytest

from opensees_studio.core.design.aci318 import (
    RcSection,
    ShearReinforcement,
    check_station,
    design_moment_capacity,
    interaction_curve,
)
from opensees_studio.core.design.rc_biaxial import BiaxialSurface
from opensees_studio.core.design.rc_design import Bar, with_bars
from opensees_studio.core.design.rc_flanged import (
    design_flanged_column,
    flanged_bars,
    flanged_count,
    flanged_gaps,
    flanged_ratio,
    shear_webs,
)
from opensees_studio.core.design.rc_shapes import RectGeometry

PHI20 = Bar("φ20", 20.0, 314.16)
BARS = [Bar(f"φ{d}", float(d), math.pi * d * d / 4.0) for d in (16, 20, 25, 32)]
TIES = [Bar(f"φ{d}", float(d), math.pi * d * d / 4.0) for d in (10, 12)]
TEE = RectGeometry(h=700, b=300, yc=0, zc=0, cover=50, hf=300, overhangs=(250.0, 250.0))
ELL = RectGeometry(h=700, b=300, yc=0, zc=0, cover=50, hf=300, overhangs=(0.0, 500.0))
MIRRORED = RectGeometry(
    h=700, b=300, yc=0, zc=0, cover=50, hf=300, overhangs=(500.0, 0.0), flange_side=-1.0
)


def _concrete(shape: RectGeometry, side: float = 25.0) -> np.ndarray:
    left, right = shape.overhangs
    ys = np.arange(-shape.h / 2 + side / 2, shape.h / 2, side)
    zs = np.arange(-shape.b / 2 - left + side / 2, shape.b / 2 + right, side)
    return np.array(
        [
            (y, z, side * side)
            for y in ys
            for z in zs
            if abs(z) < shape.b / 2 or shape.flange_side * y > shape.h / 2 - shape.hf
        ]
    )


def _section(shape: RectGeometry, bars: np.ndarray) -> RcSection:
    return RcSection(_concrete(shape), bars, fc=28.0, fy=420.0, es=200_000.0, mpa=1.0)


@pytest.mark.parametrize("axial", [-300e3, 0.0, 1.0e6, 2.5e6])
def test_a_square_bent_about_its_axes_is_the_uniaxial_curve(axial: float) -> None:
    square = RectGeometry(h=500, b=500, yc=0, zc=0, cover=50)
    places = (-190.0, 0.0, 190.0)
    bars = np.array([(y, z, 400.0) for y in places for z in places if y or z])
    section = _section(square, bars)
    surface = BiaxialSurface(section)
    moment, _phi = design_moment_capacity(interaction_curve(section, "y"), axial, section, 1.0)
    assert surface.ratio(axial, moment, 0.0) == pytest.approx(1.0, abs=0.015)
    assert surface.ratio(axial, 0.0, -moment) == pytest.approx(1.0, abs=0.015)
    # The surface is convex: a diagonal moment is never past the straight line between both.
    diagonal = surface.ratio(axial, moment / 2.0, moment / 2.0)
    assert 0.5 < diagonal < 1.0


def test_an_ell_is_weaker_than_its_curve_with_the_neutral_axis_held_level() -> None:
    """Its neutral axis turns: the curve of bending about one side leaves out the moment
    about the other that it needs."""
    section = _section(ELL, flanged_bars(ELL, PHI20, 1, 1))
    moment, _phi = design_moment_capacity(interaction_curve(section, "y"), 1.0e6, section, 1.0)
    # Over 1.05 on the fork; 1.0497 with the capacities of intake/fork.
    assert BiaxialSurface(section).ratio(1.0e6, moment, 0.0) > 1.04


def test_the_check_of_a_station_takes_the_surface() -> None:
    section = _section(ELL, flanged_bars(ELL, PHI20, 1, 1))
    surface = BiaxialSurface(section)
    curves = {axis: interaction_curve(section, axis) for axis in ("y", "z")}  # type: ignore[arg-type]
    check = check_station(
        section,
        curves,
        pu=1.0e6,
        m3=2e8,
        m2=1e8,
        v2=0.0,
        v3=0.0,
        t=0.0,
        shear=ShearReinforcement(av=157.0, spacing=150.0, fyt=420.0),
        geometry=ELL,
        mm=1.0,
        surface=surface,
    )
    by_name = {c.name: c.ratio for c in check.checks}
    assert by_name["Flexure (biaxial) with axial force"] == surface.ratio(1.0e6, 2e8, 1e8)
    assert not any(name.startswith(("Flexure M", "Biaxial")) for name in by_name)


@pytest.mark.parametrize("shape", [TEE, ELL, MIRRORED])
def test_the_bars_stand_inside_both_hoops(shape: RectGeometry) -> None:
    bars = flanged_bars(shape, PHI20, 2, 1)
    ends = sum(o > 0.0 for o in shape.overhangs)
    assert len(bars) == len(np.unique(bars[:, :2], axis=0)) == flanged_count(ends, 2, 1)
    reach = shape.cover + 10.0
    left, right = shape.overhangs
    for y, z, _area in bars:
        in_web = abs(z) <= shape.b / 2 - reach + 1e-9 and abs(y) <= shape.h / 2 - reach + 1e-9
        from_face = shape.h / 2 - shape.flange_side * y
        in_flange = (
            reach - 1e-9 <= from_face <= shape.hf - reach + 1e-9
            and -shape.b / 2 - left + reach - 1e-9 <= z <= shape.b / 2 + right - reach + 1e-9
        )
        assert in_web or in_flange
    web, flange = flanged_gaps(shape, 20.0, 2, 1)
    # 700 - 300 mm between the corner of the web and the flange, in three parts; 180 mm across.
    assert web == pytest.approx(180.0)
    assert flange == pytest.approx(max(180.0, max(shape.overhangs) / 2.0))


def test_shear_is_carried_by_the_web_and_by_the_flange() -> None:
    assert shear_webs(TEE, 20.0) == ((300, 640.0), (300, 740.0))


@pytest.mark.parametrize("shape", [TEE, ELL, MIRRORED])
def test_the_design_is_the_lightest_that_carries_the_demands(shape: RectGeometry) -> None:
    section = _section(shape, flanged_bars(shape, PHI20, 0, 0))
    demands = np.array([(1.0e6, 6.0e8, 2.0e8, 0.0), (1.0e6, -4.0e8, 2.0e8, 0.0)])
    found = design_flanged_column(
        section, shape, demands, (2e5, 1e5, 1e6), fyt=420.0, mm=1.0, bars=BARS, ties=TIES
    )
    assert found.ok and found.bar is not None and found.ties is not None
    assert 0.01 < found.rho <= 0.04
    chosen = with_bars(section, flanged_bars(shape, found.bar, found.n_side, found.n_flange))
    assert flanged_ratio(chosen, demands[:, :3]) == pytest.approx(found.ratio)
    least = with_bars(section, flanged_bars(shape, PHI20, 0, 0))
    assert flanged_ratio(least, demands[:, :3]) > 1.0


def test_a_web_too_thin_for_two_bars_is_not_designed() -> None:
    thin = RectGeometry(h=700, b=120, yc=0, zc=0, cover=50, hf=300, overhangs=(200.0, 200.0))
    section = _section(thin, np.array([(0.0, 0.0, 1000.0)]))
    found = design_flanged_column(
        section, thin, np.array([(1e5, 1e6, 0.0, 0.0)]), (0.0, 0.0, 0.0),
        fyt=420.0, mm=1.0, bars=BARS, ties=TIES,
    )  # fmt: skip
    assert not found.ok and "two hoops" in found.notes[0]
