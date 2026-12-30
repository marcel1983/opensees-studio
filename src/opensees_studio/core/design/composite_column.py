"""Composite columns: AISC 360-22 Chapter I (I1.3 to I1.5, I2.1, I2.2, I3.3, I3.4, I4, I5).

A rectangular or round HSS, a pipe or a box of plates **filled** with concrete, or an
I-shape **encased** in reinforced concrete, doubly symmetric, under axial force, biaxial
bending and shear. Every quantity is in one consistent unit system; ``inch`` and ``ksi``
are one inch and one ksi in it, for the limits the Specification gives in those units.

* **Classification** (I1.4, Tables I1.1a and I1.1b): compact, noncompact or slender for
  compression and for flexure; past the last column of the table the section is not
  permitted. An encased shape needs none (I1.2).
* **Compression** (I2.1b, I2.2b): ``Pno`` of I2-7 or I2-9a to I2-9e, ``(EI)eff`` of I2-5
  or I2-12 about each axis, I2-2 or I2-3; phi 0.75, Omega 2.00. Not less than the bare
  steel member's Chapter E strength.
* **Tension** (I2-8, I2-14): the steel and the bars yield.
* **Flexure** (I3.3, I3.4b): the plastic stress distribution, 0.85 f'c (0.95 f'c in a
  round tube); for a noncompact section I3-5b between Mp and My, for a slender one the
  first yield moment with the compression flange at Fn (Fig. C-I3.8). An encased shape
  without steel anchors takes the plastic moment of the steel alone (I3.3a(2)).
* **Shear**: I4-1 with ``Kc = 1``, which is the least it can be; an encased shape takes
  the better of the steel alone (I4.1(a)) and the steel with the ties (I4.1(c)).
* **Interaction** (I5): the simplified plastic curve of the Commentary (C-I5-1) for a
  compact or encased section, I5-1 with Table I5.1 for the others, or H1.1.

The stress distributions are summed over strips across the depth
(:class:`Profile`), the same for every shape, so the rounded corners of an HSS and the
bars of an encased shape are where they are; the closed forms of the Manual's Tables 6-2
and 6-3 are their special cases.

Load transfer and studs (I6, I8.3) are in :mod:`core.design.load_transfer`. Not covered:
bars inside a filled section, high strength materials (Appendix 2), the strength of the concrete alone in shear (I4.1(b)),
composite plate shear walls. No Qt, no OpenSees.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field, replace
from typing import Literal

import numpy as np

from opensees_studio.core.design.aisc360 import IShape, Method, Steel, Strength
from opensees_studio.core.design.aisc360_shapes import RectHSS, RoundHSS
from opensees_studio.core.design.calc import CalcStep, LimitStateCheck
from opensees_studio.core.design.composite_beam import concrete_modulus
from opensees_studio.core.design.composite_column_model import ColumnInteraction, Encasement
from opensees_studio.core.design.stability import b1, pe1
from opensees_studio.core.number_format import format_number

Kind = Literal["filled rectangular", "filled round", "encased"]
Compactness = Literal["compact", "noncompact", "slender", "not permitted"]

PHI_C, OMEGA_C = 0.75, 2.00
PHI_T, OMEGA_T = 0.90, 1.67
PHI_B, OMEGA_B = 0.90, 1.67
PHI_V, OMEGA_V = 0.90, 1.67
PHI_VS, OMEGA_VS = 0.75, 2.00
"""Shear of an encased shape with its ties, I4.1(c)."""

#: I1.5(d): the stiffness reduction parameter of a composite member.
TAU_B = 0.8

#: Table I1.1a: (lambda_p, lambda_r, maximum) of compression, on sqrt(E/Fy) or E/Fy.
_AXIAL_RECT = (2.26, 3.00, 5.00)
_AXIAL_ROUND = (0.15, 0.19, 0.31)
#: Table I1.1b: flexure.
_FLANGE = (2.26, 3.00, 5.00)
_WEB = (3.00, 5.70, 5.70)
_FLEXURE_ROUND = (0.09, 0.31, 0.31)

_STRIPS = 120
"""Strips in each band of the depth (between two changes of the outline)."""


def _phi(nominal: float, phi: float, omega: float, method: Method) -> float:
    return phi * nominal if method == "LRFD" else nominal / omega


class PlateBox(RectHSS):
    """A box of four welded plates: the clear distances are the widths (B4.1b)."""

    @property
    def b_flat(self) -> float:
        return self.B - 2.0 * self.t

    @property
    def h_flat(self) -> float:
        return self.H - 2.0 * self.t


def plate_box(name: str, h: float, b: float, t: float) -> PlateBox:
    """The properties of a box with square corners, welds left out."""
    hi, bi = h - 2.0 * t, b - 2.0 * t
    area = b * h - bi * hi
    ix = (b * h**3 - bi * hi**3) / 12.0
    iy = (h * b**3 - hi * bi**3) / 12.0
    enclosed = (b - t) * (h - t)
    return PlateBox(
        name=name,
        A=area,
        H=h,
        B=b,
        t=t,
        Ix=ix,
        Iy=iy,
        Zx=(b * h**2 - bi * hi**2) / 4.0,
        Zy=(h * b**2 - hi * bi**2) / 4.0,
        Sx=2.0 * ix / h,
        Sy=2.0 * iy / b,
        rx=math.sqrt(ix / area),
        ry=math.sqrt(iy / area),
        J=4.0 * enclosed**2 * t / (2.0 * (b - t + h - t)),
    )


# ──────────────────────────── strips ────────────────────────────
@dataclass(frozen=True, eq=False)
class Profile:
    """The areas of each material in strips across the depth, for bending about one axis.

    ``edges`` runs from the bottom to the top face, zero at the middle.
    """

    edges: np.ndarray
    steel: np.ndarray
    concrete: np.ndarray
    bars: np.ndarray

    @property
    def depth(self) -> float:
        return float(self.edges[-1] - self.edges[0])

    @property
    def centres(self) -> np.ndarray:
        return np.asarray(0.5 * (self.edges[1:] + self.edges[:-1]))

    def inertia(self, areas: np.ndarray) -> float:
        """Second moment of ``areas`` about the middle, each strip with its own."""
        thickness = np.diff(self.edges)
        return float(np.sum(areas * (self.centres**2 + thickness**2 / 12.0)))

    def plastic(self, fy: float, fc: float, fyr: float) -> float:
        """Mp of pure bending: steel and bars at yield, concrete at ``fc`` above the axis."""
        yielded = fy * self.steel + fyr * self.bars
        push = fc * self.concrete
        # Axial force with the neutral axis at each edge, compression positive.
        above = np.concatenate([[0.0], np.cumsum((2.0 * yielded + push)[::-1])])[::-1]
        force = above - yielded.sum()
        # ``force`` falls from the bottom edge to the top one: find where it is zero.
        axis = float(np.interp(0.0, force[::-1], self.edges[::-1]))
        share = np.clip((self.edges[1:] - axis) / np.diff(self.edges), 0.0, 1.0)
        arm_above = 0.5 * (self.edges[1:] + np.maximum(self.edges[:-1], axis))
        moment = np.sum(share * (2.0 * yielded + push) * arm_above)
        return float(moment - np.sum(yielded * self.centres))

    def _balance(self, stresses: object) -> float:
        """The moment of a stress state whose axis height ``c`` (from the top) balances it."""
        low, high = 1e-6 * self.depth, (1.0 - 1e-6) * self.depth
        y = self.centres
        for _ in range(80):
            c = 0.5 * (low + high)
            forces = stresses(c)  # type: ignore[operator]
            if float(forces.sum()) > 0.0:
                high = c
            else:
                low = c
        return float(np.sum(stresses(0.5 * (low + high)) * y))  # type: ignore[operator]

    def first_yield(self, fy: float, fc: float, wall: float) -> float:
        """My of I3.4b(b): the compression flange at ``fy``, the concrete linear up to ``fc``.

        Below the axis the steel is linear and stays at ``fy`` once it yields; the flanges
        (the outer ``wall`` of the depth) are at yield throughout, as in Fig. C-I3.8(b).
        """
        top = self.edges[-1]
        y = self.centres

        def forces(c: float) -> np.ndarray:
            height = y - (top - c)
            steel = np.clip(fy * height / c, -fy, fy)
            steel[y > top - wall] = fy
            steel[y < -top + wall] = -fy
            inner = max(c - wall, 1e-9 * self.depth)
            concrete = np.where(height > 0.0, np.minimum(fc * height / inner, fc), 0.0)
            return np.asarray(steel * self.steel + concrete * self.concrete)

        return self._balance(forces)

    def flange_buckling(self, fn: float, fy: float, fc: float, wall: float) -> float:
        """Mcr of I3.4b(c): the compression flange at ``fn``, the tension flange at ``fy``.

        Both sides linear from the axis to their flange, as in Fig. C-I3.8(c).
        """
        top = self.edges[-1]
        y = self.centres

        def forces(c: float) -> np.ndarray:
            height = y - (top - c)
            steel = np.where(height > 0.0, fn * height / c, fy * height / (self.depth - c))
            steel[y > top - wall] = fn
            steel[y < -top + wall] = -fy
            inner = max(c - wall, 1e-9 * self.depth)
            concrete = np.where(height > 0.0, np.minimum(fc * height / inner, fc), 0.0)
            return np.asarray(steel * self.steel + concrete * self.concrete)

        return self._balance(forces)


def _edges(levels: list[float]) -> np.ndarray:
    """Strips between the levels (upper half), mirrored below the middle."""
    marks = [0.0]
    for level in sorted(abs(v) for v in levels):
        if level > marks[-1] + 1e-9 * max(levels):  # two levels a rounding apart are one
            marks.append(level)
    upper = np.concatenate(
        [np.linspace(a, b, _STRIPS + 1)[:-1] for a, b in itertools.pairwise(marks)]
        + [np.array([marks[-1]])]
    )
    return np.concatenate([-upper[:0:-1], upper])


def _rounded_width(y: np.ndarray, depth: float, width: float, radius: float) -> np.ndarray:
    """Width at height ``y`` of a rectangle with rounded corners (0 outside it)."""
    distance = np.abs(y) - (depth / 2.0 - radius)
    inside = np.sqrt(np.clip(radius**2 - np.clip(distance, 0.0, None) ** 2, 0.0, None))
    full = np.where(distance > 0.0, width - 2.0 * radius + 2.0 * inside, width)
    return np.asarray(np.where(np.abs(y) < depth / 2.0, full, 0.0))


def _filled_rect_profile(
    depth: float, width: float, t: float, radius: float, area: float
) -> Profile:
    """A tube bent along ``depth``: outside corner ``radius``, inside one ``radius - t``."""
    inner = max(radius - t, 0.0)
    edges = _edges([depth / 2.0, depth / 2.0 - t, depth / 2.0 - radius, depth / 2.0 - t - inner])
    y = 0.5 * (edges[1:] + edges[:-1])
    dy = np.diff(edges)
    concrete = _rounded_width(y, depth - 2.0 * t, width - 2.0 * t, inner) * dy
    steel = _rounded_width(y, depth, width, radius) * dy - concrete
    return Profile(edges, steel * area / steel.sum(), concrete, np.zeros_like(dy))


def _filled_round_profile(diameter: float, t: float, area: float) -> Profile:
    return _filled_rect_profile(diameter, diameter, t, diameter / 2.0, area)


def _bar_levels(count: int, size: float, centre: float) -> np.ndarray:
    return np.asarray(np.linspace(-size / 2.0 + centre, size / 2.0 - centre, count))


def _encased_profile(shape: IShape, enc: Encasement, major: bool) -> Profile:
    """An I-shape in its concrete; each bar is spread over its own diameter."""
    depth, width = (enc.h, enc.b) if major else (enc.b, enc.h)
    along, across = (enc.bars_h, enc.bars_b) if major else (enc.bars_b, enc.bars_h)
    if major:
        levels = [shape.d / 2.0, shape.d / 2.0 - shape.tf]
    else:
        levels = [shape.bf / 2.0, shape.tw / 2.0]
    rows = _bar_levels(along, depth, enc.bar_centre)
    counts = [across if k in (0, along - 1) else 2 for k in range(along)]
    half = enc.bar_diameter / 2.0
    levels += [depth / 2.0, *(rows + half), *(rows - half)]
    edges = _edges([float(v) for v in levels])
    y = 0.5 * (edges[1:] + edges[:-1])
    dy = np.diff(edges)
    if major:
        chord = np.where(np.abs(y) < shape.d / 2.0 - shape.tf, shape.tw, shape.bf)
        chord = np.where(np.abs(y) < shape.d / 2.0, chord, 0.0)
    else:
        web = shape.d - 2.0 * shape.tf
        chord = 2.0 * shape.tf + np.where(np.abs(y) < shape.tw / 2.0, web, 0.0)
        chord = np.where(np.abs(y) < shape.bf / 2.0, chord, 0.0)
    steel = chord * dy
    steel = steel * shape.A / steel.sum()
    bars = np.zeros_like(dy)
    for level, count in zip(rows, counts, strict=True):
        inside = np.abs(y - level) < half
        bars += np.where(inside, dy, 0.0) * count * enc.bar_area / dy[inside].sum()
    concrete = np.clip(width * dy - steel - bars, 0.0, None)
    return Profile(edges, steel, concrete, bars)


# ──────────────────────────── the section ────────────────────────────
@dataclass(frozen=True)
class Slenderness:
    """One width-to-thickness ratio against its three limits (Table I1.1a or I1.1b)."""

    element: str
    value: float
    lambda_p: float
    lambda_r: float
    maximum: float

    @property
    def kind(self) -> Compactness:
        if self.value > self.maximum:
            return "not permitted"
        if self.value > self.lambda_r:
            return "slender"
        return "noncompact" if self.value > self.lambda_p else "compact"

    @property
    def share(self) -> float:
        """How far between ``lambda_p`` (0) and ``lambda_r`` (1) it is."""
        return min(max((self.value - self.lambda_p) / (self.lambda_r - self.lambda_p), 0.0), 1.0)


_ORDER: tuple[Compactness, ...] = ("compact", "noncompact", "slender", "not permitted")


def _worst(items: tuple[Slenderness, ...]) -> Compactness:
    return max((i.kind for i in items), key=_ORDER.index, default="compact")


@dataclass(frozen=True, eq=False)
class ColumnSection:
    """A composite section with what the strengths need, about its two axes.

    The major axis is the steel shape's; ``depth_x`` is the size along its depth.
    """

    name: str
    kind: Kind
    shape: IShape | RectHSS | RoundHSS
    steel: Steel
    fc: float
    Ec: float
    major: Profile
    minor: Profile
    encasement: Encasement | None
    axial_elements: tuple[Slenderness, ...]
    major_elements: tuple[Slenderness, ...]
    minor_elements: tuple[Slenderness, ...]
    inch: float
    ksi: float
    lightweight: bool = False

    @property
    def As(self) -> float:
        return self.shape.A

    @property
    def Ac(self) -> float:
        return float(self.major.concrete.sum())

    @property
    def Asr(self) -> float:
        return self.encasement.bar_count * self.encasement.bar_area if self.encasement else 0.0

    @property
    def Ag(self) -> float:
        return self.As + self.Ac + self.Asr

    @property
    def fyr(self) -> float:
        return self.encasement.fyr if self.encasement else 0.0

    @property
    def c2(self) -> float:
        """The share of f'c in the plastic stress distribution (I1.2a)."""
        return 0.95 if self.kind == "filled round" else 0.85

    @property
    def axial_class(self) -> Compactness:
        return _worst(self.axial_elements)

    @property
    def composite_flexure(self) -> bool:
        """The concrete counts in bending: always in a filled section, with anchors outside."""
        return self.encasement is None or self.encasement.anchors

    @property
    def rigidity_factor(self) -> float:
        """C1 of I2-6 (encased) or C3 of I2-13 (filled)."""
        ratio = (self.As + self.Asr) / self.Ag
        if self.encasement is not None:
            return min(0.25 + 3.0 * ratio, 0.7)
        return min(0.45 + 3.0 * ratio, 0.9)

    def rigidity(self, major: bool) -> float:
        """``(EI)eff`` about one axis, I2-5 or I2-12."""
        profile = self.major if major else self.minor
        steel = self.shape.Ix if major else self.shape.Iy
        return (
            self.steel.E * steel
            + self.steel.E * profile.inertia(profile.bars)
            + self.rigidity_factor * self.Ec * profile.inertia(profile.concrete)
        )

    @property
    def axial_rigidity(self) -> float:
        """I1.5(b): the sum of the elastic axial stiffnesses."""
        return self.steel.E * (self.As + self.Asr) + self.Ec * self.Ac


