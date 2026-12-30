"""Composite plate shear walls, concrete filled: AISC 360-22 Chapter I and AISC 341-22 H7, H8.

A wall of two steel plates joined by ties with concrete between them, straight, or with
flange walls (C, I, L), and the filled box beams that couple two of them. ``inch`` and
``ksi`` are one inch and one ksi in the units of the data.

* **Stiffness** (I1.5(e)): I1-1 to I1-3; the stiffness reduction parameter is 1.0.
* **Limitations** (I1.6): 1 to 10 % of steel, the plates between ties (I1-4), the ties
  (I1-5, I1-6).
* **Axial strength** (I2.3): tension ``Fy As``; compression with ``Pno = Fy As + 0.85 f'c Ac``
  and the buckling of the wall between floors taken on a strip of the wall one tie wide,
  which leaves out the help of the flange walls; phi 0.90, Omega 1.67.
* **Flexure with axial force** (I3.5, I5(c)): the plastic stress distribution, with the
  axial force on the elastic centroid.
* **Shear** (I4.4): I4-2 with the plates and the concrete of the wall along the shear.
* **Uncoupled walls** (AISC 341 H7) and **coupled walls** (H8): plates and ties of the
  yielding region, round ends, the coupling beams, the capacity-limited forces of the
  walls (H8.3c, C-H8-1 and C-H8-2) and what the connections have to carry.

The sections are lists of rectangles (:class:`Block`), so the plastic distributions are
sums without strips; a round end is cut into slices. No Qt, no OpenSees.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np

from opensees_studio.core.design.aisc341 import Method
from opensees_studio.core.design.aisc360 import Steel, Strength
from opensees_studio.core.design.calc import CalcStep
from opensees_studio.core.design.composite_beam import concrete_modulus
from opensees_studio.core.design.composite_column import Requirement
from opensees_studio.core.design.composite_seismic import RC
from opensees_studio.core.design.composite_wall_model import CompositeWall, FilledCouplingBeam
from opensees_studio.core.number_format import format_number as _fmt

PHI, OMEGA = 0.90, 1.67
"""I2.3, I3.5 and I4.4: the same factors for every strength of a wall."""

HARDENING = 1.2
"""H8.3c: a hinge of a coupling beam carries 1.2 Mp,exp."""
SHEAR_AMPLIFICATION = 4.0
"""H8.3c: the walls' shear for higher modes and overstrength."""
_SLICES = 60
"""Slices of a round end across its diameter."""


def _available(nominal: float, method: Method) -> float:
    return PHI * nominal if method == "LRFD" else nominal / OMEGA


def _alpha(method: Method) -> float:
    """What brings a required strength to the nominal curve."""
    return 1.0 / PHI if method == "LRFD" else OMEGA


# ──────────────────────────── geometry ────────────────────────────
@dataclass(frozen=True)
class Block:
    """A rectangle of the cross section: ``x`` along the web wall, ``y`` across it."""

    x0: float
    x1: float
    y0: float
    y1: float
    steel: bool

    @property
    def area(self) -> float:
        return (self.x1 - self.x0) * (self.y1 - self.y0)


@dataclass(frozen=True, eq=False)
class PlasticCurve:
    """The plastic distribution with its neutral axis at each edge of the section.

    Between two edges the axial force is linear in the depth of the axis and the moment
    quadratic, so three values of the moment give it exactly.
    """

    axial: np.ndarray
    moment: np.ndarray
    between: np.ndarray
    """The moment with the axis halfway between two edges."""

    def moments(self, axial: np.ndarray) -> np.ndarray:
        """The moment with each axial force (tension +); 0 beyond the axial strengths."""
        k = np.clip(np.searchsorted(self.axial, axial) - 1, 0, len(self.between) - 1)
        n0, n1 = self.axial[k], self.axial[k + 1]
        s = np.clip((axial - n0) / np.where(n1 > n0, n1 - n0, 1.0), 0.0, 1.0)
        m0, m1, middle = self.moment[k], self.moment[k + 1], self.between[k]
        found = m0 + s * (4.0 * middle - 3.0 * m0 - m1) + s**2 * (2.0 * (m0 + m1) - 4.0 * middle)
        inside = (axial > self.axial[0]) & (axial < self.axial[-1])
        return np.asarray(np.where(inside, np.maximum(found, 0.0), 0.0))


