"""ACI 369.1-22 tables of joints, walls, coupling beams and slab-column connections.

The companion of :mod:`core.design.aci369` (beams and columns) for the rest of a
concrete building that ASCE 41-23 Chapter 10 sends to ACI CODE-369.1-22, read from the
page images of the code:

- **Table 4.2.2.2.2d**, beam-column joints, with the shear strength of Eq.
  (4.2.3.2.2a) and the factors γ of Table 4.2.3.2.2;
- **Tables 7.4.1.1.1a and 7.4.1.1.1b**, walls controlled by flexure, conforming to 7.3.2 or
  not: *total* rotations over the hinge length, IO = ``θyE + 0.1 (d - θyE)``,
  LS = ``0.75e`` and CP = ``0.85e``;
- **Table 7.4.1.1.2**, walls controlled by shear or shear-friction: total drift ratios;
- **Tables 7.6.2a and 7.6.2b**, coupling beams controlled by flexure (plastic rotations)
  and by shear (total chord rotations);
- **Table 4.4.2.2**, condition i, slab-column connections without post-tensioning.

Between two lines every table is interpolated linearly, except the axial load of Table
7.4.1.1.2, which has two classes. The interior joint with low axial load, hoops and high
shear, prints ``b = 0.2``, above every other value and ten times its CP of 0.02: it is
taken as 0.02.

A :class:`~core.design.aisc342.HingeLimits` carries the answer. Its ``a`` and ``b`` are
``d`` and ``e`` where the table gives total deformations. Pure: any consistent units,
with ``mpa`` (one MPa) in them; ratios to √f'c are in psi, as the tables have them.
"""

from __future__ import annotations

import math
from typing import Literal

import numpy as np

from opensees_studio.core.design.aci369 import PSI_PER_MPA
from opensees_studio.core.design.aisc342 import HingeLimits

JointKind = Literal["interior", "exterior", "knee"]
CouplingDetail = Literal["conforming", "nonconforming", "diagonal"]

#: 7.2.1: the bars of a wall from nominal to expected (1.25 for its horizontal bars).
EXPECTED_WALL_STEEL = 1.10
#: 7.2.1: ``MCultE / MCyE``.
ULTIMATE_OVER_YIELD = 1.15
#: Table 3.1.2.2.4: ``EI / (EcE Ig)`` of a cracked wall.
WALL_STIFFNESS = 0.25
#: Vertical and horizontal web steel under which a wall is force-controlled (7.3.2).
MIN_WALL_RHO = 0.001
#: Table 7.4.1.1.2: above this ``N / (Ag f'c)`` a wall controlled by shear is force-controlled.
MAX_SHEAR_WALL_AXIAL = 0.15
#: R4.4.2.2: the yield rotation of a reinforced concrete slab-column connection.
SLAB_YIELD_ROTATION = 0.01


def _place(value: float, low: float, high: float) -> float:
    """0 at (or under) ``low``, 1 at (or over) ``high``, linear between."""
    return min(1.0, max(0.0, (value - low) / (high - low)))


def _blend(table: object, *places: float) -> list[float]:
    """The line of ``table`` at ``places``, one per axis of two lines each."""
    values = np.asarray(table, dtype=float)
    for t in places:
        values = values[0] + (values[1] - values[0]) * t
    return [float(v) for v in np.atleast_1d(values)]


def _plastic(theta_y: float, line: list[float], table: str, elastic: bool = False) -> HingeLimits:
    """The limits of a ``line`` of a, b, c, IO, LS and CP."""
    a, b, c, io, ls, cp = line
    return HingeLimits(theta_y, a, b, c, io, ls, cp, table, elastic)


def root_psi_ratio(v: float, area: float, fc: float, mpa: float) -> float:
    """``V / (A √f'c)`` with the stress and √f'c in psi."""
    return abs(v) / area / mpa / math.sqrt(fc / mpa) * math.sqrt(PSI_PER_MPA)