def _limits(coefficients: tuple[float, float, float], base: float) -> tuple[float, float, float]:
    p, r, top = coefficients
    return p * base, r * base, top * base


def column_section(
    name: str,
    shape: IShape | RectHSS | RoundHSS,
    steel: Steel,
    *,
    fc: float,
    wc_pcf: float,
    encasement: Encasement | None = None,
    lightweight: bool = False,
    inch: float = 1.0,
    ksi: float = 1.0,
) -> ColumnSection:
    """The composite section of ``shape`` filled with, or encased in, concrete.

    Raises:
        ValueError: a shape that cannot be filled or encased, or that does not fit.
    """
    ec = concrete_modulus(wc_pcf, fc / ksi) * ksi
    kind: Kind
    axial: tuple[Slenderness, ...] = ()
    flex_x: tuple[Slenderness, ...] = ()
    flex_y: tuple[Slenderness, ...] = ()
    if encasement is not None:
        if not isinstance(shape, IShape):
            raise ValueError(f"{shape.name} is not an I-shape: only those are encased.")
        if shape.d >= encasement.h or shape.bf >= encasement.b:
            raise ValueError(f"{shape.name} does not fit in the concrete.")
        kind = "encased"
        major = _encased_profile(shape, encasement, True)
        minor = _encased_profile(shape, encasement, False)
    elif isinstance(shape, RoundHSS):
        kind = "filled round"
        major = minor = _filled_round_profile(shape.D, shape.t, shape.A)
        base = steel.E / steel.Fy
        ratio = shape.D / shape.t
        axial = (Slenderness("D/t", ratio, *_limits(_AXIAL_ROUND, base)),)
        flex_x = flex_y = (Slenderness("D/t", ratio, *_limits(_FLEXURE_ROUND, base)),)
    elif isinstance(shape, RectHSS):
        kind = "filled rectangular"
        radius = 0.0 if isinstance(shape, PlateBox) else 2.0 * shape.t
        major = _filled_rect_profile(shape.H, shape.B, shape.t, radius, shape.A)
        minor = _filled_rect_profile(shape.B, shape.H, shape.t, radius, shape.A)
        base = math.sqrt(steel.E / steel.Fy)
        b, h = shape.b_flat / shape.t, shape.h_flat / shape.t
        axial = (Slenderness("max(b/t, h/t)", max(b, h), *_limits(_AXIAL_RECT, base)),)
        flex_x = (
            Slenderness("b/t", b, *_limits(_FLANGE, base)),
            Slenderness("h/t", h, *_limits(_WEB, base)),
        )
        flex_y = (
            Slenderness("h/t", h, *_limits(_FLANGE, base)),
            Slenderness("b/t", b, *_limits(_WEB, base)),
        )
    else:
        raise ValueError(f"{shape.name} is not an HSS, a pipe or a box: it cannot be filled.")
    return ColumnSection(
        name=name,
        kind=kind,
        shape=shape,
        steel=steel,
        fc=fc,
        Ec=ec,
        major=major,
        minor=minor,
        encasement=encasement,
        axial_elements=axial,
        major_elements=flex_x,
        minor_elements=flex_y,
        inch=inch,
        ksi=ksi,
        lightweight=lightweight,
    )