@dataclass(frozen=True, eq=False)
class Face:
    """The section seen along one axis: rectangles from ``lo`` to ``hi`` and their widths."""

    lo: np.ndarray
    hi: np.ndarray
    width: np.ndarray
    steel: np.ndarray
    _curves: dict[tuple[float, float, float], PlasticCurve] = field(default_factory=dict)

    def forces(self, axis: float, fy: float, fc: float, about: float) -> tuple[float, float]:
        """``(N, M)`` with everything beyond ``axis`` in compression; tension is positive.

        ``M`` is about ``about``, positive when it compresses the far side.
        """
        cut = np.clip(axis, self.lo, self.hi)
        above, below = self.width * (self.hi - cut), self.width * (cut - self.lo)
        arm_above, arm_below = 0.5 * (self.hi + cut) - about, 0.5 * (cut + self.lo) - about
        press = np.where(self.steel, fy, fc) * above
        pull = np.where(self.steel, fy, 0.0) * below
        return (
            float(pull.sum() - press.sum()),
            float((press * arm_above).sum() - (pull * arm_below).sum()),
        )

    def turned(self) -> Face:
        """The same section seen from the other end."""
        return Face(-self.hi, -self.lo, self.width, self.steel)

    def plastic(self, axial: float, fy: float, fc: float, about: float) -> float:
        """The plastic moment that compresses the far side, with ``axial`` (tension +)."""
        return float(self.curve(fy, fc, about).moments(np.array([axial]))[0])

    def curve(self, fy: float, fc: float, about: float) -> PlasticCurve:
        """Every pair of axial force and plastic moment that compresses the far side."""
        key = (fy, fc, about)
        if key not in self._curves:
            levels = np.unique(np.concatenate([self.lo, self.hi]))
            middles = 0.5 * (levels[1:] + levels[:-1])
            at = np.array([self.forces(float(c), fy, fc, about) for c in levels])
            between = np.array([self.forces(float(c), fy, fc, about)[1] for c in middles])
            self._curves[key] = PlasticCurve(at[:, 0], at[:, 1], between)
        return self._curves[key]

    def _second(self, about: float) -> np.ndarray:
        depth = self.hi - self.lo
        area = self.width * depth
        return np.asarray(area * depth**2 / 12.0 + area * (0.5 * (self.hi + self.lo) - about) ** 2)

    def inertia(self, steel: bool, about: float) -> float:
        return float(self._second(about)[self.steel == steel].sum())

    def cracked_rigidity(
        self, axial: float, moment: float, es: float, ec: float, about: float
    ) -> float:
        """The secant ``M / curvature`` of the elastic section whose concrete takes no tension.

        ``axial`` tension positive on ``about``; ``moment`` compresses the far side.
        """
        if moment <= 0.0:
            raise ValueError("The moment must be positive.")
        strain, curvature = 0.0, 0.0
        low, high = float(self.lo.min()), float(self.hi.max())
        axis = low - 10.0 * (high - low) if axial < 0.0 else high
        for _ in range(200):
            # Only the concrete beyond the axis works; steel works everywhere.
            start = np.where(self.steel, self.lo, np.clip(axis, self.lo, self.hi))
            depth = self.hi - start
            area = self.width * depth
            arm = 0.5 * (self.hi + start) - about
            e = np.where(self.steel, es, ec)
            ea = float((e * area).sum())
            es_ = float((e * area * arm).sum())
            ei = float((e * (area * depth**2 / 12.0 + area * arm**2)).sum())
            # eps(y) = strain - curvature (y - about), tension positive.
            found = np.linalg.solve(np.array([[ea, -es_], [-es_, ei]]), np.array([axial, moment]))
            strain, curvature = float(found[0]), float(found[1])
            if curvature <= 0.0:
                break
            new = about + strain / curvature
            new = min(max(new, low - 10.0 * (high - low)), high)
            if abs(new - axis) < 1e-9 * (high - low):
                break
            axis = 0.5 * (axis + new)
        return moment / curvature if curvature > 0.0 else math.inf


def _face(blocks: tuple[Block, ...], along: bool) -> Face:
    lo = np.array([b.x0 if along else b.y0 for b in blocks])
    hi = np.array([b.x1 if along else b.y1 for b in blocks])
    width = np.array([(b.y1 - b.y0) if along else (b.x1 - b.x0) for b in blocks])
    return Face(lo, hi, width, np.array([b.steel for b in blocks]))


def _round_end(centre: float, outside: float, t: float, start: float, stop: float) -> list[Block]:
    """A filled tube between ``start`` and ``stop`` (from its centre), as slices along x."""
    out: list[Block] = []
    inside = outside / 2.0 - t
    # Equal angles, so the slices are thin where the wall runs across them.
    angles = np.linspace(
        math.acos(np.clip(start * 2.0 / outside, -1, 1)),
        math.acos(np.clip(stop * 2.0 / outside, -1, 1)),
        _SLICES + 1,
    )
    levels = np.cos(angles) * outside / 2.0

    def half(r: float, x: float) -> float:
        """Area under the half circle of radius ``r`` up to ``x``."""
        x = min(max(x, -r), r)
        return 0.5 * (x * math.sqrt(max(r * r - x * x, 0.0)) + r * r * math.asin(x / r))

    for a, b in itertools.pairwise(levels):
        if b - a <= 0.0:
            continue
        outer = (half(outside / 2.0, b) - half(outside / 2.0, a)) / (b - a)
        inner = (half(inside, b) - half(inside, a)) / (b - a)
        x0, x1 = centre + a, centre + b
        out += [Block(x0, x1, inner, outer, True), Block(x0, x1, -outer, -inner, True)]
        if inner > 0.0:
            out.append(Block(x0, x1, -inner, inner, False))
    return out


