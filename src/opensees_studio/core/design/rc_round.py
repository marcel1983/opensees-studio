"""ACI 318-19 reinforcement design of circular columns.

The layout is ``n`` equal bars evenly around the circle, at least six (10.7.3.1
asks for six inside a spiral, four inside ties), with the clear spacing of 25.2.3
(``max(40 mm, 1.5 db)``) and 1 % ≤ ρ ≤ ``rho_max``. The candidates go by steel
area, each bar weighing a little more, and the first that carries every axial
force with the resultant moment wins. Shear is the resultant's, with ``bw = D``
and ``d = 0.8 D`` (22.5.2.2) and the two legs a circular tie crosses it with.

* **Circular ties**: ``s ≤ 16 db``, ``48 dt`` and ``D`` (25.7.2.1).
* **Spiral**: ``ρs ≥ 0.45 (Ag/Ach - 1) f'c / fyt`` (25.7.3.3) and a clear pitch of
  25 to 75 mm (25.7.3.1), in steps of 5 mm.

In a special moment frame (``special``) the strong-column rule sets the least ``Mn``;
the ends get hoops for the confinement of 18.7.5 and the capacity shear of 18.7.6, with
``Vc = 0`` under ``Ag f'c / 20``. A spiral keeps the pitch of the ends all the way.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from opensees_studio.core.design.aci318 import RcSection, check_station, interaction_curve
from opensees_studio.core.design.aci318_ch18 import (
    RoundConfinement,
    column_capacity_shear,
    largest_moment_over,
    round_confinement,
    smallest_moment_over,
)
from opensees_studio.core.design.aci318_torsion import TorsionSteel
from opensees_studio.core.design.rc_design import (
    Bar,
    ColumnDesign,
    SpecialColumn,
    StirrupDesign,
    column_torsion,
    stirrup_spacing,
    with_bars,
    with_torsion_steel,
)
from opensees_studio.core.design.rc_shapes import CircGeometry

LEAST_BARS = 6


def round_bars(geometry: CircGeometry, bar: Bar, n: int) -> np.ndarray:
    """``(y, z, area)`` of ``n`` bars evenly around the circle, the first towards +y."""
    radius = geometry.diameter / 2.0 - geometry.cover - bar.diameter / 2.0
    angles = 2.0 * math.pi * np.arange(n) / n
    return np.column_stack(
        [
            geometry.yc + radius * np.cos(angles),
            geometry.zc + radius * np.sin(angles),
            np.full(n, bar.area),
        ]
    )


def round_candidates(
    geometry: CircGeometry, bars: Sequence[Bar], mm: float, rho_max: float
) -> list[tuple[float, Bar, int]]:
    """``(As, bar, n)`` of every layout that fits, the cheapest first."""
    out = []
    for bar in bars:
        across = geometry.diameter - 2.0 * geometry.cover - bar.diameter
        gap = max(40.0 * mm, 1.5 * bar.diameter)
        n = LEAST_BARS
        while across > 0.0 and across * math.sin(math.pi / n) - bar.diameter >= gap - 1e-9:
            steel = n * bar.area
            if 0.01 * geometry.gross_area <= steel <= rho_max * geometry.gross_area:
                out.append((steel, bar, n))
            n += 1
    return sorted(out, key=lambda c: c[0] * (1.0 + 0.04 * c[2]))


def round_ratio(
    section: RcSection, geometry: CircGeometry, demands: np.ndarray, stop_above: float = math.inf
) -> float:
    """Largest ratio over ``demands`` rows (pu, m3, m2, Al), as the frame check gets it."""
    curves = {"y": interaction_curve(section, "y"), "z": interaction_curve(section, "z")}
    worst = 0.0
    for pu, m3, m2, *al in demands:
        outcome = check_station(
            section,
            curves,
            pu=float(pu),
            m3=float(m3),
            m2=float(m2),
            v2=0.0,
            v3=0.0,
            t=0.0,
            shear=None,
            geometry=geometry,
        )
        share = float(al[0]) / section.steel_area if al else 0.0
        worst = max(worst, share + (outcome.governing.ratio if outcome.governing else 0.0))
        if worst > stop_above:
            break
    return worst


def spiral_pitch_limit(
    geometry: CircGeometry, tie: Bar, fc: float, fyt: float, mm: float
) -> float | None:
    """The largest pitch 25.7.3 allows, None when it would leave under 25 mm clear."""
    core = geometry.diameter - 2.0 * (geometry.cover - tie.diameter)
    ratio = 0.45 * (geometry.diameter**2 / core**2 - 1.0) * fc / fyt
    pitch = min(4.0 * tie.area / (core * ratio), 75.0 * mm + tie.diameter)
    pitch = math.floor(pitch / (5.0 * mm) + 1e-9) * 5.0 * mm
    return pitch if pitch - tie.diameter >= 25.0 * mm - 1e-9 else None


def round_bar_gap(geometry: CircGeometry, bar: float, n: int) -> float:
    """Distance between the centres of two adjacent bars of the ring (``bar``: diameter)."""
    return (geometry.diameter - 2.0 * geometry.cover - bar) * math.sin(math.pi / max(n, 2))


def _ties(
    section: RcSection,
    geometry: CircGeometry,
    v: float,
    nu: float,
    bar: Bar,
    ties: Sequence[Bar],
    fyt: float,
    mm: float,
    lam: float,
    torsion: TorsionSteel | None,
    s_max: float = math.inf,
) -> StirrupDesign | None:
    diameter = geometry.diameter
    for tie in ties:
        spiral = section.transverse == "spiral"
        cap = (
            spiral_pitch_limit(geometry, tie, section.fc, fyt, mm)
            if spiral
            else min(16.0 * bar.diameter, 48.0 * tie.diameter, diameter)
        )
        if cap is None:
            continue
        cap = min(cap, s_max)
        # The steps of stirrup_spacing are 25 mm: a spiral keeps its own pitch below.
        limit = None if spiral else cap
        spacing = _shear_spacing(section, geometry, v, nu, tie, fyt, mm, lam, torsion, cap=limit)
        if spacing is None:
            continue
        if spiral:
            spacing = min(spacing, cap)
        if spacing >= (25.0 * mm + tie.diameter if spiral else 75.0 * mm):
            return StirrupDesign(tie, 2, spacing)
    return None


def _special_ties(
    section: RcSection,
    geometry: CircGeometry,
    v: float,
    ve: float,
    nu: float,
    axial: tuple[float, float],
    bar: Bar,
    n: int,
    ties: Sequence[Bar],
    fyt: float,
    mm: float,
    lam: float,
    torsion: TorsionSteel | None,
    clear_height: float,
) -> tuple[StirrupDesign, float, float] | None:
    """``(ties of the middle, spacing at the ends, lo)`` of 18.7.5 and 18.7.6; None if none work.

    ``axial`` is the least and the largest axial force; ``ve`` the capacity shear.
    """
    diameter = geometry.diameter
    spiral = section.transverse == "spiral"
    no_vc = axial[0] < geometry.gross_area * section.fc / 20.0
    rest = min(6.0 * bar.diameter, 150.0 * mm)  # 18.7.5.5
    for least, tie in [(least, t) for least in (75.0, 50.0) for t in ties]:
        middle = _ties(
            section, geometry, max(v, ve), nu, bar, [tie], fyt, mm, lam, torsion, s_max=rest
        )
        if middle is None or middle.spacing is None:
            continue
        conf: RoundConfinement = round_confinement(
            diameter=diameter,
            cover=geometry.cover,
            tie=tie.diameter,
            bar=bar.diameter,
            bar_gap=round_bar_gap(geometry, bar.diameter, n),
            clear_height=clear_height,
            fc=section.fc,
            fyt=fyt,
            pu=axial[1],
            mpa=section.mpa,
            mm=mm,
        )
        by_shear = _shear_spacing(
            section, geometry, max(v, ve), nu, tie, fyt, mm, lam, torsion, no_vc=no_vc
        )
        if by_shear is None:
            continue
        step = (5.0 if spiral else 25.0) * mm
        end = min(by_shear, conf.spacing(tie.area, tie.diameter), middle.spacing)
        end = math.floor(end / step + 1e-9) * step
        if end >= (25.0 * mm + tie.diameter if spiral else least * mm) - 1e-9:
            return middle, end, conf.length
    return None


def _shear_spacing(
    section: RcSection,
    geometry: CircGeometry,
    v: float,
    nu: float,
    tie: Bar,
    fyt: float,
    mm: float,
    lam: float,
    torsion: TorsionSteel | None,
    *,
    cap: float | None = None,
    no_vc: bool = False,
) -> float | None:
    """:func:`~core.design.rc_design.stirrup_spacing` of a circle: bw = D, d = 0.8 D, two legs."""
    return stirrup_spacing(
        v,
        geometry.diameter,
        0.8 * geometry.diameter,
        section.fc,
        fyt,
        section.mpa,
        mm,
        tie,
        2,
        lam=lam,
        nu_over_ag=max(0.0, nu) / geometry.gross_area,
        s_cap=cap,
        no_vc=no_vc,
        torsion=torsion,
    )


def design_round_column(
    section: RcSection,
    geometry: CircGeometry,
    demands: np.ndarray,
    shear: tuple[float, float],
    *,
    fyt: float,
    mm: float,
    bars: Sequence[Bar],
    ties: Sequence[Bar],
    rho_max: float = 0.04,
    lam: float = 1.0,
    torsion: float = 0.0,
    compatibility: bool = False,
    special: SpecialColumn | None = None,
) -> ColumnDesign:
    """The lightest ring of bars carrying ``demands`` (rows pu, m3, m2 and torsion), and its ties.

    ``shear`` is ``(resultant shear, Nu)``. The count of bars is the result's
    ``n_top``, and ``n_side`` is 0. ``special`` adds the rules of Chapter 18.
    """
    v, nu = shear
    least = float(demands[:, 0].min()) if len(demands) else nu
    steel_t = column_torsion(section, geometry, torsion, least, fyt, mm, ties, lam, compatibility)
    demands = with_torsion_steel(section, geometry, demands, fyt, mm, ties, lam, compatibility)
    notes: list[str] = []
    chosen: tuple[float, Bar, int] | None = None
    ratio = math.inf
    axial = (float(demands[:, 0].min()), float(demands[:, 0].max())) if len(demands) else (nu, nu)
    candidates = round_candidates(geometry, bars, mm, rho_max)
    for candidate in candidates:
        steel, bar, n = candidate
        trial = with_bars(section, round_bars(geometry, bar, n))
        found = round_ratio(trial, geometry, demands, 1.0)
        if found > 1.0:
            continue
        if special is not None and any(
            smallest_moment_over(trial, axis, axial) < need
            for axis, need in special.min_moment.items()
        ):
            continue
        chosen, ratio = candidate, found
        break
    if chosen is None:
        rule = " and the strong-column rule" if special is not None else ""
        notes.append(
            f"no layout with ρ ≤ {rho_max:.0%} carries the demands{rule}: enlarge the section"
        )
        if candidates:
            chosen = max(candidates, key=lambda c: c[0])
            steel, bar, n = chosen
            ratio = round_ratio(with_bars(section, round_bars(geometry, bar, n)), geometry, demands)
    if chosen is None:
        return ColumnDesign(None, 0, 0, ratio, StirrupDesign(ties[-1], 2, None), 0.0, notes)
    steel, bar, n = chosen
    end: tuple[float, float] | None = None
    ve: float | None = None
    if special is None:
        tie = _ties(section, geometry, v, nu, bar, ties, fyt, mm, lam, steel_t)
    else:
        trial = with_bars(section, round_bars(geometry, bar, n))
        mpr = max(largest_moment_over(trial, axis, axial, probable=True) for axis in ("y", "z"))
        ve = column_capacity_shear(mpr, special.clear_height)
        found_ties = _special_ties(
            section, geometry, v, ve, nu, axial, bar, n, ties, fyt, mm, lam, steel_t,
            special.clear_height,
        )  # fmt: skip
        tie = None
        if found_ties is not None:
            tie, at_end, lo = found_ties
            if section.transverse == "spiral":
                tie = StirrupDesign(tie.bar, tie.legs, at_end)
            else:
                end = (at_end, lo)
    if tie is None:
        tie = StirrupDesign(ties[-1], 2, None)
        notes.append(
            "the ties cannot carry the shear or confine the core: enlarge the section or f'c"
        )
    return ColumnDesign(
        bar,
        n,
        0,
        ratio,
        tie,
        steel / geometry.gross_area,
        notes,
        end_spacing=end[0] if end else None,
        end_length=end[1] if end else None,
        capacity_shear=(ve, ve) if ve is not None else None,
    )


__all__ = [
    "design_round_column",
    "round_bar_gap",
    "round_bars",
    "round_candidates",
    "round_ratio",
    "spiral_pitch_limit",
]