# ──────────────────────────── strengths ────────────────────────────
def _fmt(value: float) -> str:
    return format_number(value)


def _buckling_stress(section: ColumnSection, value: float) -> tuple[float, str]:
    """``Fn`` of a slender wall: I2-10 (rectangular) or I2-11 (round)."""
    e, fy = section.steel.E, section.steel.Fy
    if section.kind == "filled round":
        return 0.72 * fy / (value * fy / e) ** 0.2, "I2-11"
    return 9.0 * e / value**2, "I2-10"


def squash_strength(section: ColumnSection) -> tuple[float, str, tuple[CalcStep, ...]]:
    """``Pno``, its equation and steps: I2-7 or I2-9."""
    fy, fc = section.steel.Fy, section.fc
    if section.encasement is not None:
        pno = fy * section.As + section.fyr * section.Asr + 0.85 * fc * section.Ac
        return pno, "I2-7", (CalcStep("Pno", "Fy As + Fysr Asr + 0.85 f'c Ac", "", pno),)
    wall = section.axial_elements[0]
    pp = fy * section.As + section.c2 * fc * section.Ac
    first = CalcStep(
        "Wall slenderness",
        "Table I1.1a: lambda_p, lambda_r",
        f"{_fmt(wall.lambda_p)}, {_fmt(wall.lambda_r)}",
        wall.value,
    )
    plastic = CalcStep("Pp", "Fy As + C2 f'c Ac (I2-9b)", f"C2 = {section.c2:g}", pp)
    if wall.kind == "compact":
        return pp, "I2-9a", (first, plastic)
    if wall.kind == "noncompact":
        py = fy * section.As + 0.7 * fc * section.Ac
        pno = pp - (pp - py) * wall.share**2
        return (
            pno,
            "I2-9c",
            (
                first,
                plastic,
                CalcStep("Py", "Fy As + 0.7 f'c Ac (I2-9d)", "", py),
                CalcStep(
                    "Pno", "Pp - (Pp - Py)(lambda - lambda_p)²/(lambda_r - lambda_p)²", "", pno
                ),
            ),
        )
    fn, equation = _buckling_stress(section, wall.value)
    pno = fn * section.As + 0.7 * fc * section.Ac
    return (
        pno,
        "I2-9e",
        (
            first,
            CalcStep("Fn", equation, "", fn),
            CalcStep("Pno", "Fn As + 0.7 f'c Ac", "", pno),
        ),
    )


