"""Deflection and crack control of one-way members, ACI 318-19 24.2 and 24.3 (same in 318-25).

* **Effective inertia** (Table 24.2.3.5): ``Ig`` while ``Ma ≤ (2/3) Mcr``, else
  ``Icr / (1 - ((2/3) Mcr / Ma)² (1 - Icr / Ig))``, with ``Mcr = fr Ig / yt`` and
  ``fr = 0.62 λ √f'c`` (MPa, 19.2.3.1).
* **Long-term deflection** (24.2.4.1.1): the immediate deflection of the sustained load
  times ``λΔ = ξ / (1 + 50 ρ')``.
* **Crack control** (Table 24.3.2): the spacing of the bars closest to the tension face is
  at most ``380 (280 / fs) - 2.5 cc`` and ``300 (280 / fs)`` (mm, MPa).

Consistent units; the functions with an empirical constant take the project's ``mm`` or
``mpa``. No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

#: 24.2.4.1.3: ``ξ`` of sustained loads by their duration in months.
TIME_FACTORS = {3: 1.0, 6: 1.2, 12: 1.4, 60: 2.0}
#: Table 9.3.1.1: ``l / h`` of the least depth, by how the span is held.
DEPTH_DIVISORS = {"simple": 16.0, "one end": 18.5, "both ends": 21.0, "cantilever": 8.0}
#: 9.7.2.3: deeper beams need skin reinforcement (mm).
SKIN_DEPTH_MM = 900.0


@dataclass(frozen=True)
class ServiceSection:
    """One section bent one way: a rectangle, or a T with its flange in compression or not.

    ``bars`` are ``(depth, area)`` from the compression face.
    """

    h: float
    b: float
    bars: tuple[tuple[float, float], ...]
    ec: float
    es: float
    fr: float
    """Modulus of rupture (:func:`rupture_modulus`)."""
    bf: float = 0.0
    hf: float = 0.0
    flange_compressed: bool = True

    @property
    def _overhang(self) -> float:
        return max(0.0, self.bf - self.b) if self.hf > 0.0 else 0.0

    @property
    def gross(self) -> tuple[float, float]:
        """``(Ig, yt)``: inertia without the bars and distance to the tension face."""
        web, flange = self.b * self.h, self._overhang * self.hf
        at = self.hf / 2.0 if self.flange_compressed else self.h - self.hf / 2.0
        centre = (web * self.h / 2.0 + flange * at) / (web + flange)
        inertia = web * self.h**2 / 12.0 + web * (self.h / 2.0 - centre) ** 2
        inertia += flange * self.hf**2 / 12.0 + flange * (at - centre) ** 2
        return inertia, self.h - centre

    @property
    def cracking_moment(self) -> float:
        """``Mcr`` (24.2.3.5)."""
        inertia, yt = self.gross
        return self.fr * inertia / yt

    def _compressed(self, c: float) -> tuple[float, float]:
        """First and second moment of the concrete above the axis at ``c``, about that axis."""
        overhang = self._overhang if self.flange_compressed else 0.0
        flange = min(c, self.hf)
        first = self.b * c * c / 2.0 + overhang * flange * (c - flange / 2.0)
        second = self.b * c**3 / 3.0
        return first, second + overhang * (flange**3 / 12.0 + flange * (c - flange / 2.0) ** 2)

    def cracked(self) -> tuple[float, float]:
        """``(c, Icr)`` of the cracked transformed section, elastic.

        Bars in compression count ``n - 1``, for the concrete they displace. Without a bar
        in tension the section cannot crack and hold: ``(0, 0)``.
        """
        n = self.es / self.ec

        def moment(c: float) -> float:
            """First moment of the transformed area about the axis at ``c``."""
            out = self._compressed(c)[0]
            for d, area in self.bars:
                out += (n - 1.0 if d < c else n) * area * (c - d)
            return out

        deepest = max((d for d, area in self.bars if area > 0.0), default=0.0)
        if deepest <= 0.0:
            return 0.0, 0.0
        low, high = 0.0, deepest
        for _ in range(80):
            middle = (low + high) / 2.0
            low, high = (middle, high) if moment(middle) < 0.0 else (low, middle)
        c = (low + high) / 2.0
        inertia = self._compressed(c)[1]
        for d, area in self.bars:
            inertia += (n - 1.0 if d < c else n) * area * (c - d) ** 2
        return c, inertia

    def effective_inertia(self, moment: float) -> float:
        """``Ie`` under the service moment ``Ma`` (Table 24.2.3.5)."""
        return effective_inertia(
            abs(moment), self.cracking_moment, self.gross[0], self.cracked()[1]
        )

    def steel_stress(self, moment: float) -> float:
        """``fs`` of the bars closest to the tension face (24.3.2.1), cracked and elastic."""
        c, inertia = self.cracked()
        if inertia <= 0.0:
            return math.inf if moment else 0.0
        deepest = max(d for d, area in self.bars if area > 0.0)
        return self.es / self.ec * abs(moment) * (deepest - c) / inertia

    @property
    def compression_ratio(self) -> float:
        """``ρ'`` of 24.2.4.1.2: the bars above the neutral axis over ``b d``."""
        c, _ = self.cracked()
        deepest = max((d for d, area in self.bars if area > 0.0), default=0.0)
        if deepest <= 0.0:
            return 0.0
        return sum(area for d, area in self.bars if d < c) / (self.b * deepest)