# ───────────────────────────── joints ─────────────────────────────
# [axial load][hoops: yes, no][shear] → a, b, c, IO, LS, CP
_INTERIOR = [
    [
        [[0.015, 0.03, 0.2, 0.0, 0.02, 0.03], [0.015, 0.02, 0.2, 0.0, 0.015, 0.02]],
        [[0.005, 0.02, 0.2, 0.0, 0.015, 0.02], [0.005, 0.015, 0.2, 0.0, 0.01, 0.015]],
    ],
    [
        [[0.015, 0.025, 0.2, 0.0, 0.015, 0.025], [0.015, 0.02, 0.2, 0.0, 0.015, 0.02]],
        [[0.005, 0.015, 0.2, 0.0, 0.01, 0.015], [0.005, 0.015, 0.2, 0.0, 0.01, 0.015]],
    ],
]
_OTHER = [
    [
        [[0.01, 0.02, 0.2, 0.0, 0.015, 0.02], [0.01, 0.015, 0.2, 0.0, 0.01, 0.015]],
        [[0.005, 0.01, 0.2, 0.0, 0.0075, 0.01], [0.005, 0.01, 0.2, 0.0, 0.0075, 0.01]],
    ],
    [
        [[0.01, 0.02, 0.2, 0.0, 0.015, 0.02], [0.01, 0.015, 0.2, 0.0, 0.01, 0.015]],
        [[0.0, 0.0075, 0.0, 0.0, 0.005, 0.0075], [0.0, 0.0075, 0.0, 0.0, 0.005, 0.0075]],
    ],
]


def joint_limits(
    *, interior: bool, axial_ratio: float, hooped: bool, shear_ratio: float
) -> HingeLimits:
    """Table 4.2.2.2.2d: ``axial_ratio`` is ``P / (Ag f'cE)`` of the column above, compression
    positive, ``hooped`` hoops in the joint at ``hc / 2`` or less, ``shear_ratio`` ``V / VJ``."""
    table = [half[0 if hooped else 1] for half in (_INTERIOR if interior else _OTHER)]
    line = _blend(table, _place(axial_ratio, 0.1, 0.4), _place(shear_ratio, 1.2, 1.5))
    return _plastic(0.0, line, "4.2.2.2.2d")


def joint_gamma(
    kind: JointKind,
    *,
    transverse_beams: bool,
    hooped: bool,
    hc_hb: float,
    axial_ratio: float,
) -> float:
    """γ of Table 4.2.3.2.2, for √f'c in psi.

    ``transverse_beams``: beams on both faces across the direction checked; ``axial_ratio``
    is ``PUF / (Ag f'cE)``. Without hoops at ``hc / 2``, ``γ √(hc/hb) κjs`` and never above
    the joint with them.
    """
    if kind == "knee":
        return 8.0 if hooped else 4.0
    table = {
        ("interior", True): (20.0, 15.0),
        ("interior", False): (15.0, 13.0),
        ("exterior", True): (15.0, 10.0),
        ("exterior", False): (12.0, 10.0),
    }
    with_hoops, without = table[kind, transverse_beams]
    if hooped:
        return with_hoops
    kjs = min(1.2, max(1.0, 1.0 + 4.0 / 9.0 * (axial_ratio - 0.15)))
    return min(without * math.sqrt(min(hc_hb, 1.0)) * kjs, with_hoops)


def joint_width(bb: float, bc: float, hc: float) -> float:
    """``bj`` of 4.2.3.2.2 for a beam centred on the column (``mje = 0.5`` on each side)."""
    side = min(0.5 * hc / 2.0, max((bc - bb) / 2.0, 0.0))
    return min((bb + bc) / 2.0, bb + 2.0 * side, bc)


def joint_strength(gamma: float, area: float, fc: float, lam: float, mpa: float) -> float:
    """``VJ = λ γ √f'c Aj`` (Eq. 4.2.3.2.2a); λ is 0.75 in lightweight concrete."""
    used = 1.0 if lam >= 1.0 else 0.75
    return used * gamma * math.sqrt(fc / mpa) / math.sqrt(PSI_PER_MPA) * mpa * area