def compression(
    section: ColumnSection, method: Method, *, length_x: float, length_y: float
) -> Strength:
    """Available compressive strength for the effective lengths ``Lcx`` and ``Lcy`` (I2)."""
    pno, equation, steps = squash_strength(section)
    slender: list[tuple[float, str, float]] = []
    for major, length in ((True, length_x), (False, length_y)):
        if length > 0.0:
            ei = section.rigidity(major)
            slender.append((math.pi**2 * ei / length**2, "x" if major else "y", ei))
    factor = "C1" if section.encasement is not None else "C3"
    if not slender:
        pn, column = pno, equation
    else:
        pe, axis, ei = min(slender)
        ratio = pno / pe
        pn = pno * 0.658**ratio if ratio <= 2.25 else 0.877 * pe
        column = "I2-2" if ratio <= 2.25 else "I2-3"
        steps += (
            CalcStep(factor, "I2-6" if factor == "C1" else "I2-13", "", section.rigidity_factor),
            CalcStep(f"(EI)eff, axis {axis}", "I2-5" if factor == "C1" else "I2-12", "", ei),
            CalcStep("Pe", "pi² (EI)eff / Lc² (I2-4)", "", pe),
            CalcStep("Pno / Pe", "", f"{_fmt(pno)} / {_fmt(pe)}", ratio),
        )
    steps += (CalcStep("Pn", column, "", pn),)
    composite = Strength(pn, _phi(pn, PHI_C, OMEGA_C, method), f"{equation}, {column}", (), steps)
    bare = section.shape.compression(section.steel, method, length_x=length_x, length_y=length_y)
    if bare.available > composite.available:
        note = "The bare steel member is stronger (I2.1b, I2.2b): its Chapter E strength is used."
        return replace(bare, notes=(*bare.notes, note))
    return composite


