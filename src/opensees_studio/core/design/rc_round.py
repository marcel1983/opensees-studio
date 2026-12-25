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

A circular beam (:func:`design_round_beam`) has an even ring of equal bars all along it, with
the clear spacing of 25.2.1, the least steel of 9.6.1 and ``εt ≥ 0.004`` (9.3.3.1), and
circular hoops, closer at its ends when the shear asks for it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np

from opensees_studio.core.design.aci318 import (
    RcSection,
    beam_checks,
    check_station,
    interaction_curve,
)
from opensees_studio.core.design.aci318_ch18 import (
    RoundConfinement,
    column_capacity_shear,
    largest_moment_over,
    round_confinement,
    smallest_moment_over,
)
from opensees_studio.core.design.aci318_perimeter import end_spacing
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
    geometry: CircGeometry, bars: Sequence[Bar], mm: float, rho_max: float, beam: bool = False
) -> list[tuple[float, Bar, int]]:
    """``(As, bar, n)`` of every layout that fits, the cheapest first.

    A ``beam`` has the clear spacing of 25.2.1, an even count and no least ratio of its own.
    """
    out = []
    least = 0.0 if beam else 0.01
    for bar in bars:
        across = geometry.diameter - 2.0 * geometry.cover - bar.diameter
        gap = max(25.0 * mm, bar.diameter) if beam else max(40.0 * mm, 1.5 * bar.diameter)
        n = LEAST_BARS
        while across > 0.0 and across * math.sin(math.pi / n) - bar.diameter >= gap - 1e-9:
            steel = n * bar.area
            if least * geometry.gross_area <= steel <= rho_max * geometry.gross_area:
                out.append((steel, bar, n))
            n += 2 if beam else 1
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


@dataclass
class RoundBeamDesign:
    """The ring of bars and the hoops of a circular beam."""

    bar: Bar | None
    n: int
    ratio: float
    hoop: Bar | None
    spacing_end: float | None
    spacing_middle: float | None
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.ratio <= 1.0 and self.hoop is not None


def round_beam_ratio(
    section: RcSection, geometry: CircGeometry, demands: np.ndarray, stop_above: float = math.inf
) -> float:
    """:func:`round_ratio` with the least steel and ``εt`` of a beam, as the frame check does."""
    senses = {sign: float(np.max(sign * demands[:, 1], initial=0.0)) for sign in (1.0, -1.0)}
    curve = interaction_curve(section, "y")
    found = [c.ratio for c in beam_checks(section, "y", curve, senses, geometry)]
    worst = max(found, default=0.0)
    if worst > stop_above:
        return worst
    return max(worst, round_ratio(section, geometry, demands, stop_above))


def design_round_beam(
    section: RcSection,
    geometry: CircGeometry,
    demands: np.ndarray,
    shear: tuple[float, float],
    *,
    fyt: float,
    mm: float,
    bars: Sequence[Bar],
    hoops: Sequence[Bar],
    rho_max: float = 0.04,
    lam: float = 1.0,
    torsion: tuple[float, float] = (0.0, 0.0),
    compatibility: bool = False,
    perimeter: bool = False,
) -> RoundBeamDesign:
    """The lightest even ring carrying ``demands`` (rows pu, m3, m2 and torsion), and its hoops.

    ``shear`` and ``torsion`` are the largest at the ends and in the middle. ``perimeter``: the
    ends are at the supports of a perimeter beam of 318-25 (9.7.7.1(c)).
    """
    demands = with_torsion_steel(section, geometry, demands, fyt, mm, hoops, lam, compatibility)
    candidates = round_candidates(geometry, bars, mm, rho_max, beam=True)
    out = RoundBeamDesign(None, 0, math.inf, None, None, None)
    for _steel, bar, n in candidates:
        trial = with_bars(section, round_bars(geometry, bar, n))
        found = round_beam_ratio(trial, geometry, demands, 1.0)
        if found <= 1.0:
            out.bar, out.n, out.ratio = bar, n, found
            break
    if out.bar is None:
        out.notes.append(
            f"no ring of bars with ρ ≤ {rho_max:.0%} carries the demands: enlarge the section"
        )
        if candidates:
            _steel, out.bar, out.n = max(candidates, key=lambda c: c[0])
            trial = with_bars(section, round_bars(geometry, out.bar, out.n))
            out.ratio = round_beam_ratio(trial, geometry, demands)
        return out
    twist = [
        column_torsion(section, geometry, t, 0.0, fyt, mm, hoops, lam, compatibility)
        for t in torsion
    ]
    for hoop in hoops:
        # 9.7.6.4: half of the ring is in compression.
        cap = min(16.0 * out.bar.diameter, 48.0 * hoop.diameter, geometry.diameter)
        at_end, least = cap, 75.0 * mm
        if perimeter:
            d = geometry.diameter - geometry.cover - out.bar.diameter / 2.0
            at_end = min(cap, end_spacing(d, out.bar.diameter, hoop.diameter, mm))
            least = 50.0 * mm
        end, middle = (
            _shear_spacing(section, geometry, v, 0.0, hoop, fyt, mm, lam, t, cap=limit)
            for v, t, limit in zip(shear, twist, (at_end, cap), strict=True)
        )
        if end is None or middle is None or end < least - 1e-9 or middle < 75.0 * mm - 1e-9:
            continue
        out.hoop, out.spacing_end, out.spacing_middle = hoop, min(end, middle), middle
        return out
    out.notes.append("the hoops cannot carry the shear or the torsion: enlarge the section or f'c")
    return out


__all__ = [
    "RoundBeamDesign",
    "design_round_beam",
    "design_round_column",
    "round_bar_gap",
    "round_bars",
    "round_candidates",
    "round_ratio",
    "spiral_pitch_limit",
]
