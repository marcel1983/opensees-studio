"""Load transfer in composite columns: AISC 360-22 Section I6, and the studs of I8.3.

A joint pushes its force into the steel, the concrete or both; inside the member they
share it in proportion to their strengths, so part of it crosses the interface.

* **Force to transfer** ``Vr'`` (I6.2): I6-1 when the steel takes the force, I6-2a or
  I6-2b when the concrete does. When both do, the elastic share of the steel against the
  share it has to end with (Commentary I6.2, Design Examples I.3 and I.8). In tension the
  concrete takes nothing: C-I6-2 when the force arrives at the concrete, else zero.
* **Mechanisms** (I6.3), one of them and never their sum: bond (I6-5), internal plates
  bearing on the concrete (I6-3), or headed studs (I6-4, I8-3).
* **Plate thickness**: the yield line patterns of those two examples. Two cases are ours:
  between flanges closer than twice the plate's width the same 45° lines meet before the
  free edge, and in a round section the ring is the exact plastic solution (Tresca) of an
  annulus held at its outer edge.
* **Studs**: shear, tension and their interaction (I8.3a to I8.3c), the dimensions and
  spacings of I8.1, I8.3 and I8.3e, and in an encased shape the breakout of the side of
  the concrete by ACI 318-19 17.7.2 for a force parallel to the edge, as in Example I.8.

Not covered: channel anchors, tension breakout by ACI 318 Chapter 17 when the studs are
nearer than I8.3b asks, the connection itself (Chapters J and K), base plates, and the
transfer of bending moments, which the Commentary leaves out. No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from opensees_studio.core.design.aisc360 import IShape, Method, Strength
from opensees_studio.core.design.aisc360_shapes import RectHSS, RoundHSS
from opensees_studio.core.design.calc import CalcStep, LimitStateCheck
from opensees_studio.core.design.composite_column import (
    ColumnSection,
    PlateBox,
    Requirement,
    squash_strength,
)
from opensees_studio.core.design.composite_column_model import (
    BearingPlates,
    ColumnStuds,
    LoadedPart,
    LoadTransfer,
)
from opensees_studio.core.number_format import format_number

PHI_BOND, OMEGA_BOND = 0.50, 3.00
PHI_BEARING, OMEGA_BEARING = 0.65, 2.31
PHI_STUD_V, OMEGA_STUD_V = 0.65, 2.31
PHI_STUD_T, OMEGA_STUD_T = 0.75, 2.00
PHI_PLATE, OMEGA_PLATE = 0.90, 1.67
#: ACI 318-19 Table 17.5.3(b), with supplementary reinforcement (the ties); ASD by 1.5/phi.
PHI_BREAKOUT, OMEGA_BREAKOUT = 0.75, 2.00
#: ACI 318-19 17.7.2.5.1: concrete not cracked in service.
UNCRACKED = 1.4

#: Head diameters of AWS D1.1 Type B studs, inches.
_HEADS = {0.5: 1.0, 0.625: 1.25, 0.75: 1.25, 0.875: 1.375, 1.0: 1.625}


def _factor(nominal: float, phi: float, omega: float, method: Method) -> float:
    return phi * nominal if method == "LRFD" else nominal / omega


def _fmt(value: float) -> str:
    return format_number(value)


# ──────────────────────────── I6.2 ────────────────────────────
@dataclass(frozen=True)
class Allocation:
    """The part of the force that crosses the interface."""

    fraction: float
    equation: str
    steps: tuple[CalcStep, ...] = ()


def allocation(section: ColumnSection, applied_to: LoadedPart, *, tension: bool) -> Allocation:
    """``Vr' / Pr`` for a force that arrives at ``applied_to``."""
    fy, area = section.steel.Fy, section.As
    if tension:
        if applied_to != "concrete":
            return Allocation(0.0, "C-I6.2")
        pn = fy * area + section.fyr * section.Asr
        share = fy * area / pn
        return Allocation(
            share, "C-I6-2", (CalcStep("Vr'/Pr", "Fy As / Pn, in tension", "", share),)
        )
    pno, equation, squash = squash_strength(section)
    slender = section.encasement is None and section.axial_class not in ("compact", "noncompact")
    buckled = next((s.value for s in squash if s.label == "Fn"), None)
    stress = buckled if buckled is not None else fy
    share = stress * area / pno
    steps = (CalcStep("Pno", equation, "", pno),)
    name = "Fn" if slender else "Fy"
    if applied_to == "steel":
        value = 1.0 - share
        return Allocation(
            value, "I6-1", (*steps, CalcStep("Vr'/Pr", f"1 - {name} As / Pno", "", value))
        )
    if applied_to == "concrete":
        return Allocation(
            share,
            "I6-2b" if slender else "I6-2a",
            (*steps, CalcStep("Vr'/Pr", f"{name} As / Pno", "", share)),
        )
    elastic = section.steel.E * area / section.axial_rigidity
    value = abs(elastic - share)
    return Allocation(
        value,
        "I6.2c",
        (
            *steps,
            CalcStep("Prs/Pr", "Es As / (Es As + Es Asr + Ec Ac)", "", elastic),
            CalcStep("Vr'/Pr", f"|Prs/Pr - {name} As / Pno|", "", value),
        ),
    )


