"""Development lengths and lap splices of the bars of concrete frame members (ACI 318), mm and MPa.

* Straight bars in tension: the simplified expressions of Table 25.4.2.3 (clear spacing at
  least ``db``, stirrups at least the minimum) or, with the confinement term known, Eq.
  (25.4.2.4a), with ``ψe = 1``.
* Standard 90° hooks: 25.4.3.1 of 318-19 and of 318-25, with ``ψe = 1``, or 18.8.5.1 in a
  special moment frame.
* Class B laps: ``1.3 ld`` (Table 25.5.2.1).
* The bond of column bars over their clear height in a special moment frame (18.7.4.3).

:func:`~core.design.footing.development_length` keeps ``ψt = 1``: footings have no top bars
over 300 mm of concrete that count here.
"""

from __future__ import annotations

import math

SIDE_COVER = 65.0
"""Side cover of a hook, mm, that lowers its length (Table 25.4.3.2 of both editions)."""
TAIL_COVER = 50.0
"""Cover over the tail of a 90° hook, mm, that 318-25 asks for with it."""


def _root(fc: float) -> float:
    return min(math.sqrt(fc), 8.3)  # 25.4.1.4


def grade_factor(fy: float) -> float:
    """``ψg`` of Table 25.4.2.5."""
    return 1.0 if fy <= 421.0 else 1.15 if fy <= 552.0 else 1.3


def straight_length(
    db: float,
    fc: float,
    fy: float,
    *,
    top: bool = False,
    confinement: float | None = None,
    lam: float = 1.0,
) -> float:
    """``ld`` of a deformed bar in tension.

    ``top``: more than 300 mm of fresh concrete below it. ``confinement``: ``(cb + Ktr)/db``.
    """
    psi = grade_factor(fy) * (1.3 if top else 1.0)
    if confinement is None:
        length = fy * psi / ((2.1 if db <= 20.0 else 1.7) * lam * _root(fc)) * db
    else:
        psi *= 0.8 if db <= 20.0 else 1.0
        length = fy * psi / (1.1 * lam * _root(fc) * min(confinement, 2.5)) * db
    return max(length, 300.0)


def transverse_index(area: float, spacing: float, bars: int) -> float:
    """``Ktr = 40 Atr / (s n)`` (25.4.2.4b), with ``area`` crossing the plane of ``bars`` bars."""
    return 40.0 * area / (spacing * max(bars, 1))


def lap_length(ld: float) -> float:
    """A class B tension lap (Table 25.5.2.1)."""
    return max(1.3 * ld, 300.0)


def hook_length(
    db: float,
    fc: float,
    fy: float,
    *,
    code: str = "ACI 318-19",
    special: bool = False,
    side_cover: float = 0.0,
    tail_cover: float = 0.0,
    spacing: float = 0.0,
    lam: float = 1.0,
) -> float:
    """``ldh`` of a standard 90° hook inside a column or a joint.

    ``side_cover`` is normal to the plane of the hook, ``tail_cover`` over its tail, and
    ``spacing`` between the centres of the hooked bars. ``ψr`` of ties along the hook is not
    counted.
    """
    if special:
        length = fy * db / (5.4 * lam * _root(fc))  # 18.8.5.1
    elif code == "ACI 318-25":
        size = 1.0 if db <= 29.0 else 1.15 if db <= 36.0 else 1.3 if db <= 43.5 else 1.5
        covered = db <= 36.0 and side_cover >= SIDE_COVER and tail_cover >= TAIL_COVER
        # 4.15 in MPa is the 50 of the inch-pound edition; the SI one prints 21.
        length = fy * size * (0.7 if covered else 1.0) / (4.15 * lam * _root(fc)) * db
    else:
        small = db <= 36.0
        psi_r = 1.0 if small and spacing >= 6.0 * db else 1.6
        psi_o = 1.0 if small and side_cover >= min(SIDE_COVER, 6.0 * db) else 1.25
        psi_c = min(1.0, fc / 105.0 + 0.6)
        length = fy * psi_r * psi_o * psi_c / (23.0 * lam * _root(fc)) * db**1.5
    return max(length, 8.0 * db, 150.0)


def inflection_room(mn: float, vu: float, d: float, db: float) -> float:
    """``Mn / Vu + la`` at a point of inflection (9.7.3.8.3 b), ``la = max(d, 12 db)``."""
    return (mn / vu if vu > 0.0 else math.inf) + max(d, 12.0 * db)


def bond_splitting_ratio(ld: float, clear_height: float, db: float, ktr: float) -> float:
    """18.7.4.3: the better of ``1.25 ld ≤ lu / 2`` and ``Ktr ≥ 1.2 db``."""
    by_ties = 1.2 * db / ktr if ktr > 0.0 else math.inf
    return min(2.5 * ld / clear_height, by_ties)


__all__ = [
    "bond_splitting_ratio",
    "grade_factor",
    "hook_length",
    "inflection_room",
    "lap_length",
    "straight_length",
    "transverse_index",
]