def _wall_blocks(wall: CompositeWall) -> tuple[Block, ...]:
    length, tsc, t, te = wall.length, wall.thickness, wall.plate, wall.end_plate
    out: list[Block] = []

    def web(x0: float, x1: float, concrete: tuple[float, float] | None = None) -> None:
        out.extend((Block(x0, x1, -tsc / 2, t - tsc / 2, True),))
        out.extend((Block(x0, x1, tsc / 2 - t, tsc / 2, True),))
        a, b = concrete or (x0, x1)
        out.append(Block(a, b, t - tsc / 2, tsc / 2 - t, False))

    if wall.ends != "closure":
        outside = tsc if wall.ends == "half_round" else wall.end_diameter
        radius = outside / 2.0
        if wall.ends == "half_round":
            out += _round_end(radius, outside, te, -radius, 0.0)
            out += _round_end(length - radius, outside, te, 0.0, radius)
            web(radius, length - radius)
        else:
            reach = math.sqrt(max(radius**2 - (tsc / 2.0) ** 2, 0.0))
            out += _round_end(radius, outside, te, -radius, radius)
            out += _round_end(length - radius, outside, te, -radius, radius)
            # The plates stop at the tube; the concrete between tube and plates is left out.
            web(radius + reach, length - radius - reach, (2.0 * radius, length - 2.0 * radius))
        return tuple(b for b in out if b.x1 > b.x0 and b.y1 > b.y0)

    def closure(x0: float) -> None:
        out.append(Block(x0, x0 + te, t - tsc / 2, tsc / 2 - t, True))

    if wall.shape == "planar":
        web(0.0, length, (te, length - te))
        closure(0.0)
        closure(length - te)
        return tuple(out)

    width, bf = wall.flange_width, wall.flange
    y0 = -bf / 2.0 if wall.shape == "I" else -tsc / 2.0
    y1 = y0 + bf

    def flange(x0: float) -> None:
        """A flange wall over the depth ``width``, crossed by the web wall's plates."""
        a, b = x0 + t, x0 + width - t
        out.extend((Block(x0, a, y0, y1, True), Block(b, x0 + width, y0, y1, True)))
        steel = [(-tsc / 2, t - tsc / 2), (tsc / 2 - t, tsc / 2), (y1 - te, y1)]
        if wall.shape == "I":
            steel.insert(0, (y0, y0 + te))
        out.extend(Block(a, b, lo, hi, True) for lo, hi in steel)
        for (_lo, hi), (lo, _hi) in itertools.pairwise(steel):
            out.append(Block(a, b, hi, lo, False))

    flange(0.0)
    if wall.shape == "L":
        web(width, length, (width, length - te))
        closure(length - te)
    else:
        web(width, length - width)
        flange(length - width)
    return tuple(out)


