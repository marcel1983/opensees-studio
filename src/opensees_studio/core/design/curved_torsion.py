"""Torsion with warping of an I-shape curved in plan: AISC Design Guide 33, Chapter 7.

A frame analysis carries torsion by St. Venant alone. The torque ``T`` it finds is right
where the supports and the braces fix it; how an open shape carries it is the
differential equation of AISC Design Guide 9,

    G J θ' - E Cw θ''' = T,

which :class:`WarpingResponse` solves along the arc for ``θ'``, whatever the diagram of
``T``. From it come the warping normal stress of the flange tips, the St. Venant shear
and the warping shear of the flanges. Consistent units. No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

SHAPE_CONSTANT = 16.0 / 27.0
"""Eq. 7-39: 8/9 of H1-1a over 3/2, the shape factor of a flange."""


@dataclass(frozen=True)
class WarpingSection:
    """What the torsion of a doubly symmetric I-shape takes from its plates (Design Guide 9)."""

    wno: float
    """Normalized warping function at the flange tips."""
    sw1: float
    """Warping statical moment at the middle of a flange."""
    qw: float
    """Statical moment for the shear at mid-depth."""
    qf: float
    """The same in a flange, at the face of the web."""


def warping_section(shape: object) -> WarpingSection:
    """The properties of an I-shape (``ho``, ``bf``, ``tf``, ``tw``, ``Zx``)."""
    ho, bf, tf, tw = (float(getattr(shape, name)) for name in ("ho", "bf", "tf", "tw"))
    return WarpingSection(
        wno=ho * bf / 4.0,
        sw1=tf * bf**2 * ho / 16.0,
        qw=float(getattr(shape, "Zx")) / 2.0,  # noqa: B009
        qf=ho / 2.0 * tf * (bf - tw) / 2.0,
    )


class WarpingResponse:
    """``θ'`` and its derivatives along a member, linear in the torque diagram.

    ``stations`` holds, per element in order along the member, the positions where the
    torque is read, both ends included; two elements share the position of their joint
    but not its torque, which jumps at a support. ``held`` says whether each end of the
    member is kept from warping (``θ' = 0``) or free to warp (``θ'' = 0``).
    """

    def __init__(
        self,
        stations: Sequence[np.ndarray],
        *,
        gj: float,
        ecw: float,
        held: tuple[bool, bool] = (False, False),
    ) -> None:
        self._gj, self._ecw = gj, ecw
        count = sum(len(s) - 1 for s in stations) + 1
        read = sum(len(s) for s in stations)
        stiffness = np.zeros((count, count))
        load = np.zeros((count, read))
        # Row of each reading: the unknown at its position and the interval inside its element.
        at = np.zeros(read, dtype=int)
        self._intervals: list[tuple[int, int, float]] = []
        node = reading = 0
        for one in stations:
            for k, h in enumerate(np.diff(one).tolist()):
                i, j, a, b = node + k, node + k + 1, reading + k, reading + k + 1
                stiffness[i, i] += ecw / h + gj * h / 3.0
                stiffness[j, j] += ecw / h + gj * h / 3.0
                stiffness[i, j] += -ecw / h + gj * h / 6.0
                stiffness[j, i] += -ecw / h + gj * h / 6.0
                load[i, a] += h / 3.0
                load[i, b] += h / 6.0
                load[j, a] += h / 6.0
                load[j, b] += h / 3.0
                self._intervals.append((a, b, h))
            at[reading : reading + len(one)] = np.arange(node, node + len(one))
            node += len(one) - 1
            reading += len(one)
        for end, index in zip(held, (0, count - 1), strict=True):
            if end:
                stiffness[index, :] = 0.0
                stiffness[index, index] = 1.0
                load[index, :] = 0.0
        self._first = np.linalg.solve(stiffness, load)[at]

    def solve(self, torque: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``(θ', θ'', θ''')`` at every station for the torques read there, end to end."""
        first = self._first @ torque
        third = (self._gj * first - torque) / self._ecw
        second = np.zeros_like(first)
        for a, b, h in self._intervals:
            slope = (first[b] - first[a]) / h
            # The slope of the interval, taken to its ends with the third derivative.
            second[a] = slope - h * (2.0 * third[a] + third[b]) / 6.0
            second[b] = slope + h * (third[a] + 2.0 * third[b]) / 6.0
        return first, second, third


def lateral_buckling_factor(angle: float) -> float:
    """``Cbo / Cbs`` of Eq. 7-24, for ``angle`` radians between torsional restraints."""
    if angle <= math.pi / 8.0:
        return 1.0
    return max(1e-3, (1.0 - min(1.0, angle / math.pi) ** 2) ** 2)


def torsion_amplifier(moment: float, critical: float, *, alpha: float) -> float:
    """``Bo`` of Eq. 7-37, at least 1 and at most 1e6."""
    left = 1.0 - alpha * abs(moment) / critical
    return max(1.0, 0.85 / left) if left > 1e-6 else 1e6


def critical_moment(length: float, *, ei: float, gj: float, ecw: float) -> float:
    """Elastic lateral-torsional buckling moment of a doubly symmetric shape (F2-4)."""
    return math.pi / length * math.sqrt(ei * (gj + (math.pi / length) ** 2 * ecw))


__all__ = [
    "SHAPE_CONSTANT",
    "WarpingResponse",
    "WarpingSection",
    "critical_moment",
    "lateral_buckling_factor",
    "torsion_amplifier",
    "warping_section",
]
