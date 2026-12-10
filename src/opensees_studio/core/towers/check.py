"""TIA-222-H chapter 4 check of the members of a lattice tower.

Each member is checked axially, as the tower's members are designed: a leg with
``K = 1`` (``KL/r = L/r``, table 4-3), a diagonal or a horizontal with the
effective slenderness of tables 4-4 (angles) and 4-5 (round members), from
:func:`opensees_studio.core.design.tia222.bracing_klr`. ``L`` is the member's
own length, joint to joint: the half of an X diagonal is a member of its own,
and that is the ``L`` table 4-4 takes for it. ``r`` is the least radius of
gyration (``rz`` of a single angle). Compression is ``φc Pn``
(:func:`~opensees_studio.core.design.tia222.compression_strength`), tension
``φt Pn = 0.9 Fy Ag`` of the gross section, and ``KL/r`` is compared with the
recommended limit of 4.4.2.

Not checked here: the net section of bolted ends (4.6), bending of the legs
(4.8), the out-of-plane length of an X whose crossing does not brace it (table
4-6) and the bracing strength a panel point must give the leg (4.4.1).

Units are the project's: the strengths come out in its forces because the
formulas are dimensionally consistent. Pure: no Qt, no OpenSees.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from opensees_studio.core.design import tia222
from opensees_studio.core.number_format import format_number

#: Member roles, keyed by the start of a group's name (the tower wizard's groups).
ROLE_PREFIXES: dict[str, str] = {
    "Legs": "leg",
    "Diagonals": "diagonal",
    "Horizontals": "horizontal",
}


class TowerCheckError(ValueError):
    """A member cannot be checked (no shape, an unequal angle, no length)."""


@dataclass(frozen=True)
class MemberShape:
    """What chapter 4 needs of a member's cross-section."""

    kind: tia222.MemberKind
    size: float
    """Angle leg ``b``, tube or bar diameter."""
    thickness: float
    """Angle or wall thickness; 0 for a solid bar."""
    area: float
    r_min: float

    @property
    def ratio(self) -> float:
        return tia222.local_ratio(self.kind, self.size, self.thickness or 1.0)


def equal_angle_rz(b: float, t: float) -> float:
    """Least radius of gyration (about the minor principal axis) of an equal-leg angle."""
    area, c, inertia = tia222.equal_angle_properties(b, t)
    horizontal = b * t * (b / 2.0 - c) * (t / 2.0 - c)
    vertical = (b - t) * t * (t / 2.0 - c) * ((b + t) / 2.0 - c)
    return math.sqrt((inertia - abs(horizontal + vertical)) / area)


def member_shape(section: Any) -> MemberShape:
    """The chapter 4 shape of an AISC angle, pipe or solid round section."""
    shape = getattr(section, "shape", None)
    kind = getattr(shape, "kind", None)
    name = getattr(section, "name", "") or f"#{getattr(section, 'id', '?')}"
    area = float(section.A)
    if kind == "angle":
        b, d, t = float(shape.b), float(shape.d), float(shape.t)  # type: ignore[union-attr]
        if not math.isclose(b, d, rel_tol=1e-6):
            raise TowerCheckError(f"Section {name}: chapter 4 here takes equal-leg angles only.")
        return MemberShape("angle", b, t, area, equal_angle_rz(b, t))
    if kind == "pipe":
        od, t = float(shape.od), float(shape.t)  # type: ignore[union-attr]
        di = od - 2.0 * t
        return MemberShape("tube", od, t, area, math.sqrt(od**2 + di**2) / 4.0)
    if kind == "circ" and float(getattr(shape, "r_inner", 1.0)) == 0.0:
        d = 2.0 * float(shape.r_outer)  # type: ignore[union-attr]
        return MemberShape("solid_round", d, 0.0, area, d / 4.0)
    raise TowerCheckError(
        f"Section {name} is not an angle, a pipe or a solid round bar: chapter 4 does not check it."
    )


@dataclass(frozen=True)
class MemberDemand:
    """The largest axial forces of a member over the combinations (both positive)."""

    compression: float = 0.0
    compression_by: str = ""
    tension: float = 0.0
    tension_by: str = ""


@dataclass(frozen=True)
class MemberCheck:
    element_id: int
    role: str
    section: str
    length: float
    klr: float
    limit: float
    compression: float
    compression_strength: float
    tension: float
    tension_strength: float
    governing: str
    """The combination that gives the larger ratio."""

    @property
    def compression_ratio(self) -> float:
        return self.compression / self.compression_strength

    @property
    def tension_ratio(self) -> float:
        return self.tension / self.tension_strength

    @property
    def ratio(self) -> float:
        return max(self.compression_ratio, self.tension_ratio)

    @property
    def slender(self) -> bool:
        return self.klr > self.limit + 1e-9

    @property
    def ok(self) -> bool:
        return self.ratio <= 1.0 + 1e-9 and not self.slender


def check_member(
    element_id: int,
    role: str,
    section_name: str,
    shape: MemberShape,
    length: float,
    fy: float,
    e: float,
    demand: MemberDemand,
    *,
    in_x: bool = False,
    multi_bolt: bool = False,
) -> MemberCheck:
    """Chapter 4 check of one member of ``role`` (``leg``, ``diagonal`` or ``horizontal``)."""
    if length <= 0.0:
        raise TowerCheckError(f"Member {element_id} has no length.")
    l_over_r = length / shape.r_min
    if role == "leg":
        klr = l_over_r
    else:
        klr = tia222.bracing_klr(shape.kind, l_over_r, in_x=in_x, multi_bolt=multi_bolt)
    phi_pn = tia222.compression_strength(shape.kind, shape.area, fy, klr, e, ratio=shape.ratio)
    phi_tn = tia222.tension_strength(shape.area, fy)
    compressed = demand.compression > 0.0
    limit = tia222.slenderness_limit(
        "leg" if role == "leg" else "brace", tension=not compressed and demand.tension > 0.0
    )
    governing = (
        demand.compression_by
        if demand.compression / phi_pn >= demand.tension / phi_tn
        else demand.tension_by
    )
    return MemberCheck(
        element_id=element_id,
        role=role,
        section=section_name,
        length=length,
        klr=klr,
        limit=limit,
        compression=demand.compression,
        compression_strength=phi_pn,
        tension=demand.tension,
        tension_strength=phi_tn,
        governing=governing,
    )


@dataclass
class TowerCheckReport:
    members: list[MemberCheck]
    notes: list[str]

    @property
    def failing(self) -> list[MemberCheck]:
        return [m for m in self.members if not m.ok]

    @property
    def max_ratio(self) -> float:
        return max((m.ratio for m in self.members), default=0.0)

    def summary(self) -> str:
        if not self.members:
            return "no tower member checked"
        return (
            f"{len(self.members)} members, {len(self.failing)} failing, "
            f"largest ratio {format_number(self.max_ratio)}"
        )