# ──────────────────────────── the wall section ────────────────────────────
@dataclass(frozen=True, eq=False)
class WallSection:
    """A wall ready to compute with."""

    wall: CompositeWall
    steel: Steel
    Ec: float
    inch: float
    ksi: float
    blocks: tuple[Block, ...]

    def _area(self, steel: bool) -> float:
        return sum(b.area for b in self.blocks if b.steel == steel)

    @cached_property
    def As(self) -> float:
        return self._area(True)

    @cached_property
    def Ac(self) -> float:
        return self._area(False)

    @property
    def Ag(self) -> float:
        return self.As + self.Ac

    @cached_property
    def along(self) -> Face:
        """The section along the web wall: its in-plane bending."""
        return _face(self.blocks, True)

    @cached_property
    def across(self) -> Face:
        return _face(self.blocks, False)

    @cached_property
    def centroid(self) -> tuple[float, float]:
        """The elastic centroid ``(x, y)``, with the rigidities of I1-2."""
        weights = np.array(
            [b.area * (self.steel.E if b.steel else 0.45 * self.Ec) for b in self.blocks]
        )
        x = np.array([0.5 * (b.x0 + b.x1) for b in self.blocks])
        y = np.array([0.5 * (b.y0 + b.y1) for b in self.blocks])
        total = weights.sum()
        return float((weights * x).sum() / total), float((weights * y).sum() / total)

    @cached_property
    def _sides(self) -> dict[tuple[bool, bool], tuple[Face, float]]:
        x, y = self.centroid
        return {
            (True, True): (self.along, x),
            (True, False): (self.along.turned(), -x),
            (False, True): (self.across, y),
            (False, False): (self.across.turned(), -y),
        }

    def face(self, in_plane: bool, positive: bool = True) -> tuple[Face, float]:
        """The section along one axis and its centroid there; seen from the far end if not
        ``positive``."""
        return self._sides[in_plane, positive]

    def rigidity(self, in_plane: bool) -> float:
        """``(EI)eff`` (I1-1)."""
        face, about = self.face(in_plane)
        return self.steel.E * face.inertia(True, about) + 0.35 * self.Ec * face.inertia(
            False, about
        )

    @property
    def axial_rigidity(self) -> float:
        """``(EA)eff`` (I1-2)."""
        return self.steel.E * self.As + 0.45 * self.Ec * self.Ac

    def shear_areas(self, in_plane: bool) -> tuple[float, float]:
        """``(Asw, Ac)`` of the walls that run along the shear; zeros when none does."""
        wall = self.wall
        inner = wall.thickness - 2.0 * wall.plate
        if in_plane:
            if wall.ends == "closure":
                return 2.0 * wall.length * wall.plate, (wall.length - 2.0 * wall.end_plate) * inner
            taken = wall.thickness if wall.ends == "half_round" else 2.0 * wall.end_diameter
            clear = wall.length - taken
            return 2.0 * clear * wall.plate, clear * inner
        count = {"planar": 0, "L": 1, "C": 2, "I": 2}[wall.shape]
        core = (wall.flange - wall.end_plate) * (wall.flange_width - 2.0 * wall.plate)
        return count * 2.0 * wall.flange * wall.plate, count * core

    def shear_rigidity(self, in_plane: bool) -> float:
        """``(GA)eff`` (I1-3)."""
        asw, ac = self.shear_areas(in_plane)
        return self.steel.G * asw + 0.4 * self.Ec * ac


def wall_section(wall: CompositeWall, *, wc_pcf: float, inch: float, ksi: float) -> WallSection:
    """The section of ``wall``; ``wc_pcf`` is its concrete's weight in lb/ft³."""
    steel = Steel(Fy=wall.fy, E=29000.0 * ksi, G=11200.0 * ksi)
    ec = concrete_modulus(wc_pcf, wall.fc / ksi) * ksi
    return WallSection(wall, steel, ec, inch, ksi, _wall_blocks(wall))


# ──────────────────────────── strengths ────────────────────────────
def tension(section: WallSection, method: Method) -> Strength:
    pn = section.steel.Fy * section.As
    return Strength(pn, _available(pn, method), "I2-14", (), (CalcStep("Pn", "Fy As", "", pn),))


def compression(section: WallSection, method: Method, *, length: float) -> Strength:
    """I2.3 with the unsupported height ``length`` between floors (I2-2, I2-3)."""
    wall, fy, es = section.wall, section.steel.Fy, section.steel.E
    pno = fy * section.As + 0.85 * wall.fc * section.Ac
    tsc, t = wall.thickness, wall.plate
    core = tsc - 2.0 * t
    strip_pno = 2.0 * t * fy + 0.85 * wall.fc * core
    ei = es * (tsc**3 - core**3) / 12.0 + 0.35 * section.Ec * core**3 / 12.0
    pe = math.pi**2 * ei / length**2 if length > 0.0 else math.inf
    ratio = strip_pno / pe
    pn = pno * (0.658**ratio if ratio <= 2.25 else 0.877 / ratio)
    equation = "I2-2" if ratio <= 2.25 else "I2-3"
    steps = (
        CalcStep("Pno", "Fy As + 0.85 f'c Ac", "", pno),
        CalcStep("(EI)eff per unit of length", "Es Is + 0.35 Ec Ic (I1-1)", "", ei),
        CalcStep("Pe per unit of length", "pi² (EI)eff / Lc²", f"Lc = {_fmt(length)}", pe),
        CalcStep("Pno / Pe", "", f"{_fmt(strip_pno)} / {_fmt(pe)}", ratio),
        CalcStep("Pn", equation, "", pn),
    )
    return Strength(pn, _available(pn, method), f"I2.3, {equation}", (), steps)


def nominal_moment(
    section: WallSection,
    axial: float,
    *,
    in_plane: bool = True,
    positive: bool = True,
    ry: float = 1.0,
    rc: float = 1.0,
) -> float:
    """The plastic moment with ``axial`` (tension +) on the elastic centroid (I1.2a, I5(c)).

    ``positive`` compresses the far end of the axis: the end of the web wall away from the
    flange of an L, or the free ends of the flanges of a C.
    """
    face, about = section.face(in_plane, positive)
    return face.plastic(axial, ry * section.steel.Fy, 0.85 * rc * section.wall.fc, about)