# ──────────────────────────── I6.3c, I6.4 ────────────────────────────
def smallest_side(section: ColumnSection) -> float:
    """The minimum transverse dimension of I6.4."""
    if section.encasement is not None:
        return min(section.encasement.h, section.encasement.b)
    if isinstance(section.shape, RoundHSS):
        return section.shape.D
    assert isinstance(section.shape, RectHSS)
    return min(section.shape.H, section.shape.B)


def introduction_length(section: ColumnSection, transfer: LoadTransfer, *, through: bool) -> float:
    """The load introduction length (I6.4): the connection and twice the least side beyond.

    ``through``: the composite column goes on at the other side of the joint. A load on the
    concrete of a filled member only spreads the way it goes (I6.4b).
    """
    one_way = section.encasement is None and transfer.applied_to == "concrete"
    sides = 2 if through and not one_way else 1
    return transfer.connection_depth + 2.0 * sides * smallest_side(section)


def bond_perimeter(section: ColumnSection) -> float:
    """``pb``: the inside perimeter of the steel."""
    shape = section.shape
    if isinstance(shape, RoundHSS):
        return math.pi * (shape.D - 2.0 * shape.t)
    assert isinstance(shape, RectHSS)
    straight = 2.0 * (shape.H + shape.B - 4.0 * shape.t)
    if isinstance(shape, PlateBox):
        return straight
    return straight - (8.0 - 2.0 * math.pi) * shape.t  # inside corners of radius t


def bond_strength(section: ColumnSection, length: float, method: Method) -> Strength:
    """I6-5 over the whole perimeter, against the sum of the forces of every side."""
    shape, inch, ksi = section.shape, section.inch, section.ksi
    if isinstance(shape, RoundHSS):
        stress = min(30.0 * (shape.t / inch) / (shape.D / inch) ** 2, 0.2) * ksi
        formula = "30 t/D² ≤ 0.2 ksi"
    else:
        assert isinstance(shape, RectHSS)
        side = max(shape.H, shape.B)
        stress = min(12.0 * (shape.t / inch) / (side / inch) ** 2, 0.1) * ksi
        formula = "12 t/H² ≤ 0.1 ksi"
    perimeter = bond_perimeter(section)
    nominal = perimeter * length * stress
    return Strength(
        nominal,
        _factor(nominal, PHI_BOND, OMEGA_BOND, method),
        "I6-5",
        (),
        (
            CalcStep("pb", "Inside perimeter", "", perimeter),
            CalcStep("Lin", "Load introduction length (I6.4)", "", length),
            CalcStep("Fin", formula, "", stress),
            CalcStep("Rn", "pb Lin Fin", "", nominal),
        ),
    )