def tension(section: ColumnSection, method: Method) -> Strength:
    """I2-8 or I2-14: the steel shape and the bars yield."""
    pn = section.steel.Fy * section.As + section.fyr * section.Asr
    equation = "I2-8" if section.encasement is not None else "I2-14"
    step = CalcStep("Pn", "Fy As + Fysr Asr", "", pn)
    return Strength(pn, _phi(pn, PHI_T, OMEGA_T, method), equation, (), (step,))


def flexure(section: ColumnSection, method: Method, *, major: bool) -> Strength:
    """Available flexural strength about one axis (I3.3, I3.4b)."""
    fy = section.steel.Fy
    profile = section.major if major else section.minor
    if not section.composite_flexure:
        assert isinstance(section.shape, IShape)
        modulus = section.shape.Zx if major else section.shape.Zy
        mn = fy * modulus
        step = CalcStep("Mn", "Fy Z of the steel shape alone (no steel anchors)", "", mn)
        return Strength(mn, _phi(mn, PHI_B, OMEGA_B, method), "I3.3a(2)", (), (step,))
    mp = profile.plastic(fy, section.c2 * section.fc, section.fyr)
    steps = [CalcStep("Mp", f"Plastic stress distribution, {section.c2:g} f'c (I1.2a)", "", mp)]
    if section.encasement is not None:
        return Strength(mp, _phi(mp, PHI_B, OMEGA_B, method), "I3.3a(3)", (), tuple(steps))
    elements = section.major_elements if major else section.minor_elements
    steps += [
        CalcStep(
            f"Slenderness {item.element}",
            "Table I1.1b: lambda_p, lambda_r",
            f"{_fmt(item.lambda_p)}, {_fmt(item.lambda_r)}",
            item.value,
        )
        for item in elements
    ]
    wall = section.shape.t  # type: ignore[union-attr]
    kind = _worst(elements)
    if kind == "compact":
        mn, equation = mp, "I3-5a"
    elif kind == "noncompact":
        my = profile.first_yield(fy, 0.7 * section.fc, wall)
        mn = mp - max(mp - my, 0.0) * max(item.share for item in elements)
        equation = "I3-5b"
        steps += [
            CalcStep("My", "First yield, concrete up to 0.7 f'c", "", my),
            CalcStep("Mn", "Mp - (Mp - My)(lambda - lambda_p)/(lambda_r - lambda_p)", "", mn),
        ]
    else:
        fn, from_ = _buckling_stress(section, elements[0].value)
        fn = min(fn, fy)
        mn = profile.flange_buckling(fn, fy, 0.7 * section.fc, wall)
        equation = "I3.4b(c)"
        steps += [
            CalcStep("Fn", from_, "", fn),
            CalcStep("Mn", "First yield, compression flange at Fn", "", mn),
        ]
    return Strength(mn, _phi(mn, PHI_B, OMEGA_B, method), equation, (), tuple(steps))