def shear_strength(asw: float, ac: float, steel: Steel, ec: float, method: Method) -> Strength:
    """The in-plane shear strength of I4-2 with the plates ``asw`` and the concrete ``ac``."""
    ks = steel.G * asw
    ksc = 0.7 * (ec * ac) * (steel.E * asw) / (4.0 * steel.E * asw + ec * ac)
    vn = (ks + ksc) / math.sqrt(3.0 * ks**2 + ksc**2) * asw * steel.Fy
    steps = (
        CalcStep("Asw", "", "", asw),
        CalcStep("Ks", "Gs Asw (I4-3)", "", ks),
        CalcStep("Ksc", "0.7 (Ec Ac)(Es Asw) / (4 Es Asw + Ec Ac) (I4-4)", "", ksc),
        CalcStep("Vn", "(Ks + Ksc) / sqrt(3 Ks² + Ksc²) Asw Fy", "", vn),
    )
    return Strength(vn, _available(vn, method), "I4-2", (), steps)


@dataclass(frozen=True)
class WallDemand:
    """The required strengths at one place; tension positive.

    ``moment`` positive compresses the end of the web wall (the far one from an L's flange).
    """

    axial: float = 0.0
    moment: float = 0.0
    shear: float = 0.0
    moment_across: float = 0.0
    shear_across: float = 0.0


@dataclass(frozen=True)
class WallCheck:
    """One wall under one demand: a ratio per limit state."""

    demand: WallDemand
    axial: Strength
    moment: float
    """The available in-plane moment with the axial force present."""
    moment_across: float
    shear: Strength
    axial_ratio: float
    flexure_ratio: float
    shear_ratio: float

    @property
    def ratio(self) -> float:
        return max(self.axial_ratio, self.flexure_ratio, self.shear_ratio)

    @property
    def governing(self) -> str:
        """The name of the limit state with the largest ratio."""
        return max(
            (self.axial_ratio, "Axial force"),
            (self.flexure_ratio, "Flexure with axial force"),
            (self.shear_ratio, "Shear"),
            key=lambda item: item[0],
        )[1]


def available_moment(
    section: WallSection, axial: float, method: Method, *, in_plane: bool, positive: bool
) -> float:
    """The moment on the design curve: the nominal one with both axes multiplied by phi."""
    nominal = nominal_moment(section, _alpha(method) * axial, in_plane=in_plane, positive=positive)
    return _available(nominal, method)


def _share(demand: float, capacity: float) -> float:
    if demand <= 0.0:
        return 0.0
    return demand / capacity if capacity > 0.0 else math.inf


def _moment_shares(
    section: WallSection, axial: np.ndarray, moment: np.ndarray, method: Method, in_plane: bool
) -> np.ndarray:
    """Each moment over the available one with its axial force."""
    out = np.zeros(axial.shape)
    for positive in (True, False):
        mask = (moment > 0.0) if positive else (moment < 0.0)
        if not mask.any():
            continue
        face, about = section.face(in_plane, positive)
        curve = face.curve(section.steel.Fy, 0.85 * section.wall.fc, about)
        nominal = curve.moments(_alpha(method) * axial[mask])
        available = PHI * nominal if method == "LRFD" else nominal / OMEGA
        with np.errstate(divide="ignore"):
            out[mask] = np.where(available > 0.0, np.abs(moment[mask]) / available, np.inf)
    return out


def wall_ratios(
    section: WallSection,
    axial: np.ndarray,
    moment: np.ndarray,
    shear: np.ndarray,
    moment_across: np.ndarray,
    shear_across: np.ndarray,
    method: Method,
    *,
    length: float,
) -> np.ndarray:
    """:attr:`WallCheck.ratio` of many demands at once."""
    pull, press = tension(section, method), compression(section, method, length=length)
    n = np.where(axial > 0.0, axial / pull.available, -axial / press.available)
    m = _moment_shares(section, axial, moment, method, True) + _moment_shares(
        section, axial, moment_across, method, False
    )
    v = np.zeros(axial.shape)
    for demand, in_plane in ((shear, True), (shear_across, False)):
        asw, ac = section.shear_areas(in_plane)
        if asw > 0.0:
            vn = shear_strength(asw, ac, section.steel, section.Ec, method).available
            v = np.maximum(v, np.abs(demand) / vn)
    return np.asarray(np.maximum(np.maximum(n, m), v))