# ──────────────────────────── I6.3a ────────────────────────────
def _inside(section: ColumnSection) -> tuple[float, float]:
    """Clear depth and width inside a filled section."""
    shape = section.shape
    if isinstance(shape, RoundHSS):
        return shape.D - 2.0 * shape.t, shape.D - 2.0 * shape.t
    assert isinstance(shape, RectHSS)
    return shape.H - 2.0 * shape.t, shape.B - 2.0 * shape.t


def _panel(section: ColumnSection) -> tuple[float, float]:
    """Width and height of the space each side of the web of an I-shape."""
    shape = section.shape
    assert isinstance(shape, IShape)
    return (shape.bf - shape.tw) / 2.0, shape.d - 2.0 * shape.tf


def bearing_area(section: ColumnSection, plates: BearingPlates) -> float:
    """``A1`` of all the plates.

    Raises:
        ValueError: plates that close the section, or that have no area.
    """
    if section.encasement is not None:
        a, b = _panel(section)
        one = 2.0 * (a * b - plates.clip**2)
    else:
        hi, bi = _inside(section)
        p = plates.projection
        if p <= 0.0 or 2.0 * p >= min(hi, bi):
            raise ValueError("The plate's projection has to leave an opening for the concrete.")
        if isinstance(section.shape, RoundHSS):
            one = section.Ac - math.pi * (hi - 2.0 * p) ** 2 / 4.0
        else:
            one = section.Ac - (bi - 2.0 * p) * (hi - 2.0 * p)
    if one <= 0.0:
        raise ValueError("The bearing plates have no area.")
    return plates.sets * one


def bearing_strength(section: ColumnSection, plates: BearingPlates, method: Method) -> Strength:
    """I6-3."""
    area = bearing_area(section, plates)
    nominal = 1.7 * section.fc * area
    return Strength(
        nominal,
        _factor(nominal, PHI_BEARING, OMEGA_BEARING, method),
        "I6-3",
        (),
        (
            CalcStep("A1", "Area of the plates on the concrete", f"x {plates.sets}", area),
            CalcStep("Rn", "1.7 f'c A1", "", nominal),
        ),
    )


def _panel_moment(a: float, b: float, fixed: bool) -> float:
    """``m/w`` of a plate held on the web (``b``) and both flanges, free at its outer edge.

    45° yield lines from the web's corners. ``fixed``: the plate also yields along the
    flanges, being the thinner; it always does along the web.
    """
    flange = 6.0 if fixed else 4.0
    if b >= 2.0 * a:
        return a**2 * (3.0 * b - 2.0 * a) / (6.0 * (flange * a + b))
    return b**2 * (6.0 * a - b) / (12.0 * ((8.0 if fixed else 4.0) * a + 4.0 * b))


def plate_thickness(
    section: ColumnSection, plates: BearingPlates, force: float, method: Method
) -> float:
    """The least thickness of the plates for ``force`` over all of them."""
    pressure = force / bearing_area(section, plates)
    strength = _factor(plates.fy, PHI_PLATE, OMEGA_PLATE, method)

    def needed(moment: float) -> float:
        return math.sqrt(4.0 * moment * pressure / strength)

    if section.encasement is not None:
        shape = section.shape
        assert isinstance(shape, IShape)
        a, b = _panel(section)
        thin = needed(_panel_moment(a, b, True))
        # Fixed at the flanges only while the plate is the thinner of the two.
        if plates.thickness < shape.tf and thin < shape.tf:
            return thin
        return needed(_panel_moment(a, b, False))
    hi, bi = _inside(section)
    p = plates.projection
    if isinstance(section.shape, RoundHSS):
        outer = hi / 2.0
        inner = outer - p
        load = (outer**3 - inner**3) / 6.0 - inner**2 * p / 2.0
        return needed(load / p)
    return needed((p * (bi + hi) - 8.0 * p**2 / 3.0) / 8.0)