# ───────────────────────────── walls ─────────────────────────────
def wall_conforming_steel(fc: float, fy: float, mpa: float) -> float:
    """7.3.2(b): the least ratio of the end bars, ``6 √f'cE / fyE`` in psi."""
    return 6.0 * math.sqrt(fc / mpa * PSI_PER_MPA) / (fy / mpa * PSI_PER_MPA)


def _wall_flexure(theta_y: float, d: float, e: float, c: float, table: str) -> HingeLimits:
    e = max(e, d)
    ls = 0.75 * e
    io = min(theta_y + 0.1 * max(d - theta_y, 0.0), ls)
    return HingeLimits(theta_y, d, e, c, io, ls, 0.85 * e, table)


def conforming_wall_limits(
    *,
    theta_y: float,
    slenderness: float,
    shear_ratio: float,
    axial_ratio: float,
    overlapping_hoops: bool = False,
) -> HingeLimits:
    """Table 7.4.1.1.1a: total hinge rotations.

    ``slenderness`` is ``lw cDE / bs²``, ``shear_ratio`` ``VMCultDE / (Acv √f'cE)`` in psi and
    ``axial_ratio`` ``NUD / (Ag f'cE)``.
    """
    t = _place(slenderness, 10.0, 70.0)
    slender = [0.018, 0.014] if overlapping_hoops else [0.012, 0.011]
    d = _blend([[0.032, 0.026], slender], t, _place(shear_ratio, 4.0, 6.0))[0]
    c, e = _blend(
        [[[0.5, 0.040], [0.1, 0.032]], [[0.0, 0.020], [0.0, 0.014]]],
        t,
        _place(axial_ratio, 0.10, 0.20),
    )
    return _wall_flexure(theta_y, d, e, c, "7.4.1.1.1a")


def nonconforming_wall_limits(
    *,
    theta_y: float,
    slenderness: float,
    axial_ratio: float,
    ash_ratio: float,
    spacing_ratio: float,
    rho_lw: float,
    boundary_ties: bool,
) -> HingeLimits:
    """Table 7.4.1.1.1b: ``ash_ratio`` is Ash provided over required, ``spacing_ratio`` s/db,
    ``rho_lw`` the vertical steel ratio of the web."""
    t = _place(slenderness, 10.0, 60.0)
    poor = max(1.0 - _place(ash_ratio, 0.2, 0.5), _place(spacing_ratio, 9.0, 15.0))
    d = _blend([[0.024, 0.019], [0.010, 0.008]], t, poor)[0]
    c, e = _blend(
        [[[0.4, 0.035], [0.1, 0.021]], [[0.0, 0.015], [0.0, 0.010]]],
        t,
        _place(axial_ratio, 0.10, 0.20),
    )
    if not boundary_ties and axial_ratio > 0.08:
        e *= 0.8
    # 0.4 for ρ = 0.001 and lw c / b² of 10 or less, 1.0 once either reaches its other end.
    light = (1.0 - _place(rho_lw, 0.001, 0.0025)) * (1.0 - _place(slenderness, 10.0, 20.0))
    factor = 1.0 - 0.6 * light
    return _wall_flexure(theta_y, factor * d, factor * e, c, "7.4.1.1.1b")


def shear_wall_limits(steel_and_axial_ratio: float) -> HingeLimits:
    """Table 7.4.1.1.2: total drift ratios of a wall controlled by shear or shear-friction.

    The argument is ``((As - A's) fyE + NUD) / (Ag f'cE)``."""
    if steel_and_axial_ratio <= 0.05:
        return HingeLimits(0.0, 0.010, 0.020, 0.2, 0.004, 0.015, 0.020, "7.4.1.1.2")
    return HingeLimits(0.0, 0.0075, 0.010, 0.0, 0.004, 0.0075, 0.010, "7.4.1.1.2")