def check_wall(
    section: WallSection, demand: WallDemand, method: Method, *, length: float
) -> WallCheck:
    """I2.3, I3.5 with I5(c), and I4.4. The two moments are added as shares of their strengths."""
    pull = demand.axial > 0.0
    axial = tension(section, method) if pull else compression(section, method, length=length)
    along = available_moment(
        section, demand.axial, method, in_plane=True, positive=demand.moment >= 0.0
    )
    across = available_moment(
        section, demand.axial, method, in_plane=False, positive=demand.moment_across >= 0.0
    )
    asw, ac = section.shear_areas(True)
    shear = shear_strength(asw, ac, section.steel, section.Ec, method)
    v = _share(abs(demand.shear), shear.available)
    asw, ac = section.shear_areas(False)
    if asw > 0.0:
        other = shear_strength(asw, ac, section.steel, section.Ec, method)
        v = max(v, _share(abs(demand.shear_across), other.available))
    return WallCheck(
        demand,
        axial,
        along,
        across,
        shear,
        _share(abs(demand.axial), axial.available),
        _share(abs(demand.moment), along) + _share(abs(demand.moment_across), across),
        v,
    )


# ──────────────────────────── limitations ────────────────────────────
def _at_most(name: str, value: float, most: float) -> Requirement:
    return Requirement(name, value <= most * (1 + 1e-9), f"{_fmt(value)} ≤ {_fmt(most)}")


def _at_least(name: str, value: float, least: float) -> Requirement:
    return Requirement(name, value >= least * (1 - 1e-9), f"{_fmt(value)} ≥ {_fmt(least)}")


def tie_alpha(tsc: float, t: float, diameter: float) -> float:
    """``alpha`` of I1-6, H7-8 and H8-3."""
    return 1.7 * (tsc / t - 2.0) * (t / diameter) ** 4


def tie_limit(section: WallSection, tsc: float) -> float:
    """The largest tie spacing over the plate thickness (I1-5)."""
    alpha = tie_alpha(tsc, section.wall.plate, section.wall.ties.diameter)
    return math.sqrt(section.steel.E / section.ksi / (2.0 * alpha + 1.0))


def _thicknesses(wall: CompositeWall) -> tuple[float, ...]:
    if wall.shape == "planar" or wall.flange_width == wall.thickness:
        return (wall.thickness,)
    return (wall.thickness, wall.flange_width)


def requirements(section: WallSection) -> list[Requirement]:
    """AISC 360-22 I1.6. The spacings are taken centre to centre, a little more than clear."""
    wall, t = section.wall, section.wall.plate
    share = 100.0 * section.As / section.Ag
    thin, thick = min(_thicknesses(wall)), max(_thicknesses(wall))
    return [
        _at_least("I1.6 steel, % of the section", share, 1.0),
        _at_most("I1.6 steel, % of the section", share, 10.0),
        _at_most(
            "I1-4 plate between ties, b/t",
            wall.ties.largest / t,
            1.2 * math.sqrt(section.steel.E / wall.fy),
        ),
        _at_most("I1.6b tie spacing ≤ tsc", wall.ties.largest, thin),
        _at_most("I1-5 tie spacing / t", wall.ties.largest / t, tie_limit(section, thick)),
    ]


def tie_force(section: WallSection) -> float:
    """``Treq`` of H7-3 to H7-5 on each tie of the yielding region."""
    wall, t, fy = section.wall, section.wall.plate, section.wall.fy
    w1, w2 = wall.ties.at_base()
    t1 = 2.0 * (w2 / w1) * t**2 * fy
    ratio = wall.thickness / min(w1, w2)
    t2 = t * fy * wall.thickness / 4.0 * (w2 / w1) * 6.0 / (18.0 * ratio**2 + 1.0)
    return t1 + t2


def seismic_requirements(
    section: WallSection, *, height: float, ry: float, method: Method
) -> list[Requirement]:
    """What H7 or H8 asks of the wall itself; ``height`` is ``hw``."""
    wall, t, e = section.wall, section.wall.plate, section.steel.E
    if wall.system == "none":
        return []
    letter, least = ("H7.1", 3.0) if wall.system == "uncoupled" else ("H8.1", 4.0)
    out = [_at_least(f"{letter} hw / Lw", height / wall.length, least)]
    spacing = max(wall.ties.at_base())
    if wall.ends == "closure":
        plate, ties = ("H7-6", "H7-7") if wall.system == "uncoupled" else ("H8-1", "H8-2")
        out += [
            _at_most(
                f"{plate} plate at the base, b/t", spacing / t, 1.05 * math.sqrt(e / (ry * wall.fy))
            ),
            _at_most(
                f"{ties} ties at the base, s/t",
                spacing / t,
                tie_limit(section, max(_thicknesses(wall))),
            ),
        ]
        return out
    outside = wall.thickness if wall.ends == "half_round" else wall.end_diameter
    bar = math.pi * wall.ties.diameter**2 / 4.0
    out += [
        _at_most("H7-1 ties at the base, w1", spacing, 1.8 * t * math.sqrt(e / wall.fy)),
        _at_most("H7-2 round end, D/t", outside / wall.end_plate, 0.044 * e / wall.fy),
        _at_most(
            "H7-3 tension of a tie",
            tie_force(section),
            _available(bar * wall.ties.fy, method),
        ),
    ]
    return out