# ──────────────────────────── I8.3 ────────────────────────────
def head_diameter(diameter: float, inch: float) -> float:
    """Of an AWS Type B stud; 1.6 diameters for a size the standard does not have."""
    for size, head in _HEADS.items():
        if math.isclose(diameter, size * inch, rel_tol=0.02):
            return head * inch
    return 1.6 * diameter


def stud_shear(diameter: float, fu: float, method: Method) -> Strength:
    """I8-3, the steel of one stud."""
    nominal = fu * math.pi * diameter**2 / 4.0
    return Strength(nominal, _factor(nominal, PHI_STUD_V, OMEGA_STUD_V, method), "I8-3")


def stud_tension(diameter: float, fu: float, method: Method) -> Strength:
    """I8-4, the steel of one stud."""
    nominal = fu * math.pi * diameter**2 / 4.0
    return Strength(nominal, _factor(nominal, PHI_STUD_T, OMEGA_STUD_T, method), "I8-4")


def stud_interaction(shear: float, tension: float) -> float:
    """I8-5 from the ratios of shear and of tension to their available strengths."""
    return float(shear ** (5.0 / 3.0) + tension ** (5.0 / 3.0))


def side_breakout(section: ColumnSection, studs: ColumnStuds, method: Method) -> Strength:
    """Breakout of both sides of the concrete, for a force parallel to them.

    ACI 318-19 17.7.2.1(c) with the breakout area of the whole group (Fig. I.8-5 of the
    Design Examples), uncracked concrete and the ties as supplementary reinforcement.
    """
    enc, inch, ksi = section.encasement, section.inch, section.ksi
    assert enc is not None and isinstance(section.shape, IShape)
    ca1 = (enc.b - (studs.per_face - 1) * studs.gage) / 2.0 / inch
    if ca1 <= 0.0:
        return Strength(0.0, 0.0, "ACI 318 17.7.2.1")
    along = 3.0 * ca1 + (studs.rows - 1) * studs.spacing / inch
    across = min(enc.h, section.shape.d + 3.0 * ca1 * inch) / inch
    basic_area = 4.5 * ca1**2
    area = min(along * across, studs.faces * studs.rows * basic_area)
    fc = section.fc / ksi * 1000.0
    lam = 0.75 if section.lightweight else 1.0
    da = studs.diameter / inch
    head = 0.375 if da <= 0.8 else 0.5
    le = min(max(studs.length / inch - head, 0.0), 8.0 * da)
    basic = min(
        8.0 * (le / da) ** 0.2 * math.sqrt(da) * lam * math.sqrt(fc) * ca1**1.5,
        9.0 * lam * math.sqrt(fc) * ca1**1.5,
    )
    force = ksi * inch**2
    one = 2.0 * area / basic_area * UNCRACKED * basic / 1000.0 * force
    nominal = 2.0 * one
    return Strength(
        nominal,
        _factor(nominal, PHI_BREAKOUT, OMEGA_BREAKOUT, method),
        "ACI 318 17.7.2.1",
        (),
        (
            CalcStep("ca1", "Stud to the side of the concrete", "", ca1 * inch),
            CalcStep("AVc", "Breakout area of each side", "", area * inch**2),
            CalcStep("Vb", "ACI 318 17.7.2.2", "", basic / 1000.0 * force),
            CalcStep("Vcbg", "2 sides x 2 AVc/(4.5 ca1²) 1.4 Vb", "", nominal),
        ),
    )