def shear(section: ColumnSection, method: Method, *, major: bool, length: float) -> Strength:
    """Available shear strength along the depth (``major``) or across it (I4)."""
    shape, fy = section.shape, section.steel.Fy
    enc = section.encasement
    if enc is not None:
        own = shape.shear_major if major else shape.shear_minor
        alone = own(section.steel, method, length=length)
        steel_only = replace(alone, equation=f"I4.1(a), {alone.equation}")
        depth = (enc.h if major else enc.b) - enc.bar_centre
        ties = 2.0 * math.pi * enc.tie_diameter**2 / 4.0 * enc.fyr * depth / enc.tie_spacing
        vn = alone.nominal + ties
        steps = (
            CalcStep("Vn of the steel shape", alone.equation, "", alone.nominal),
            CalcStep("Vs of two tie legs", "Av fyt d / s (ACI 318)", "", ties),
        )
        both = Strength(vn, _phi(vn, PHI_VS, OMEGA_VS, method), "I4.1(c)", (), steps)
        return both if both.available > steel_only.available else steel_only
    if isinstance(shape, RoundHSS):
        av = 2.0 * shape.A / math.pi
    else:
        assert isinstance(shape, RectHSS)
        # The Manual's examples take H - 3t for a box too, slightly less than its clear web.
        av = 2.0 * ((shape.H if major else shape.B) - 3.0 * shape.t) * shape.t
    concrete = 0.06 * section.Ac * math.sqrt(section.fc / section.ksi) * section.ksi
    vn = 0.6 * av * fy + concrete
    steps = (
        CalcStep("Av", "2 As / pi" if isinstance(shape, RoundHSS) else "2 h t", "", av),
        CalcStep("Vn", "0.6 Av Fy + 0.06 Kc Ac sqrt(f'c), Kc = 1", "", vn),
    )
    return Strength(vn, _phi(vn, PHI_V, OMEGA_V, method), "I4-1", (), steps)


# ──────────────────────────── limitations ────────────────────────────
@dataclass(frozen=True)
class Requirement:
    """One limitation or detailing rule: what it asks, what there is, whether it is met."""

    name: str
    met: bool
    text: str


def requirements(section: ColumnSection) -> list[Requirement]:
    """The limitations of I1.3, I1.4, I2.1a, I2.1e and I2.2a, and ACI 318's on the bars."""
    inch, ksi = section.inch, section.ksi
    out: list[Requirement] = []

    def at_least(name: str, value: float, limit: float) -> None:
        out.append(Requirement(name, value >= limit * (1 - 1e-9), f"{_fmt(value)} ≥ {_fmt(limit)}"))

    def at_most(name: str, value: float, limit: float) -> None:
        out.append(Requirement(name, value <= limit * (1 + 1e-9), f"{_fmt(value)} ≤ {_fmt(limit)}"))

    top = 6.0 if section.lightweight else 10.0
    at_least("I1.3(a) least f'c", section.fc, 3.0 * ksi)
    at_most("I1.3(a) largest f'c", section.fc, top * ksi)
    at_most("I1.3(b) Fy of the shape", section.steel.Fy, 75.0 * ksi)
    where = "I2.1a(a)" if section.encasement is not None else "I2.2a(a)"
    at_least(f"{where} steel area over the gross area", section.As / section.Ag, 0.01)
    for table, items in (
        ("Table I1.1a", section.axial_elements),
        ("Table I1.1b", (*section.major_elements, *section.minor_elements)),
    ):
        for item in items:
            if item.kind == "not permitted":
                at_most(f"{table} largest {item.element}", item.value, item.maximum)
    enc = section.encasement
    if enc is None:
        return out
    assert isinstance(section.shape, IShape)
    ratio = section.Asr / section.Ag
    at_most("I1.3(c) Fy of the bars", enc.fyr, 80.0 * ksi)
    at_least("I2.1a(c) bar area over the gross area", ratio, 0.004)
    at_most("I2.1a(d) bar area over the gross area", ratio, 0.08)
    at_least("I2.1a(b) tie diameter", enc.tie_diameter, 0.375 * inch)
    widest = 16.0 * inch if enc.tie_diameter >= 0.5 * inch * (1 - 1e-9) else 12.0 * inch
    at_most("I2.1a(b) tie spacing", enc.tie_spacing, min(widest, 0.5 * min(enc.h, enc.b)))
    clear = max(1.5 * enc.bar_diameter, 1.5 * inch)
    at_least("I2.1e(a) clear distance from the shape to the bars", _core_clearance(section), clear)
    for count, size in ((enc.bars_h, enc.h), (enc.bars_b, enc.b)):
        gap = (size - 2.0 * enc.bar_centre) / (count - 1) - enc.bar_diameter
        at_least("ACI 318 25.2.3 clear distance between bars", gap, clear)
    cover = enc.bar_centre - enc.bar_diameter / 2.0 - enc.tie_diameter
    at_least("ACI 318 20.5.1.3 cover of the ties", cover, 1.5 * inch)
    return out


def _core_clearance(section: ColumnSection) -> float:
    """The least clear distance from a bar to the steel shape."""
    enc, shape = section.encasement, section.shape
    assert enc is not None and isinstance(shape, IShape)
    ys = _bar_levels(enc.bars_h, enc.h, enc.bar_centre)
    zs = _bar_levels(enc.bars_b, enc.b, enc.bar_centre)
    bars = [(y, z) for y in (ys[0], ys[-1]) for z in zs]
    bars += [(y, z) for y in ys for z in (zs[0], zs[-1])]
    least = math.inf
    for y, z in bars:
        # The shape's outline as its enclosing rectangle: a bar is never between the flanges.
        dy = max(abs(y) - shape.d / 2.0, 0.0)
        dz = max(abs(z) - shape.bf / 2.0, 0.0)
        least = min(least, math.hypot(dy, dz))
    return least - enc.bar_diameter / 2.0


