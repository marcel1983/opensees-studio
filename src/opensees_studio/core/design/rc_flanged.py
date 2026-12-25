"""Design of the bars and ties of T and L columns (ACI 318).

The column is two rectangles, the web (``b x h``) and the flange (``bf x hf``), each with its
closed hoop. There is a bar in every corner of both hoops, where they cross included, and
``n_side`` more on each side of the web and ``n_flange`` on each long face of every overhang.
The strength comes from the interaction surface of :mod:`core.design.rc_biaxial`, for the
neutral axis of these sections turns with the moment. The web resists the shear along y and
the flange the one along z.

In a special moment frame (``special``) each rectangle is confined as a column of its own,
with its share of the axial force, and every bar has the leg of a hoop or a crosstie.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from opensees_studio.core.design.aci318 import RcSection
from opensees_studio.core.design.aci318_ch18 import (
    Confinement,
    column_capacity_shear,
    confinement,
    hx_limit,
    largest_moment_over,
    smallest_moment_over,
)
from opensees_studio.core.design.aci318_torsion import TorsionSteel
from opensees_studio.core.design.rc_biaxial import BiaxialSurface
from opensees_studio.core.design.rc_design import (
    Bar,
    SpecialColumn,
    StirrupDesign,
    bars_fitting,
    column_torsion,
    stirrup_spacing,
    with_bars,
    with_torsion_steel,
)
from opensees_studio.core.design.rc_shapes import RectGeometry


@dataclass
class FlangedColumnDesign:
    """The bars and ties of a T or L column."""

    bar: Bar | None
    n_side: int
    n_flange: int
    ratio: float
    ties: StirrupDesign | None
    rho: float
    notes: list[str]
    end_spacing: float | None = None
    end_length: float | None = None
    capacity_shear: tuple[float, float] | None = None

    @property
    def ok(self) -> bool:
        return self.ratio <= 1.0 and self.ties is not None and self.ties.spacing is not None


def overhang_count(geometry: RectGeometry) -> int:
    """2 for a T, 1 for an L."""
    return sum(1 for o in geometry.overhangs if o > 0.0)


def _lines(geometry: RectGeometry, diameter: float) -> tuple[list[float], list[float]]:
    """``(ys, zs)`` of the bar lines: the web's far end, both faces of the flange; and the
    left end of the flange, both sides of the web, its right end (an L has one end less)."""
    c = geometry.cover + diameter / 2.0
    side = geometry.flange_side
    outer = geometry.yc + side * geometry.h / 2.0
    ys = [outer - side * (geometry.h - c), outer - side * (geometry.hf - c), outer - side * c]
    web = [geometry.zc - geometry.b / 2.0, geometry.zc + geometry.b / 2.0]
    zs = [web[0] + c, web[1] - c]
    left, right = geometry.overhangs
    if left > 0.0:
        zs.insert(0, web[0] - left + c)
    if right > 0.0:
        zs.append(web[1] + right - c)
    return ys, zs


def flanged_faces(geometry: RectGeometry, diameter: float) -> tuple[float, float]:
    """Between the bars at the ends of a side of the web, and of the longest overhang."""
    (far, inner, _outer), zs = _lines(geometry, diameter)
    first = 1 if geometry.overhangs[0] > 0.0 else 0
    ends = [b - a for k, (a, b) in enumerate(itertools.pairwise(zs)) if k != first]
    return abs(inner - far), max(ends)


def flanged_bars(geometry: RectGeometry, bar: Bar, n_side: int, n_flange: int) -> np.ndarray:
    """``(y, z, area)`` of the bars of a T or an L."""
    (far, inner, outer), zs = _lines(geometry, bar.diameter)
    first = 1 if geometry.overhangs[0] > 0.0 else 0
    web = zs[first : first + 2]
    across = list(zs)
    for k, (a, b) in enumerate(itertools.pairwise(zs)):
        if k != first:  # between the sides of the web there are none
            across += [float(z) for z in np.linspace(a, b, n_flange + 2)[1:-1]]
    rows = [(y, z, bar.area) for y in (inner, outer) for z in across]
    along = [float(y) for y in np.linspace(far, inner, n_side + 2)[:-1]]
    rows += [(y, z, bar.area) for y in along for z in web]
    return np.asarray(rows, dtype=float)


def flanged_count(overhangs: int, n_side: int, n_flange: int) -> int:
    """How many bars :func:`flanged_bars` gives."""
    return 6 + 2 * n_side + overhangs * (2 + 2 * n_flange)


def flanged_gaps(
    geometry: RectGeometry, diameter: float, n_side: int, n_flange: int
) -> tuple[float, float]:
    """Largest distance between the centres of adjacent bars along the web and the flange."""
    (far, inner, outer), zs = _lines(geometry, diameter)
    first = 1 if geometry.overhangs[0] > 0.0 else 0
    across = [
        (b - a) / (1 if k == first else n_flange + 1)
        for k, (a, b) in enumerate(itertools.pairwise(zs))
    ]
    web = max(abs(inner - far) / (n_side + 1), zs[first + 1] - zs[first])
    return web, max(*across, abs(outer - inner))


def flanged_candidates(
    geometry: RectGeometry, bars: Sequence[Bar], mm: float, rho_max: float
) -> list[tuple[float, Bar, int, int]]:
    """``(As, bar, n_side, n_flange)`` of every layout that fits, 1 % ≤ ρ ≤ ``rho_max``, by As."""
    area, ends = geometry.gross_area, overhang_count(geometry)
    out = []
    for bar in bars:
        (far, inner, outer), zs = _lines(geometry, bar.diameter)
        gap = bar.diameter + max(40.0 * mm, 1.5 * bar.diameter)
        first = 1 if geometry.overhangs[0] > 0.0 else 0
        overhangs = [b - a for k, (a, b) in enumerate(itertools.pairwise(zs)) if k != first]
        fixed = [abs(outer - inner), abs(inner - far), zs[first + 1] - zs[first], *overhangs]
        if min(fixed) < gap - 1e-9 or (outer - inner) * geometry.flange_side <= 0.0:
            continue
        most_side = bars_fitting(abs(inner - far) + bar.diameter, bar, mm, column=True) - 2
        most_flange = bars_fitting(min(overhangs) + bar.diameter, bar, mm, column=True) - 2
        for n_side in range(max(most_side, 0) + 1):
            for n_flange in range(max(most_flange, 0) + 1):
                count = flanged_count(ends, n_side, n_flange)
                steel = count * bar.area
                if 0.01 * area <= steel <= rho_max * area:
                    out.append((steel, bar, n_side, n_flange, count))

    def cost(c: tuple[float, Bar, int, int, int]) -> tuple[float, float]:
        web, flange = flanged_gaps(geometry, c[1].diameter, c[2], c[3])
        return c[0] * (1.0 + 0.02 * c[4]), max(web, flange)

    return [(s, b, n, m) for s, b, n, m, _count in sorted(out, key=cost)]


def flanged_ratio(section: RcSection, demands: np.ndarray, stop_above: float = math.inf) -> float:
    """Largest use of the section over ``demands`` rows (pu, m3, m2 and torsion steel)."""
    surface = BiaxialSurface(section)
    worst = 0.0
    for pu, m3, m2, *al in demands:
        share = float(al[0]) / section.steel_area if al else 0.0
        axial = pu / section.pn_max if pu > 0.0 else -pu / (0.9 * section.fy * section.steel_area)
        ratio = float(axial)
        if ratio <= 1.0 and (m3 != 0.0 or m2 != 0.0):
            ratio = max(ratio, surface.worst(float(pu), float(m3), float(m2)))
        worst = max(worst, share + ratio)
        if worst > stop_above:
            break
    return worst


@dataclass(frozen=True)
class FlangedConfinement:
    """What the ends of a T or L column of a special moment frame need (18.7.5)."""

    length: float
    spacing_limit: float
    parts: tuple[tuple[Confinement, tuple[int, int]], ...]
    """Of the web and of the flange: its confinement and the tie legs along y and along z."""

    def spacing(self, tie_area: float) -> float:
        """The largest spacing that gives the Ash of both rectangles."""
        return min(
            n * tie_area / need
            for conf, legs in self.parts
            for n, need in zip(legs, conf.ash_per_s, strict=True)
        )


def flanged_confinement(
    geometry: RectGeometry,
    *,
    bar: float,
    tie: float,
    n_side: int,
    n_flange: int,
    clear_height: float,
    fc: float,
    fyt: float,
    pu: float,
    mpa: float,
    mm: float,
) -> FlangedConfinement:
    """The web and the flange, each a rectangle with its hoop, its crossties and its share of
    ``pu``."""
    ends = overhang_count(geometry)
    gaps = flanged_gaps(geometry, bar, n_side, n_flange)
    parts = []
    for (b, h), gap, legs, supported in (
        # The hoop of the web crosses it once more at the flange.
        ((geometry.b, geometry.h), gaps[0], (2, 3 + n_side), 6 + 2 * n_side),
        (
            (geometry.bf, geometry.hf),
            gaps[1],
            (2 + ends + ends * n_flange, 2),
            4 + 2 * ends * (1 + n_flange),
        ),
    ):
        conf = confinement(
            b=b,
            h=h,
            cover=geometry.cover,
            tie=tie,
            bar=bar,
            hx=gap,
            clear_height=clear_height,
            fc=fc,
            fyt=fyt,
            pu=pu * b * h / geometry.gross_area,
            supported=supported,
            mpa=mpa,
            mm=mm,
        )
        parts.append((conf, legs))
    return FlangedConfinement(
        max(geometry.h, geometry.bf, clear_height / 6.0, 450.0 * mm),
        min(conf.spacing_limit for conf, _legs in parts),
        tuple(parts),
    )


def shear_webs(geometry: RectGeometry, bar: float) -> tuple[tuple[float, float], ...]:
    """``(bw, d)`` of the shear along y (the web) and along z (the flange)."""
    less = geometry.cover + bar / 2.0
    return (geometry.b, geometry.h - less), (geometry.hf, geometry.bf - less)


def design_flanged_column(
    section: RcSection,
    geometry: RectGeometry,
    demands: np.ndarray,
    shear: tuple[float, float, float],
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
) -> FlangedColumnDesign:
    """The lightest layout carrying ``demands`` (rows pu, m3, m2 and torsion), and its ties.

    ``shear`` is ``(V2, V3, Nu)`` at the worst station.
    """
    least = float(demands[:, 0].min()) if len(demands) else shear[2]
    steel_t = column_torsion(section, geometry, torsion, least, fyt, mm, ties, lam, compatibility)
    demands = with_torsion_steel(section, geometry, demands, fyt, mm, ties, lam, compatibility)
    axial = [float(p) for p in demands[:, 0]] if len(demands) else [0.0]
    candidates = flanged_candidates(geometry, bars, mm, rho_max)
    if special is not None:
        most = hx_limit(max(axial), geometry.gross_area, section.fc, mpa=section.mpa, mm=mm)
        candidates = [
            c
            for c in candidates
            if max(flanged_gaps(geometry, c[1].diameter, c[2], c[3])) <= most + 1e-9
        ]
    notes: list[str] = []
    if not candidates:
        notes.append(
            "no layout of bars fits in two hoops with 1 % ≤ ρ ≤ 4 %: enlarge the web or the flange"
        )
        return FlangedColumnDesign(None, 0, 0, math.inf, None, 0.0, notes)
    chosen, ratio, closest = None, math.inf, math.inf
    tied: FlangedColumnDesign | None = None
    for candidate in candidates:
        steel, bar, n_side, n_flange = candidate
        trial = with_bars(section, flanged_bars(geometry, bar, n_side, n_flange))
        found = flanged_ratio(trial, demands, 1.0)
        if found > 1.0:
            closest = min(closest, found)
            continue
        if special is not None and any(
            smallest_moment_over(trial, axis, axial) < need
            for axis, need in special.min_moment.items()
        ):
            continue
        chosen, ratio = candidate, found
        tied = _tied(
            trial, geometry, candidate, axial, shear, steel_t, ties, fyt, mm, lam, special, ratio
        )
        if tied.ok or special is None:
            break  # a special column gets more tie legs with more bars: try the next ones
    if chosen is None:
        rule = " and the strong-column rule" if special is not None else ""
        notes.append(
            f"no layout with ρ ≤ {rho_max:.0%} carries the demands{rule}: enlarge the section"
        )
        steel, bar, n_side, n_flange = candidates[-1]
        rho = steel / geometry.gross_area
        worst = closest if math.isfinite(closest) else math.inf
        return FlangedColumnDesign(bar, n_side, n_flange, worst, None, rho, notes)
    assert tied is not None
    return tied


def _tied(
    section: RcSection,
    geometry: RectGeometry,
    layout: tuple[float, Bar, int, int],
    axial: list[float],
    shear: tuple[float, float, float],
    steel_t: TorsionSteel | None,
    ties: Sequence[Bar],
    fyt: float,
    mm: float,
    lam: float,
    special: SpecialColumn | None,
    ratio: float,
) -> FlangedColumnDesign:
    """``layout`` with the ties for its shear and, in a special frame, its confinement."""
    steel, bar, n_side, n_flange = layout
    v2, v3, nu = shear
    out = FlangedColumnDesign(
        bar, n_side, n_flange, ratio, None, steel / geometry.gross_area, []
    )  # fmt: skip
    ve: tuple[float, float] | None = None
    if special is not None:
        ve = (
            column_capacity_shear(
                largest_moment_over(section, "y", axial, probable=True), special.clear_height
            ),
            column_capacity_shear(
                largest_moment_over(section, "z", axial, probable=True), special.clear_height
            ),
        )
        out.capacity_shear = ve
    webs = shear_webs(geometry, bar.diameter)

    def spacing(
        tie: Bar, forces: tuple[float, float], cap: float, no_vc: bool, axial_vc: bool = True
    ) -> float | None:
        found = [
            stirrup_spacing(
                v,
                bw,
                d,
                section.fc,
                fyt,
                section.mpa,
                mm,
                tie,
                2,
                lam=lam,
                nu_over_ag=max(0.0, nu) / geometry.gross_area if axial_vc else 0.0,
                s_cap=cap,
                no_vc=no_vc,
                torsion=steel_t,
            )
            for v, (bw, d) in zip(forces, webs, strict=True)
        ]
        some = [f for f in found if f is not None]
        return min(some) if len(some) == len(found) else None

    for s_least, tie in [(s, t) for s in (75.0, 50.0) for t in ties]:
        cap = min(16.0 * bar.diameter, 48.0 * tie.diameter, geometry.b, geometry.hf)
        if special is not None:
            cap = min(cap, 6.0 * bar.diameter, 150.0 * mm)
        forces = (max(v2, ve[0]), max(v3, ve[1])) if ve is not None else (v2, v3)
        middle = spacing(tie, forces, cap, False)
        if middle is None or middle < 75.0 * mm - 1e-9:
            continue
        if special is not None and ve is not None:
            conf = flanged_confinement(
                geometry,
                bar=bar.diameter,
                tie=tie.diameter,
                n_side=n_side,
                n_flange=n_flange,
                clear_height=special.clear_height,
                fc=section.fc,
                fyt=fyt,
                pu=max(axial),
                mpa=section.mpa,
                mm=mm,
            )
            no_vc = min(axial) < geometry.gross_area * section.fc / 20.0
            by_shear = spacing(tie, ve, conf.spacing_limit, no_vc, axial_vc=False)
            if by_shear is None:
                continue
            step = 25.0 * mm
            end = math.floor(min(by_shear, conf.spacing(tie.area), middle) / step + 1e-9) * step
            if end < s_least * mm - 1e-9:
                continue
            out.end_spacing, out.end_length = end, conf.length
        out.ties = StirrupDesign(tie, 2, middle)
        return out
    out.ties = StirrupDesign(ties[-1], 2, None)
    out.notes.append(
        "the ties cannot carry the shear or confine the core: enlarge the section or f'c"
    )
    return out


__all__ = [
    "FlangedColumnDesign",
    "design_flanged_column",
    "flanged_bars",
    "flanged_confinement",
    "flanged_count",
    "flanged_faces",
    "flanged_gaps",
    "flanged_ratio",
    "overhang_count",
    "shear_webs",
]