def _stud_requirements(
    section: ColumnSection, studs: ColumnStuds, length: float
) -> list[Requirement]:
    """I6.4, I8.1, I8.3 and I8.3e."""
    inch, d = section.inch, studs.diameter
    shape = section.shape
    out: list[Requirement] = []

    def at_least(name: str, value: float, limit: float) -> None:
        out.append(Requirement(name, value >= limit * (1 - 1e-9), f"{_fmt(value)} ≥ {_fmt(limit)}"))

    def at_most(name: str, value: float, limit: float) -> None:
        out.append(Requirement(name, value <= limit * (1 + 1e-9), f"{_fmt(value)} ≤ {_fmt(limit)}"))

    base = shape.tf if isinstance(shape, IShape) else shape.t
    at_most("I8.1 stud diameter", d, 0.75 * inch)
    at_most("I8.1 stud diameter, 2.5 times the base metal", d, 2.5 * base)
    pulled = studs.tension > 0.0
    shortest = {(False, False): 5.0, (False, True): 8.0, (True, False): 7.0, (True, True): 10.0}
    least = shortest[(section.lightweight, pulled)]
    at_least("I8.3 stud length over its diameter", studs.length / d, least)
    pitches = [studs.gage] if studs.per_face > 1 else []
    pitches += [studs.spacing] if studs.rows > 1 else []
    if pitches:
        at_least("I8.3e(b) stud spacing", min(pitches), 4.0 * d)
        at_most("I8.3e(c) stud spacing", max(pitches), 32.0 * d)
    at_most(
        "I6.4 studs within the load introduction length", (studs.rows - 1) * studs.spacing, length
    )
    head = head_diameter(d, inch)
    row = (studs.per_face - 1) * studs.gage + head
    enc = section.encasement
    if enc is not None:
        assert isinstance(shape, IShape)
        at_most("The row of studs fits on the flange", row - head + d, shape.bf)
        cover = 1.5 * inch
        at_least("I8.3e(a) cover of the heads", (enc.h - shape.d) / 2.0 - studs.length, cover)
        at_least("I8.3e(a) cover at the sides", (enc.b - row) / 2.0, cover)
        edge = (enc.b - row + head) / 2.0
    else:
        least_side = min(_inside(section))
        reach = 2.0 * studs.length if studs.faces > 1 else studs.length
        at_most("The studs fit inside the section", max(reach, row), least_side)
        edge = math.inf  # the steel wall holds the concrete
    if pulled:
        head_ratio = head / d
        at_least("I8.3 head diameter over the shank's", head_ratio, 1.6)
        if math.isfinite(edge):
            at_least("I8.3b distance from a stud to the edge", edge, 1.5 * studs.length)
        if pitches:
            at_least("I8.3b stud spacing in tension", min(pitches), 3.0 * studs.length)
        if section.lightweight:
            out.append(
                Requirement("I8.3 shear with tension in lightweight concrete", False, "ACI 318-17")
            )
    return out


# ──────────────────────────── the check ────────────────────────────
@dataclass(frozen=True)
class TransferCheck:
    """Section I6 at one joint, for one force."""

    force: float
    """``Vr'``."""
    allocation: Allocation
    length: float
    """Load introduction length."""
    checks: tuple[LimitStateCheck, ...]
    requirements: tuple[Requirement, ...]
    studs_needed: int | None = None
    """Studs that ``Vr'`` asks for, in full rows, without tension on them."""
    thickness_needed: float | None = None

    @property
    def ratio(self) -> float:
        return max((c.ratio for c in self.checks), default=0.0)

    @property
    def met(self) -> bool:
        return all(r.met for r in self.requirements)


def _limit_state(name: str, demand: float, strength: Strength) -> LimitStateCheck:
    capacity = strength.available
    ratio = demand / capacity if capacity > 0.0 else (math.inf if demand > 0.0 else 0.0)
    return LimitStateCheck(
        name, strength.equation, demand, capacity, ratio, strength.steps, strength.notes
    )