# ──────────────────────────── the member ────────────────────────────
@dataclass(frozen=True)
class ColumnDemand:
    """Required strengths at one section: axial (tension +), moments and shears."""

    axial: float
    moment_major: float
    moment_minor: float
    shear_major: float = 0.0
    shear_minor: float = 0.0


@dataclass(frozen=True)
class ColumnStrengths:
    """Every strength of one member: they do not depend on the forces."""

    section: ColumnSection
    method: Method
    length_x: float
    length_y: float
    compression: Strength
    tension: Strength
    major: Strength
    minor: Strength
    shear_major: Strength
    shear_minor: Strength
    pc_plastic: float
    """The available axial strength at point C'' of the plastic curve (Commentary I5)."""
    interaction: ColumnInteraction
    coefficients: tuple[float, float] | None
    """``(cp, cm)`` of Table I5.1 for a noncompact or slender filled section."""


def interaction_coefficients(section: ColumnSection) -> tuple[float, float]:
    """``(cp, cm)`` of Table I5.1, with ``csr`` of I5-2."""
    csr = (section.As * section.steel.Fy + section.Asr * section.fyr) / (section.Ac * section.fc)
    if section.kind == "filled round":
        cp = 0.27 / csr**0.4
        cm = max(1.10 / csr**0.08, 1.0) if csr >= 0.5 else min(0.95 / csr**0.32, 1.67)
    else:
        cp = 0.17 / csr**0.4
        cm = max(1.06 / csr**0.11, 1.0) if csr >= 0.5 else min(0.90 / csr**0.36, 1.67)
    return cp, cm


def member_strengths(
    section: ColumnSection,
    method: Method,
    *,
    length_x: float,
    length_y: float,
    interaction: ColumnInteraction = "plastic",
) -> ColumnStrengths:
    """The strengths of a member of effective lengths ``length_x`` and ``length_y``."""
    axial = compression(section, method, length_x=length_x, length_y=length_y)
    pno = squash_strength(section)[0]
    composite = axial.equation.startswith("I2")
    compact = section.encasement is not None or (
        section.axial_class == "compact"
        and _worst((*section.major_elements, *section.minor_elements)) == "compact"
    )
    chosen: ColumnInteraction = interaction
    if not composite or not section.composite_flexure:
        chosen = "h1"
    pc = 0.0
    if chosen == "plastic" and compact:
        # The same slenderness reduction Pn/Pno at point C as at point A.
        pc = _phi(
            axial.nominal / pno * section.c2 * section.fc * section.Ac, PHI_C, OMEGA_C, method
        )
    length = max(length_x, length_y)
    return ColumnStrengths(
        section=section,
        method=method,
        length_x=length_x,
        length_y=length_y,
        compression=axial,
        tension=tension(section, method),
        major=flexure(section, method, major=True),
        minor=flexure(section, method, major=False),
        shear_major=shear(section, method, major=True, length=length),
        shear_minor=shear(section, method, major=False, length=length),
        pc_plastic=pc,
        interaction=chosen,
        coefficients=(
            interaction_coefficients(section) if chosen == "plastic" and not compact else None
        ),
    )


def interaction_ratio(
    strengths: ColumnStrengths, axial: float, bending: float
) -> tuple[float, str]:
    """The I5 ratio and its equation; ``bending`` is ``Mrx/Mcx + Mry/Mcy``, ``axial`` signed."""
    available = strengths.tension if axial >= 0.0 else strengths.compression
    pr, pa = abs(axial), available.available
    if axial < 0.0 and strengths.interaction == "plastic":
        if strengths.coefficients is not None:
            cp, cm = strengths.coefficients
            if pr / pa >= cp:
                return pr / pa + (1.0 - cp) / cm * bending, "I5-1a"
            return (1.0 - cm) / cp * (pr / pa) + bending, "I5-1b"
        if pr < strengths.pc_plastic:
            return bending, "C-I5-1a"
        return (pr - strengths.pc_plastic) / (pa - strengths.pc_plastic) + bending, "C-I5-1b"
    if pr / pa >= 0.2:
        return pr / pa + 8.0 / 9.0 * bending, "H1-1a"
    return pr / (2.0 * pa) + bending, "H1-1b"


def amplifiers(strengths: ColumnStrengths, axial: float) -> tuple[float, float]:
    """``B1`` about each axis (A-8-3) with ``Pe1`` on ``0.8 tau_b (EI)eff = 0.64 (EI)eff``."""
    if axial >= 0.0:
        return 1.0, 1.0
    alpha = 1.0 if strengths.method == "LRFD" else 1.6
    reduced = 0.8 * TAU_B
    out = []
    for major, length in ((True, strengths.length_x), (False, strengths.length_y)):
        if length <= 0.0:
            out.append(1.0)
            continue
        elastic = pe1(reduced * strengths.section.rigidity(major), 1.0, length)
        out.append(b1(-axial, elastic, alpha=alpha))
    return out[0], out[1]


@dataclass
class ColumnCheck:
    """The ratios of one member at one section, and their records."""

    ratios: dict[str, float] = field(default_factory=dict)
    checks: list[LimitStateCheck] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        return max(self.ratios.values(), default=0.0)