# ──────────────────────────── coupling beams ────────────────────────────
@dataclass(frozen=True, eq=False)
class BeamSection:
    """A filled box with flanges and webs of their own thickness."""

    beam: FilledCouplingBeam
    steel: Steel
    Ec: float
    inch: float
    ksi: float
    blocks: tuple[Block, ...]

    @property
    def As(self) -> float:
        return sum(b.area for b in self.blocks if b.steel)

    @property
    def Ac(self) -> float:
        return sum(b.area for b in self.blocks if not b.steel)

    @property
    def Aw(self) -> float:
        """The webs, over the whole depth (I4.2)."""
        return 2.0 * self.beam.h * self.beam.tw

    @cached_property
    def depth(self) -> Face:
        return _face(self.blocks, True)

    def rigidity(self, major: bool = True) -> float:
        """``(EI)eff`` of I2-12 with ``C3`` of I2-13 (no bars)."""
        face = _face(self.blocks, major)
        c3 = min(0.45 + 3.0 * self.As / (self.As + self.Ac), 0.9)
        return self.steel.E * face.inertia(True, 0.0) + c3 * self.Ec * face.inertia(False, 0.0)

    @property
    def axial_rigidity(self) -> float:
        return self.steel.E * self.As + self.Ec * self.Ac

    @property
    def shear_rigidity(self) -> float:
        return self.steel.G * self.Aw + 0.4 * self.Ec * self.Ac

    def plastic_moment(self, *, ry: float = 1.0, rc: float = 1.0) -> float:
        """``Mp``, or ``Mp,exp`` with ``Ry Fy`` and ``Rc f'c`` (H8.5c)."""
        beam = self.beam
        return self.depth.plastic(0.0, ry * beam.fy, 0.85 * rc * beam.fc, 0.0)

    def shear_nominal(self, *, ry: float = 1.0, rc: float = 1.0) -> float:
        """I4-1 with ``Kc = 1``, the least it can be."""
        beam, ksi = self.beam, self.ksi
        concrete = 0.06 * self.Ac * math.sqrt(rc * beam.fc / ksi) * ksi
        return 0.6 * self.Aw * ry * beam.fy + concrete


def beam_section(
    beam: FilledCouplingBeam, *, wc_pcf: float, inch: float, ksi: float
) -> BeamSection:
    h, b, tf, tw = beam.h / 2.0, beam.b / 2.0, beam.tf, beam.tw
    blocks = (
        Block(-h, h, -b, tw - b, True),
        Block(-h, h, b - tw, b, True),
        Block(-h, tf - h, tw - b, b - tw, True),
        Block(h - tf, h, tw - b, b - tw, True),
        Block(tf - h, h - tf, tw - b, b - tw, False),
    )
    steel = Steel(Fy=beam.fy, E=29000.0 * ksi, G=11200.0 * ksi)
    return BeamSection(
        beam, steel, concrete_modulus(wc_pcf, beam.fc / ksi) * ksi, inch, ksi, blocks
    )


@dataclass(frozen=True)
class BeamCheck:
    """One coupling beam: its strengths, the ratios and what its connection has to carry."""

    moment: Strength
    shear: Strength
    expected_moment: float
    connection_moment: float
    """``1.2 Mp,exp`` (H8.8a)."""
    connection_shear: float
    """``2.4 Mp,exp / Lcb`` (H8-7), which is also the shear of the mechanism."""
    moment_ratio: float
    shear_ratio: float

    @property
    def ratio(self) -> float:
        return max(self.moment_ratio, self.shear_ratio)


def hinge_shear(expected: float, span: float) -> float:
    """``2.4 Mp,exp / Lcb`` (H8-6, H8-7)."""
    return 2.0 * HARDENING * expected / span


def check_beam(
    section: BeamSection,
    *,
    moment: float,
    shear: float,
    span: float,
    ry: float,
    method: Method,
    rc: float = RC,
) -> BeamCheck:
    """H8.7: the plastic moment (I1.2a) and the shear of I4.2."""
    mp, expected = section.plastic_moment(), section.plastic_moment(ry=ry, rc=rc)
    vn = section.shear_nominal()
    flexure = Strength(
        mp, _available(mp, method), "I1.2a", (), (CalcStep("Mn", "Mp, plastic stresses", "", mp),)
    )
    steps = (
        CalcStep("Aw", "2 h tw", "", section.Aw),
        CalcStep("Vn", "0.6 Aw Fy + 0.06 Kc Ac sqrt(f'c), Kc = 1", "", vn),
    )
    strength = Strength(vn, _available(vn, method), "I4-1", (), steps)
    return BeamCheck(
        flexure,
        strength,
        expected,
        HARDENING * expected,
        hinge_shear(expected, span),
        abs(moment) / flexure.available,
        abs(shear) / strength.available,
    )