def _check_studs(
    section: ColumnSection, studs: ColumnStuds, force: float, method: Method
) -> tuple[list[LimitStateCheck], int]:
    one = stud_shear(studs.diameter, studs.fu, method)
    each = force / studs.count
    group = Strength(
        one.nominal * studs.count,
        one.available * studs.count,
        "I6-4, I8-3",
        (),
        (
            CalcStep("Qcv", "One stud, Fu Asa with phi or Omega", "", one.available),
            CalcStep("n", "Studs in the load introduction length", "", studs.count),
        ),
    )
    checks = [_limit_state("Shear of the studs", force, group)]
    if studs.tension > 0.0:
        pull = stud_tension(studs.diameter, studs.fu, method)
        checks.append(_limit_state("Tension of each stud", studs.tension, pull))
        both = stud_interaction(each / one.available, studs.tension / pull.available)
        checks.append(LimitStateCheck("Shear and tension of each stud", "I8-5", both, 1.0, both))
    if section.encasement is not None:
        breakout = side_breakout(section, studs, method)
        checks.append(_limit_state("Breakout of the side of the concrete", force, breakout))
    row = studs.faces * studs.per_face
    needed = row * max(math.ceil(force / one.available / row - 1e-9), 1)
    return checks, needed


def check_transfer(
    section: ColumnSection,
    transfer: LoadTransfer,
    method: Method,
    *,
    force: float,
    tension: bool = False,
    through: bool = False,
) -> TransferCheck:
    """Whether the mechanism of ``transfer`` takes what ``force`` sends across the interface.

    Raises:
        ValueError: plates that do not fit in the section.
    """
    share = allocation(section, transfer.applied_to, tension=tension)
    crossing = share.fraction * abs(force)
    length = introduction_length(section, transfer, through=through)
    out: list[Requirement] = []
    slender = section.encasement is None and section.axial_class not in ("compact", "noncompact")
    if slender and transfer.applied_to == "steel" and not tension:
        out.append(Requirement("I6.2a slender wall loaded directly", False, "I6.2b, I6.2c"))
    checks: list[LimitStateCheck] = []
    studs_needed: int | None = None
    thickness: float | None = None
    if transfer.mechanism == "bond":
        checks.append(_limit_state("Direct bond", crossing, bond_strength(section, length, method)))
        if slender:
            out.append(Requirement("I6.3 bond in a slender section", False, "I6.3a, I6.3b"))
        if tension and crossing > 0.0:
            out.append(Requirement("I6.3 bond where a slip is not held", False, "I6.3a, I6.3b"))
    elif transfer.mechanism == "bearing":
        plates = transfer.plates
        assert plates is not None
        checks.append(
            _limit_state(
                "Bearing on the concrete", crossing, bearing_strength(section, plates, method)
            )
        )
        thickness = plate_thickness(section, plates, crossing, method)
        checks.append(
            LimitStateCheck(
                "Thickness of the bearing plates",
                "Yield lines",
                thickness,
                plates.thickness,
                thickness / plates.thickness,
            )
        )
        if plates.sets > 1:
            depth = section.shape.d if isinstance(section.shape, IShape) else max(_inside(section))
            span = (plates.sets - 1) * depth
            out.append(
                Requirement(
                    "I6.4 plates within the load introduction length, a depth apart",
                    span <= length * (1 + 1e-9),
                    f"{_fmt(span)} ≤ {_fmt(length)}",
                )
            )
    else:
        studs = transfer.studs
        assert studs is not None
        found, studs_needed = _check_studs(section, studs, crossing, method)
        checks += found
        out += _stud_requirements(section, studs, length)
    return TransferCheck(
        crossing, share, length, tuple(checks), tuple(out), studs_needed, thickness
    )


__all__ = [
    "Allocation",
    "TransferCheck",
    "allocation",
    "bearing_area",
    "bearing_strength",
    "bond_perimeter",
    "bond_strength",
    "check_transfer",
    "head_diameter",
    "introduction_length",
    "plate_thickness",
    "side_breakout",
    "smallest_side",
    "stud_interaction",
    "stud_shear",
    "stud_tension",
]
