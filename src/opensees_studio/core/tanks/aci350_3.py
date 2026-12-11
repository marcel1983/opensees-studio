"""Earthquake loads on rectangular liquid-containing concrete tanks (ACI 350.3-20).

The equivalent static method of Chapters 4, 5 and 9 for a rectangular tank
(Type 1) on the ground, for an earthquake along one plan direction. ``L`` is
the inside length along the earthquake, ``B`` the inside width across it,
``HL`` the liquid depth. Everything SI: m, kN, kN/m³, g = 9.81 m/s².
Equations checked against the text of ACI 350.3-20:

* 9.2.1: ``Wi/WL = tanh(0.866 L/HL) / (0.866 L/HL)`` and
  ``Wc/WL = 0.264 (L/HL) tanh(3.16 HL/L)``;
* 9.2.2 (EBP): ``hi/HL = 0.5 - 0.09375 L/HL`` below ``L/HL = 1.333``, else
  0.375; ``hc/HL = 1 - [cosh(3.16 HL/L) - 1] / [3.16 (HL/L) sinh(3.16 HL/L)]``;
* 9.2.3 (IBP): ``hi'/HL = 0.45`` below ``L/HL = 0.75``, else
  ``0.866 (L/HL) / (2 tanh(0.866 L/HL)) - 0.125``; ``hc'/HL`` as ``hc`` with
  2.01 in place of 1;
* 9.2.4: ``λ = √(3.16 g tanh(3.16 HL/L))``, ``ωc = λ/√L``, ``Tc = 2π/ωc``;
* 9.4: ``Ci = SDS`` (the walls taken as rigid, which R9.2.4 allows as a
  conservative choice), ``Cc = 1.5 SD1/Tc ≤ 1.5 SDS`` up to ``TL`` and
  ``1.5 SD1 TL/Tc²`` beyond, ``Ct = Ci``;
* 9.6.1: ``ε = 0.0151 (L/HL)² - 0.1908 (L/HL) + 1.021 ≤ 1``;
* 4.1.1: ``Pw = Ci I ε Ww/Ri``, ``Pr = Ci I Wr/Ri``, ``Pi = Ci I Wi/Ri``,
  ``Pc = Cc I Wc/Rc``; 4.1.2 ``V = √((Pi + Pw + Pr)² + Pc²)``; 4.1.3 the
  moments with the EBP and IBP heights;
* 4.1.4: ``üv = Ct I b/Ri ≥ 0.2 SDS``, ``b ≥ 2/3``;
* R5.3.1: the linear distributions over the wall height of the impulsive and
  convective forces (:func:`impulsive_per_height`, :func:`convective_per_height`).

Tables 4.1.1a (``I``) and 4.1.1b (``Ri``, ``Rc``) are :data:`IMPORTANCE` and
:data:`RESPONSE_MODIFICATION`. No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

G = 9.81

#: Table 4.1.1a: importance factor by risk category.
IMPORTANCE: dict[str, float] = {"I": 1.0, "II": 1.0, "III": 1.25, "IV": 1.5}

#: Table 4.1.1b: ``(Ri on or above grade, Ri buried, Rc)`` by structure type.
RESPONSE_MODIFICATION: dict[str, tuple[float, float, float]] = {
    "anchored flexible base": (3.25, 3.5, 1.0),
    "fixed or hinged base": (2.25, 3.25, 1.0),
    "unanchored": (1.5, 2.25, 1.0),
}

#: 4.1.4.1: the least ratio of vertical to horizontal acceleration.
MIN_VERTICAL_RATIO = 2.0 / 3.0


class Aci3503Error(ValueError):
    """Numbers that do not describe the tank or the site."""


def impulsive_ratio(l_over_h: float) -> float:
    """Eq. (9.2.1a): ``Wi/WL``."""
    x = 0.866 * l_over_h
    return math.tanh(x) / x


def convective_ratio(l_over_h: float) -> float:
    """Eq. (9.2.1b): ``Wc/WL``."""
    return 0.264 * l_over_h * math.tanh(3.16 / l_over_h)


def impulsive_height_ebp(l_over_h: float) -> float:
    """Eqs. (9.2.2a, b): ``hi/HL`` excluding the bottom pressure."""
    return 0.5 - 0.09375 * l_over_h if l_over_h < 1.333 else 0.375


def convective_height_ebp(l_over_h: float) -> float:
    """Eq. (9.2.2c): ``hc/HL`` excluding the bottom pressure."""
    x = 3.16 / l_over_h
    return 1.0 - (math.cosh(x) - 1.0) / (x * math.sinh(x))


def impulsive_height_ibp(l_over_h: float) -> float:
    """Eqs. (9.2.3a, b): ``hi'/HL`` including the bottom pressure."""
    if l_over_h < 0.75:
        return 0.45
    x = 0.866 * l_over_h
    return x / (2.0 * math.tanh(x)) - 0.125