# ───────────────────────────── coupling beams ─────────────────────────────
# [shear: ≤ 3, ≥ 6] → a (or d), b (or e), c, IO, LS, CP
_COUPLING_FLEXURE = {
    "conforming": [
        [0.025, 0.050, 0.75, 0.010, 0.025, 0.050],
        [0.020, 0.040, 0.50, 0.005, 0.020, 0.040],
    ],
    "nonconforming": [
        [0.020, 0.035, 0.50, 0.006, 0.020, 0.035],
        [0.010, 0.025, 0.25, 0.005, 0.010, 0.025],
    ],
    "diagonal": [[0.030, 0.050, 0.80, 0.006, 0.030, 0.050]] * 2,
}
_COUPLING_SHEAR = {
    "conforming": [
        [0.020, 0.030, 0.60, 0.006, 0.020, 0.030],
        [0.016, 0.024, 0.30, 0.005, 0.016, 0.024],
    ],
    "nonconforming": [
        [0.012, 0.025, 0.40, 0.006, 0.010, 0.020],
        [0.008, 0.014, 0.20, 0.004, 0.007, 0.012],
    ],
}


def coupling_stiffness(ln_h: float) -> float:
    """``EI / (EcE Ig)`` of a coupling beam, Table 3.1.2.2.4: ``0.05 ln / h`` up to 0.20."""
    return min(0.05 * ln_h, 0.20)


def coupling_flexure_limits(
    theta_y: float, detail: CouplingDetail, shear_ratio: float
) -> HingeLimits:
    """Table 7.6.2a: plastic hinge rotations; ``shear_ratio`` is ``V / (h bw √f'cE)`` in psi."""
    line = _blend(_COUPLING_FLEXURE[detail], _place(shear_ratio, 3.0, 6.0))
    return _plastic(theta_y, line, "7.6.2a")


def coupling_shear_limits(detail: CouplingDetail, shear_ratio: float) -> HingeLimits:
    """Table 7.6.2b: total chord rotations."""
    line = _blend(_COUPLING_SHEAR[detail], _place(shear_ratio, 3.0, 6.0))
    return _plastic(0.0, line, "7.6.2b")


# ───────────────────────────── slab-column connections ─────────────────────────────
_GRAVITY_SHEAR = [0.0, 0.2, 0.4, 0.6]
_CONTINUOUS = [
    [0.035, 0.05, 0.2, 0.01, 0.035, 0.05],
    [0.03, 0.04, 0.2, 0.01, 0.03, 0.04],
    [0.02, 0.03, 0.2, 0.0, 0.02, 0.03],
    [0.0, 0.02, 0.0, 0.0, 0.0, 0.02],
]
_NOT_CONTINUOUS = [
    [0.025, 0.025, 0.0, 0.01, 0.02, 0.025],
    [0.02, 0.02, 0.0, 0.01, 0.015, 0.02],
    [0.01, 0.01, 0.0, 0.0, 0.008, 0.01],
    [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
]


def slab_column_limits(gravity_ratio: float, continuity_bars: bool) -> HingeLimits:
    """Table 4.4.2.2, condition i: plastic rotations.

    ``gravity_ratio`` is ``Vg / Vo``. Above 0.6 without continuity bars the connection is
    force-controlled (``elastic``).
    """
    table = np.array(_CONTINUOUS if continuity_bars else _NOT_CONTINUOUS)
    line = [float(np.interp(gravity_ratio, _GRAVITY_SHEAR, column)) for column in table.T]
    elastic = gravity_ratio > 0.6 and not continuity_bars
    return _plastic(SLAB_YIELD_ROTATION, line, "4.4.2.2", elastic)


__all__ = [
    "EXPECTED_WALL_STEEL",
    "MAX_SHEAR_WALL_AXIAL",
    "MIN_WALL_RHO",
    "SLAB_YIELD_ROTATION",
    "ULTIMATE_OVER_YIELD",
    "WALL_STIFFNESS",
    "CouplingDetail",
    "JointKind",
    "conforming_wall_limits",
    "coupling_flexure_limits",
    "coupling_shear_limits",
    "coupling_stiffness",
    "joint_gamma",
    "joint_limits",
    "joint_strength",
    "joint_width",
    "nonconforming_wall_limits",
    "root_psi_ratio",
    "shear_wall_limits",
    "slab_column_limits",
    "wall_conforming_steel",
]
