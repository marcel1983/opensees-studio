"""Vertically curved steel members: AISC Design Guide 33 (2018), Chapter 6.

The guide designs an arch with the equations of AISC 360 for straight members and
changes what the curvature changes: the effective length factors in and out of the
plane of the arch, the lateral-torsional buckling factor, the amplifier of the moments
and, for tight bends, the section moduli. Lengths are developed lengths, along the
arc. Consistent units throughout. No Qt, no OpenSees.
"""

from __future__ import annotations

import itertools
import math
from typing import Literal

Form = Literal["circular", "parabolic"]

#: Table 6-1: minimum Ls/ri against snap-through, by H/Ls, for pinned and for fixed ends.
SNAP_THROUGH = {
    False: ((0.10, 59.0), (0.15, 36.0), (0.20, 35.0)),
    True: ((0.10, 150.0), (0.15, 71.0), (0.20, 68.0)),
}
MAX_K = 1.0e3
"""What Eq. 6-6 is capped at: braces 180 degrees apart leave it without a limit."""


def minimum_span_slenderness(rise_ratio: float, *, fixed: bool) -> float:
    """Table 6-1 at ``H/Ls`` (0.10 to 0.20, interpolated); 0 above, where it is not critical."""
    if rise_ratio > 0.20:
        return 0.0
    points = SNAP_THROUGH[fixed]
    for (x0, y0), (x1, y1) in itertools.pairwise(points):
        if rise_ratio <= x1:
            return y0 + (y1 - y0) * (rise_ratio - x0) / (x1 - x0)
    return points[-1][1]


def in_plane_k(form: Form, rise_ratio: float, *, fixed: bool) -> float | None:
    """``Ki`` of Table 6-2; None outside the table."""
    if rise_ratio < 0.10 - 1e-9 or rise_ratio > (0.5 if form == "circular" else 1.0) + 1e-6:
        return None
    steep = rise_ratio >= 0.30
    if form == "circular":
        return 0.40 if fixed else (0.60 if steep else 0.55)
    if fixed:
        return 0.35 if steep else 0.40
    return 0.50


def equivalent_angle(rise: float, chord: float) -> float:
    """``θb`` of Eq. 6-8: the angle of the circle through a segment's ends and apex."""
    if rise <= 0.0:
        return 0.0
    return 2.0 * math.acos(max(-1.0, 1.0 - 8.0 / (4.0 + (chord / rise) ** 2)))


def equivalent_radius(rise: float, chord: float) -> float:
    """``Re`` of Eq. 6-14."""
    return (4.0 * rise**2 + chord**2) / (8.0 * rise) if rise > 0.0 else math.inf


def out_of_plane_k(
    angle: float, *, length: float, inertia: float, gj_over_e: float, warping: float
) -> float:
    """``Ko`` of Eq. 6-6 with ``Co`` of Eq. 6-7, for braces ``angle`` radians apart.

    ``inertia`` is ``Io``, perpendicular to the axis of curvature.
    """
    share = (angle / math.pi) ** 2
    if share >= 1.0:
        return MAX_K
    co = (gj_over_e + warping * (math.pi / length) ** 2) / inertia
    return min(MAX_K, math.sqrt(1.0 + share / co) / (1.0 - share))


def ltb_factors(
    angle: float, radius: float, *, length: float, ei: float, gj: float, ecw: float
) -> tuple[float, float]:
    """``Cbi / Cbs`` of Eq. 6-12 for closing and for opening moments.

    ``ei`` is ``E Io``. With ``Mes`` of Eq. 6-13, ``Cy Cz / (R Mes)²`` is ``(Ldb / πR)²``.
    A closing moment compresses the inner flange.
    """
    if not math.isfinite(radius) or angle <= 0.0:
        return 1.0, 1.0
    cz = gj + (math.pi / length) ** 2 * ecw
    mes = math.pi / length * math.sqrt(ei * cz)
    ca = (ei + cz) / (2.0 * radius * mes)
    root = math.sqrt(max(0.0, 1.0 + ca**2 - (length / (math.pi * radius)) ** 2))
    return root + ca, max(1e-3, root - ca)


def amplifier(axial: float, critical: float, *, alpha: float) -> float:
    """``Bi`` of Eq. 6-10 for a compression ``axial`` (positive), at least 1, at most 1e6."""
    if axial <= 0.0:
        return 1.0
    left = 1.0 - alpha * axial / critical if critical > 0.0 else 0.0
    return max(1.0, 1.0 / left) if left > 1e-6 else 1e6


def flange_factor_i(bf: float, tf: float, radius: float) -> float:
    """``kf`` of Eq. 6-28, an I-shape bent the hard way."""
    return min(1.0, 9.20 / (8.80 + bf**2 / (radius * tf)))


def flange_factor_box(width: float, t: float, radius: float) -> float:
    """``kf`` of Eq. 6-29, a rectangular HSS ``width`` wide across the plane of the arch."""
    return min(1.0, 8.24 / (7.44 + (width - t) ** 2 / (radius * t)))


def ovalization_factors(diameter: float, t: float, radius: float) -> tuple[float, float]:
    """``(ksi, kzi)`` of Eqs. 6-34 and 6-36: what is left of S and Z of a round HSS."""
    cr = 4.0 * radius * t / (diameter - t) ** 2
    return min(1.0, 1.19 * cr ** (2.0 / 3.0)), cr / math.sqrt(1.0 + cr**2)


def web_bend_buckling(e: float, radius: float, tw: float, h: float) -> float:
    """``Mni`` of Eq. 6-31, the web of an I-shape pressed by its curved flanges."""
    return 2.0 * e * radius * tw**3 / (3.0 * h)


__all__ = [
    "MAX_K",
    "Form",
    "amplifier",
    "equivalent_angle",
    "equivalent_radius",
    "flange_factor_box",
    "flange_factor_i",
    "in_plane_k",
    "ltb_factors",
    "minimum_span_slenderness",
    "out_of_plane_k",
    "ovalization_factors",
    "web_bend_buckling",
]