@dataclass(frozen=True)
class RoundServiceSection(ServiceSection):
    """A circle: ``h`` and ``b`` are its diameter."""

    @property
    def gross(self) -> tuple[float, float]:
        return math.pi * self.h**4 / 64.0, self.h / 2.0

    def _compressed(self, c: float) -> tuple[float, float]:
        # The segment of height c, by its half angle t: about the centre, then moved to its chord.
        r = self.h / 2.0
        t = math.acos(max(-1.0, min(1.0, 1.0 - c / r)))
        chord, sin, cos = r - c, math.sin(t), math.cos(t)
        area = r**2 * (t - sin * cos)
        first = 2.0 / 3.0 * r**3 * sin**3
        second = r**4 / 4.0 * (t - sin * cos + 2.0 * sin**3 * cos)
        return first - chord * area, second - 2.0 * chord * first + chord**2 * area


def rupture_modulus(fc: float, mpa: float, lam: float = 1.0) -> float:
    """``fr = 0.62 λ √f'c`` (19.2.3.1), in the units of ``fc``."""
    return 0.62 * lam * math.sqrt(fc / mpa) * mpa


def effective_inertia(ma: float, mcr: float, ig: float, icr: float) -> float:
    """``Ie`` of Table 24.2.3.5; 0 for a cracked section without tension steel."""
    limit = 2.0 / 3.0 * mcr
    if ma <= limit or icr >= ig:
        return ig
    return icr / (1.0 - (limit / ma) ** 2 * (1.0 - icr / ig))


def time_factor(months: float) -> float:
    """``ξ`` (24.2.4.1.3), linear between the ages the code gives; 0 at no time."""
    ages = [0.0, *map(float, TIME_FACTORS)]
    return float(np.interp(months, ages, [0.0, *TIME_FACTORS.values()]))


def long_term_factor(xi: float, compression_ratio: float) -> float:
    """``λΔ`` (24.2.4.1.1)."""
    return xi / (1.0 + 50.0 * compression_ratio)


def minimum_depth(span: float, held: str, fy_mpa: float) -> float:
    """Table 9.3.1.1 with 9.3.1.1.1: a deeper beam that holds nothing brittle needs no check."""
    return span / DEPTH_DIVISORS[held] * (0.4 + fy_mpa / 700.0)


def crack_spacing_limit(fs_mpa: float, cover_mm: float) -> float:
    """Largest spacing (mm) of the bars closest to the tension face (Table 24.3.2)."""
    if fs_mpa <= 0.0:
        return math.inf
    return max(0.0, min(380.0 * 280.0 / fs_mpa - 2.5 * cover_mm, 300.0 * 280.0 / fs_mpa))


def deflected_shape(x: np.ndarray, curvature: np.ndarray, fixed: str = "") -> np.ndarray:
    """Deflection at ``x`` from the curvature (positive sagging, positive downwards).

    Measured from the chord between the two ends; ``fixed`` ``"i"`` or ``"j"``: from the
    tangent at that end instead, for a cantilever.
    """
    steps = np.diff(x)
    slope = np.concatenate([[0.0], np.cumsum(steps * (curvature[1:] + curvature[:-1]) / 2.0)])
    # The curvature is linear between stations, so its double integral is exact.
    within = slope[:-1] * steps + steps**2 * (2.0 * curvature[:-1] + curvature[1:]) / 6.0
    rise = np.concatenate([[0.0], np.cumsum(within)])
    if fixed == "i":
        shape: np.ndarray = -rise
    elif fixed == "j":
        shape = rise[-1] + slope[-1] * (x - x[-1]) - rise
    else:
        shape = rise[-1] * (x - x[0]) / (x[-1] - x[0]) - rise
    return shape


def section_bars(rows: Iterable[tuple[float, float]]) -> tuple[tuple[float, float], ...]:
    """``(depth, area)`` rows, deepest last, for :class:`ServiceSection`."""
    return tuple(sorted((float(d), float(a)) for d, a in rows))


__all__ = [
    "DEPTH_DIVISORS",
    "SKIN_DEPTH_MM",
    "TIME_FACTORS",
    "RoundServiceSection",
    "ServiceSection",
    "crack_spacing_limit",
    "deflected_shape",
    "effective_inertia",
    "long_term_factor",
    "minimum_depth",
    "rupture_modulus",
    "section_bars",
    "time_factor",
]