def beam_requirements(
    section: BeamSection, *, span: float, wall_thickness: float, ry: float, rc: float = RC
) -> list[Requirement]:
    """H8.1 and H8.5 on one coupling beam (``L/d`` is only asked of 90 % of the storeys)."""
    beam = section.beam
    root = math.sqrt(section.steel.E / (ry * beam.fy))
    expected = section.plastic_moment(ry=ry, rc=rc)
    out = [
        _at_least(
            "H8.5a steel, % of the section", 100.0 * section.As / (section.As + section.Ac), 1.0
        ),
        _at_most("H8-4 flange, bc/tf", (beam.b - 2.0 * beam.tw) / beam.tf, 2.37 * root),
        _at_most("H8-5 web, hc/tw", (beam.h - 2.0 * beam.tf) / beam.tw, 2.66 * root),
        _at_least(
            "H8-6 Vn,exp ≥ 2.4 Mp,exp / Lcb",
            section.shear_nominal(ry=ry, rc=rc),
            hinge_shear(expected, span),
        ),
    ]
    if wall_thickness > 0.0:
        out.append(_at_least("H8.1 width ≥ wall thickness", beam.b, wall_thickness))
    return out


def slender_enough(section: BeamSection, span: float) -> bool:
    """``3 ≤ L/d ≤ 5`` (H8.1)."""
    return 3.0 - 1e-9 <= span / section.beam.h <= 5.0 + 1e-9


# ──────────────────────────── the coupled system ────────────────────────────
@dataclass(frozen=True)
class CouplingHinge:
    """One coupling beam in the mechanism: its expected moment, clear span and demand."""

    expected: float
    span: float
    demand: float
    """The flexural design demand ``Mu,cb``, from the analysis."""


@dataclass(frozen=True)
class CoupledDemand:
    """The capacity-limited seismic forces at the base of two coupled walls (H8.3c)."""

    amplifier: float
    """``gamma_1`` of C-H8-1; not below 1."""
    overturning: float
    """The overturning moment of the analysis."""
    axial: float
    """``Pw`` of C-H8-2: tension in one wall, compression in the other."""
    distance: float
    moment: float
    """What the walls take in bending: ``gamma_1 OTM - Pw L``."""
    tension_wall: float
    compression_wall: float
    steps: tuple[CalcStep, ...] = ()


def coupled_demand(
    hinges: list[CouplingHinge], *, overturning: float, distance: float, share_tension: float = 0.5
) -> CoupledDemand:
    """The forces of the mechanism with every coupling beam at ``1.2 Mp,exp``.

    ``share_tension`` is the part of the wall moment that the wall in tension takes, by
    stiffness (:func:`stiffness_share`).
    """
    capacity = HARDENING * sum(h.expected for h in hinges)
    demand = sum(abs(h.demand) for h in hinges)
    amplifier = max(capacity / demand, 1.0) if demand > 0.0 else 1.0
    axial = sum(hinge_shear(h.expected, h.span) for h in hinges)
    total = amplifier * abs(overturning)
    left = max(total - axial * distance, 0.0)
    steps = (
        CalcStep("gamma_1", "sum(1.2 Mp,exp) / sum(Mu,cb) (C-H8-1)", "", amplifier),
        CalcStep("Pw", "sum(2.4 Mp,exp / Lcb) (C-H8-2)", "", axial),
        CalcStep("Amplified overturning moment", "gamma_1 OTM", "", total),
        CalcStep("Moment left for the walls", "gamma_1 OTM - Pw L", f"L = {_fmt(distance)}", left),
    )
    return CoupledDemand(
        amplifier,
        abs(overturning),
        axial,
        distance,
        left,
        share_tension * left,
        (1.0 - share_tension) * left,
        steps,
    )


def cracked_rigidity(
    section: WallSection, axial: float, *, positive: bool, in_plane: bool = True
) -> float:
    """The secant rigidity at 60 % of the moment strength with ``axial`` (tension +).

    The concrete takes no tension, so a wall in tension is softer than one in compression.
    """
    top = nominal_moment(section, axial, in_plane=in_plane, positive=positive)
    if top <= 0.0:
        return section.rigidity(in_plane)
    face, about = section.face(in_plane, positive)
    found = face.cracked_rigidity(axial, 0.6 * top, section.steel.E, section.Ec, about)
    return found if math.isfinite(found) else section.rigidity(in_plane)


def foundation_moment(
    section: WallSection, axial: float, *, positive: bool, ry: float, in_plane: bool = True
) -> float:
    """The moment the base connection has to carry: 1.1 (H7.7c) or 1.2 (H8.9a) ``Mp,exp``."""
    factor = 1.1 if section.wall.system == "uncoupled" else HARDENING
    return factor * nominal_moment(
        section, axial, in_plane=in_plane, positive=positive, ry=ry, rc=RC
    )