def convective_height_ibp(l_over_h: float) -> float:
    """Eq. (9.2.3c): ``hc'/HL`` including the bottom pressure."""
    x = 3.16 / l_over_h
    return 1.0 - (math.cosh(x) - 2.01) / (x * math.sinh(x))


def convective_period(length: float, depth: float) -> float:
    """Eqs. (9.2.4d to f): ``Tc = 2π √L / λ``, s."""
    lam = math.sqrt(3.16 * G * math.tanh(3.16 * depth / length))
    return 2.0 * math.pi * math.sqrt(length) / lam


def effective_mass_coefficient(l_over_h: float) -> float:
    """Eq. (9.6.1): ``ε`` of the walls of a nonflexible-base rectangular tank."""
    return min(0.0151 * l_over_h**2 - 0.1908 * l_over_h + 1.021, 1.0)


def convective_coefficient(sd1: float, sds: float, tc: float, tl: float) -> float:
    """Eqs. (9.4.2a, b): ``Cc``."""
    if tc <= tl:
        return min(1.5 * sd1 / tc, 1.5 * sds)
    return 1.5 * sd1 * tl / tc**2


def impulsive_per_height(force: float, depth: float, h: float, y: float) -> float:
    """R5.3.1 linear distribution of half the impulsive force, kN/m of height.

    ``(P/2) [4HL - 6h - (6HL - 12h)(y/HL)] / HL²``, for ``0 ≤ y ≤ HL``.
    """
    if not 0.0 <= y <= depth:
        return 0.0
    slope = (6.0 * depth - 12.0 * h) * y / depth
    return (force / 2.0) * (4.0 * depth - 6.0 * h - slope) / depth**2


def convective_per_height(force: float, depth: float, h: float, y: float) -> float:
    """R5.3.1 linear distribution of half the convective force, kN/m of height (≥ 0)."""
    if not 0.0 <= y <= depth:
        return 0.0
    if h < 2.0 * depth / 3.0:
        return max(impulsive_per_height(force, depth, h, y), 0.0)
    if y <= 3.0 * h - 2.0 * depth:
        return 0.0
    return force * (y + 2.0 * depth - 3.0 * h) / (9.0 * (depth - h) ** 2)


@dataclass(frozen=True)
class RectangularTankSeismic:
    """The tank, its liquid and the site, for one earthquake direction (SI)."""

    length: float
    """L, inside, along the earthquake, m."""
    width: float
    """B, inside, across it, m."""
    liquid_depth: float
    """HL, m."""
    wall_height: float
    """Hw, m."""
    wall_thickness: float
    """tw, m."""
    sds: float
    sd1: float
    tl: float = 8.0
    """Long-period transition TL, s (ASCE/SEI 7 maps)."""
    importance: float = 1.0
    ri: float = 2.25
    rc: float = 1.0
    vertical_ratio: float = MIN_VERTICAL_RATIO
    concrete_unit_weight: float = 24.0
    liquid_unit_weight: float = 9.81
    roof_weight: float = 0.0
    """Wr, kN (the roof's own weight and its dead load)."""

    def check(self) -> None:
        if min(self.length, self.width, self.liquid_depth, self.wall_height) <= 0.0:
            raise Aci3503Error(
                "The tank's length, width, liquid depth and wall height must be positive."
            )
        if self.liquid_depth > self.wall_height + 1e-12:
            raise Aci3503Error("The liquid cannot be deeper than the walls are high.")
        if self.sds < 0.0 or self.sd1 < 0.0 or self.tl <= 0.0:
            raise Aci3503Error("SDS and SD1 cannot be negative, TL must be positive.")
        if min(self.importance, self.ri, self.rc) <= 0.0:
            raise Aci3503Error("I, Ri and Rc must be positive.")
        if self.vertical_ratio < MIN_VERTICAL_RATIO - 1e-12:
            raise Aci3503Error("4.1.4.1: the vertical to horizontal ratio b is at least 2/3.")