def check_column(
    strengths: ColumnStrengths,
    demand: ColumnDemand,
    *,
    p_delta: bool = False,
    records: bool = True,
) -> ColumnCheck:
    """Compare ``demand`` with ``strengths``; ``p_delta`` amplifies the moments by ``B1``."""
    out = ColumnCheck()
    mrx, mry = abs(demand.moment_major), abs(demand.moment_minor)
    if p_delta and demand.axial < 0.0:
        b_x, b_y = amplifiers(strengths, demand.axial)
        mrx, mry = mrx * b_x if mrx else 0.0, mry * b_y if mry else 0.0
        if records:
            out.notes.append(
                f"P-delta (C2.1b): B1 = {_fmt(b_x)} major, {_fmt(b_y)} minor, Pe1 on 0.64 (EI)eff."
            )
    tensile = demand.axial >= 0.0
    axial = strengths.tension if tensile else strengths.compression
    parts = (
        ("Tension" if tensile else "Compression", axial, abs(demand.axial)),
        ("Major flexure", strengths.major, mrx),
        ("Minor flexure", strengths.minor, mry),
        ("Major shear", strengths.shear_major, abs(demand.shear_major)),
        ("Minor shear", strengths.shear_minor, abs(demand.shear_minor)),
    )
    for name, strength, required in parts:
        ratio = required / strength.available if required else 0.0
        out.ratios[name] = ratio
        if records:
            last = CalcStep(
                "Available strength",
                "phi Rn (LRFD) / Rn / Omega (ASD)",
                _fmt(strength.available),
                strength.available,
            )
            out.checks.append(
                LimitStateCheck(
                    name,
                    strength.equation,
                    required,
                    strength.available,
                    ratio,
                    (*strength.steps, last),
                    strength.notes,
                )
            )
    bending = mrx / strengths.major.available + mry / strengths.minor.available
    value, equation = interaction_ratio(strengths, demand.axial, bending)
    out.ratios["Interaction"] = value
    if records:
        steps = [
            CalcStep("Axial ratio", "Pr / Pc", "", abs(demand.axial) / axial.available),
            CalcStep("Bending ratio", "Mrx / Mcx + Mry / Mcy", "", bending),
        ]
        if equation.startswith("C-I5"):
            steps.append(CalcStep("PC", "Point C of the plastic curve", "", strengths.pc_plastic))
        if strengths.coefficients is not None and equation.startswith("I5"):
            steps.append(CalcStep("cp", "Table I5.1", "", strengths.coefficients[0]))
            steps.append(CalcStep("cm", "Table I5.1", "", strengths.coefficients[1]))
        out.checks.append(LimitStateCheck("Interaction", equation, value, 1.0, value, tuple(steps)))
    return out


def demand_ratios(
    strengths: ColumnStrengths,
    axial: np.ndarray,
    moment_major: np.ndarray,
    moment_minor: np.ndarray,
    shear_major: np.ndarray,
    shear_minor: np.ndarray,
    *,
    p_delta: bool = False,
) -> np.ndarray:
    """The governing ratio of :func:`check_column` at every section, as arrays.

    For the many sections of a check: the governing one is then done again by
    :func:`check_column` with its records.
    """
    s = strengths
    push = axial < 0.0
    pr = np.abs(axial)
    mrx, mry = np.abs(moment_major), np.abs(moment_minor)
    if p_delta:
        alpha = 1.0 if s.method == "LRFD" else 1.6
        for major, length, moment in ((True, s.length_x, mrx), (False, s.length_y, mry)):
            if length > 0.0:
                elastic = pe1(0.8 * TAU_B * s.section.rigidity(major), 1.0, length)
                left = 1.0 - alpha * pr / elastic
                with np.errstate(divide="ignore"):
                    factor = np.where(left > 0.0, np.maximum(1.0 / left, 1.0), np.inf)
                moment *= np.where(push & (moment > 0.0), factor, 1.0)
    bending = mrx / s.major.available + mry / s.minor.available
    pa = np.where(push, s.compression.available, s.tension.available)
    share = pr / pa
    value = np.where(share >= 0.2, share + 8.0 / 9.0 * bending, share / 2.0 + bending)
    if s.interaction == "plastic":
        if s.coefficients is not None:
            cp, cm = s.coefficients
            curve = np.where(
                share >= cp,
                share + (1.0 - cp) / cm * bending,
                (1.0 - cm) / cp * share + bending,
            )
        else:
            pc = s.pc_plastic
            curve = bending + np.maximum(pr - pc, 0.0) / (s.compression.available - pc)
        value = np.where(push, curve, value)
    shear_x = np.abs(shear_major) / s.shear_major.available
    shear_y = np.abs(shear_minor) / s.shear_minor.available
    out = np.maximum.reduce([value, share, mrx / s.major.available])
    return np.asarray(np.maximum.reduce([out, mry / s.minor.available, shear_x, shear_y]))


__all__ = [
    "TAU_B",
    "ColumnCheck",
    "ColumnDemand",
    "ColumnSection",
    "ColumnStrengths",
    "PlateBox",
    "Profile",
    "Requirement",
    "Slenderness",
    "amplifiers",
    "check_column",
    "column_section",
    "compression",
    "demand_ratios",
    "flexure",
    "interaction_coefficients",
    "interaction_ratio",
    "member_strengths",
    "plate_box",
    "requirements",
    "shear",
    "squash_strength",
    "tension",
]