@dataclass(frozen=True)
class RectangularTankForces:
    """What :func:`rectangular_tank_forces` computes, kN, m, s."""

    liquid_weight: float
    wi: float
    wc: float
    hi: float
    hc: float
    hi_ibp: float
    hc_ibp: float
    tc: float
    ci: float
    cc: float
    ct: float
    epsilon: float
    wall_weight: float
    """Ww' of one wall across the earthquake."""
    pw: float
    """Pw' of one wall across the earthquake (4.1.1b)."""
    pw_all: float
    """Pw of every wall (4.1.1a)."""
    pr: float
    pi: float
    pc: float
    base_shear: float
    moment_ebp: float
    moment_ibp: float
    vertical_acceleration: float
    """üv, in g."""
    ti: float = 0.0
    """Ti of the walls with the liquid, s; 0 when the walls are taken as rigid."""


#: The forces of a tank of either shape (a circular tank's ``wall_weight`` and
#: ``pw`` are those of the whole wall).
TankForces = RectangularTankForces


def rectangular_tank_forces(tank: RectangularTankSeismic) -> RectangularTankForces:
    """The dynamic forces of 4.1 on a rectangular tank."""
    tank.check()
    lh = tank.length / tank.liquid_depth
    wl = tank.liquid_unit_weight * tank.length * tank.width * tank.liquid_depth
    wi, wc = impulsive_ratio(lh) * wl, convective_ratio(lh) * wl
    hl = tank.liquid_depth
    tc = convective_period(tank.length, hl)
    ci = tank.sds
    cc = convective_coefficient(tank.sd1, tank.sds, tc, tank.tl)
    ct = ci
    eps = effective_mass_coefficient(lh)
    one_wall = tank.concrete_unit_weight * tank.wall_thickness * tank.width * tank.wall_height
    side_wall = tank.concrete_unit_weight * tank.wall_thickness * tank.length * tank.wall_height
    all_walls = 2.0 * (one_wall + side_wall)
    k = ci * tank.importance / tank.ri
    pw, pw_all = k * eps * one_wall, k * eps * all_walls
    pr = k * tank.roof_weight
    pi = k * wi
    pc = cc * tank.importance / tank.rc * wc
    hi, hc = impulsive_height_ebp(lh) * hl, convective_height_ebp(lh) * hl
    hi_ibp, hc_ibp = impulsive_height_ibp(lh) * hl, convective_height_ibp(lh) * hl
    hw, hr = tank.wall_height / 2.0, tank.wall_height
    base_shear = math.hypot(pi + pw_all + pr, pc)
    moment_ebp = math.hypot(pi * hi + pw_all * hw + pr * hr, pc * hc)
    moment_ibp = math.hypot(pi * hi_ibp + pw_all * hw + pr * hr, pc * hc_ibp)
    uv = max(ct * tank.importance * tank.vertical_ratio / tank.ri, 0.2 * tank.sds)
    return RectangularTankForces(
        liquid_weight=wl,
        wi=wi,
        wc=wc,
        hi=hi,
        hc=hc,
        hi_ibp=hi_ibp,
        hc_ibp=hc_ibp,
        tc=tc,
        ci=ci,
        cc=cc,
        ct=ct,
        epsilon=eps,
        wall_weight=one_wall,
        pw=pw,
        pw_all=pw_all,
        pr=pr,
        pi=pi,
        pc=pc,
        base_shear=base_shear,
        moment_ebp=moment_ebp,
        moment_ibp=moment_ibp,
        vertical_acceleration=uv,
    )


__all__ = [
    "IMPORTANCE",
    "MIN_VERTICAL_RATIO",
    "RESPONSE_MODIFICATION",
    "Aci3503Error",
    "G",
    "RectangularTankForces",
    "RectangularTankSeismic",
    "TankForces",
    "convective_coefficient",
    "convective_height_ebp",
    "convective_height_ibp",
    "convective_per_height",
    "convective_period",
    "convective_ratio",
    "effective_mass_coefficient",
    "impulsive_height_ebp",
    "impulsive_height_ibp",
    "impulsive_per_height",
    "impulsive_ratio",
    "rectangular_tank_forces",
]
