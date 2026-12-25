"""The hinges of ACI 369.1-22 put in the model (Assign → Frame → Concrete Hinges).

:func:`plan_hinges` turns the concrete beams and columns into ``beamWithHinges``
members whose ends follow the generalized curve of Fig. 3.1.2.2.3(a):

- **A to B**: the effective stiffness of Table 3.1.2.2.4 over the gross section, in
  the whole member, up to ``My``, the strength without φ at the gravity axial force;
- **B to C**: up to ``hardening`` times ``My`` at a plastic rotation ``a``;
- **C to E**: a straight line down to ``c My`` at a plastic rotation ``b``, which
  3.1.2.2.6 permits where point D is not known; the residual stays from there on.

The strengths, ``a``, ``b`` and ``c`` are those of :mod:`services.concrete_hinges`, for each
sense of bending, so the acceptance check at δt reads the rotations the hinge had.
Where the shear strength is under the shear at yielding, ``My`` is lowered to the moment
that brings the shear strength out.

A hinge is a moment-curvature law ``φ = M / EI + θp / Lp`` in the end section of an element
integrated with HingeRadau, whose weight there is ``Lp``: the plastic rotation is
``Lp`` times the plastic curvature for any ``Lp``, and the elastic member stays exact.
The axial force and the two axes of a column do not interact. No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from opensees_studio.core import (
    AggregatorDOF,
    BeamWithHingesElement,
    ElasticBeamColumn,
    ElasticSection,
    ElasticUniaxial,
    FiberSection,
    ForceBeamColumn,
    HystereticMaterial,
    SectionAggregator,
)
from opensees_studio.core.design import aci369
from opensees_studio.core.design.nsp_model import ConcreteHingeSettings
from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
from opensees_studio.core.labels import element_label
from opensees_studio.core.number_format import format_number
from opensees_studio.core.self_weight import section_weight_per_length
from opensees_studio.core.units import UnitSystem, stress_scale
from opensees_studio.services.concrete_hinges import (
    Axis,
    Bending,
    ConcreteHingeState,
    HingeMember,
    gross_inertia,
)
from opensees_studio.services.rc_frame_geometry import RcFrame, RcMember, rc_frame

#: The materials and sections made here carry this name, so a new run replaces them.
PREFIX = "ACI 369.1 hinge"
#: ``MC / My``. The code asks for the strain hardening and gives no value.
HARDENING = 1.10
#: ``c = 0`` leaves this part of My, so the solver keeps a stiffness.
MIN_RESIDUAL = 0.01
#: Least plastic rotation between two points of the curve, rad.
MIN_ROTATION = 1.0e-4

ELASTIC = "Elastic: ρt under 0.0005"
CONTINUES = "Elastic: the member goes on"
BY_SHEAR = "Limited by shear"
NO_RESULTS = "No forces in the gravity case"
CROSSED = "Joints along it: divide it first"
TENSION_ONLY = "Tension only"
STEEL = "Designed as a steel shape"


@dataclass(frozen=True)
class Backbone:
    """One end about one axis for one sense of bending."""

    strength: float
    limits: Any

    def curve(self, stiffness: float, hinge: float, hardening: float) -> list[tuple[float, float]]:
        """The points B, C and E as ``(moment, curvature)``."""
        my, a, b = self.strength, max(self.limits.a, MIN_ROTATION), self.limits.b
        peak, residual = hardening * my, max(self.limits.c, MIN_RESIDUAL) * my
        return [
            (my, my / stiffness),
            (peak, peak / stiffness + a / hinge),
            (residual, peak / stiffness + max(b, a + MIN_ROTATION) / hinge),
        ]


@dataclass(frozen=True)
class HingeRow:
    """One end of one member about one axis, as the dialog lists it."""

    element_id: int
    label: str
    end: str
    kind: str
    axis: Axis
    axial: float
    factor: float
    positive: Backbone | None = None
    negative: Backbone | None = None
    note: str = ""


@dataclass
class HingePlan:
    """What the model becomes: whole lists, to swap in one undo step."""

    materials: list[Any]
    sections: list[Any]
    elements: list[Any]
    rows: list[HingeRow] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    """Label → why the member keeps its element."""
    changed: int = 0


def hinged_ids(project: Any) -> set[int]:
    """The members that carry generated hinges."""
    return {
        e.id
        for e in project.elements
        if isinstance(e, BeamWithHingesElement) and e.section_id is not None
    }


def _gravity(forces: Any) -> np.ndarray | None:
    """The end forces of the gravity load: the first step of a pushover, the last of a static."""
    if forces is None:
        return None
    values = np.atleast_2d(np.asarray(forces, dtype=float))
    return values if len(values) and values.shape[1] in (6, 12) else None


def _continues(project: Any, frame: RcFrame, member: RcMember, node: int) -> bool:
    """The member is one piece of a longer one, with nothing at ``node`` to make a hinge there."""
    joint = frame.joints.get(node)
    if joint is None or any(project.node(node).restraint[:3]):
        return False
    beams = [b for ids in joint.beams.values() for b in ids]
    columns = joint.below + joint.above
    if member.kind == "column":
        return len(columns) > 1 and not beams
    others = [b for b in beams if b != member.element.id]
    return not columns and any(
        abs(float(frame.members[b].axis @ member.axis)) > 0.999 for b in others
    )


def _crossed(project: Any, member: RcMember) -> bool:
    """A joint of the model lies on the member between its ends."""
    points = np.asarray([n.coords for n in project.nodes], dtype=float)
    start = np.asarray(project.node(member.element.nodes[0]).coords, dtype=float)
    along = (points - start) @ member.axis
    off = np.linalg.norm(points - start - np.outer(along, member.axis), axis=1)
    near = 1.0e-4 * member.length
    return bool(np.any((off < near) & (along > near) & (along < member.length - near)))


def _torsion(section: Any, ec: float, iz: float, iy: float, area: float) -> float:
    """Gross J: of the elastic section, of the fibre section's GJ, or Saint-Venant's estimate."""
    if isinstance(section, ElasticSection) and section.J:
        return float(section.J)
    if isinstance(section, FiberSection) and section.GJ:
        return float(section.GJ) / (0.4 * ec)
    return float(area**4 / (40.0 * (iz + iy)))


class _Builder:
    """New materials and sections, one for each different law."""

    def __init__(self, project: Any, dropped_sections: set[int], dropped_materials: set[int]):
        self.materials = [m for m in project.materials if m.id not in dropped_materials]
        self.sections = [s for s in project.sections if s.id not in dropped_sections]
        self._material = max((m.id for m in project.materials), default=0)
        self._section = max((s.id for s in project.sections), default=0)
        self._known: dict[tuple[Any, ...], int] = {}

    def elastic(self, stiffness: float, what: str) -> int:
        key = ("E", what, float(f"{stiffness:.12g}"))
        if key not in self._known:
            self._material += 1
            self._known[key] = self._material
            name = f"{PREFIX} {what} {self._material}"
            self.materials.append(ElasticUniaxial(id=self._material, name=name, E=key[2]))
        return self._known[key]

    def law(self, up: list[tuple[float, float]], down: list[tuple[float, float]]) -> int:
        points = [float(f"{v:.12g}") for pair in up for v in pair]
        points += [float(f"{-v:.12g}") for pair in down for v in pair]
        key = ("M", *points)
        if key not in self._known:
            self._material += 1
            self._known[key] = self._material
            names = [f"{v}{k}{side}" for side in "pn" for k in (1, 2, 3) for v in "se"]
            envelope: dict[str, Any] = dict(zip(names, points, strict=True))
            self.materials.append(
                HystereticMaterial(
                    id=self._material,
                    name=f"{PREFIX} M {self._material}",
                    **envelope,
                )
            )
        return self._known[key]

    def section(self, pairs: list[tuple[str, int]]) -> int:
        key = ("S", *pairs)
        if key not in self._known:
            self._section += 1
            self._known[key] = self._section
            self.sections.append(
                SectionAggregator(
                    id=self._section,
                    name=f"{PREFIX} {self._section}",
                    pairings=[AggregatorDOF(material_id=m, dof=d) for d, m in pairs],  # type: ignore[arg-type]
                )
            )
        return self._known[key]


def _own_parts(project: Any, replaced: set[int]) -> tuple[set[int], set[int]]:
    """The generated sections and materials nothing but the ``replaced`` members uses."""
    kept: set[int] = set()
    for element in project.elements:
        if element.id in replaced or not isinstance(element, BeamWithHingesElement):
            continue
        kept |= {element.section_i_id, element.section_j_id}
    own = [
        s
        for s in project.sections
        if isinstance(s, SectionAggregator) and (s.name or "").startswith(PREFIX)
    ]
    used = {p.material_id for s in own if s.id in kept for p in s.pairings}
    sections = {s.id for s in own if s.id not in kept}
    materials = {
        m.id for m in project.materials if (m.name or "").startswith(PREFIX) and m.id not in used
    }
    return sections, materials


def _backbones(
    model: HingeMember, axis: Axis, gravity: float, shear: float
) -> tuple[dict[float, list[tuple[Backbone, ConcreteHingeState]]], bool]:
    """Sense of end i → the two ends at yield, and whether shear lowers the strength.

    The ends bend in double curvature: end j has the opposite sense.
    """
    column = model.member.kind == "column"
    used = max(gravity, 0.0) if column else 0.0
    out: dict[float, list[tuple[Backbone, ConcreteHingeState]]] = {}
    limited = False
    for sense in (1.0, -1.0):
        moments = (
            sense * model.strength(0, axis, used, sense),
            -sense * model.strength(1, axis, used, -sense),
        )
        sway = sum(abs(m) for m in moments) / model.clear
        bending = Bending(axis, moments, (0.0, 0.0), sway, shear)
        states = model.states(bending, gravity, used)
        at_yield = model.yield_shear(bending, used)
        carried = 0.0 if column else shear
        out[sense] = []
        for state in states:
            cut = 1.0
            if state.shear_ratio > 1.0 and at_yield > carried:
                room = at_yield / state.shear_ratio - carried
                cut = max(room / (at_yield - carried), 0.05)
                limited = True
            out[sense].append((Backbone(state.strength * cut, state.limits), state))
    return out, limited


def plan_hinges(
    project: Any,
    gravity_forces: dict[int, Any],
    choices: ConcreteHingeSettings,
    *,
    element_ids: Collection[int] | None = None,
    hardening: float = HARDENING,
) -> HingePlan:
    """``project`` with the hinges of its concrete beams and columns (all, or ``element_ids``).

    ``gravity_forces`` are the end forces of the gravity load: the first step of a pushover
    or a static case, by element.
    """
    settings = project.design if project.design is not None else DesignSettings()
    frame = rc_frame(project, settings.concrete or ConcreteDesign())
    skipped: dict[str, str] = {}
    chosen: dict[int, tuple[RcMember, np.ndarray]] = {}
    for eid, member in frame.members.items():
        if element_ids is not None and eid not in element_ids:
            continue
        forces = _gravity(gravity_forces.get(eid))
        reason = ""
        if settings.member(eid).shape:
            reason = STEEL
        elif member.element.tension_only:
            reason = TENSION_ONLY
        elif _crossed(project, member):
            reason = CROSSED
        elif forces is None:
            reason = NO_RESULTS
        if reason or forces is None:
            skipped[element_label(member.element)] = reason
        else:
            chosen[eid] = (member, forces)
    build = _Builder(project, *_own_parts(project, set(chosen)))
    plan = HingePlan(build.materials, build.sections, [], skipped=skipped, changed=len(chosen))
    for element in project.elements:
        if element.id not in chosen:
            plan.elements.append(element)
            continue
        member, forces = chosen[element.id]
        model = HingeMember(project, frame, member, settings, choices)
        plan.elements.append(_hinged(project, frame, model, forces, hardening, build, plan))
    return plan


def _hinged(
    project: Any,
    frame: RcFrame,
    model: HingeMember,
    forces: np.ndarray,
    hardening: float,
    build: _Builder,
    plan: HingePlan,
) -> BeamWithHingesElement:
    member, element = model.member, model.member.element
    geometry = member.geometry
    first = forces[0]
    axial = float(first[0])
    three = project.ndm == 3
    fc = model.ends[0].fc
    mpa = stress_scale(UnitSystem.SI_MM_N, project.meta.units)
    ec = 4700.0 * math.sqrt(fc / mpa) * mpa
    area = geometry.gross_area
    iz, iy = gross_inertia(geometry, "y"), gross_inertia(geometry, "z")
    factor = aci369.stiffness_factor(member.kind, axial / (area * fc))
    hinge = min(geometry.h / 2.0, member.length / 10.0)
    section = next((s for s in project.sections if s.id == element.section_id), None)
    if isinstance(element, BeamWithHingesElement) and element.J:
        torsion = element.J * element.G / (0.4 * ec) if element.G else element.J
    else:
        torsion = _torsion(section, ec, iz, iy, area)
    modifiers = element.modifiers.model_copy(update={"i33": factor, "i22": factor})
    pairs: list[list[tuple[str, int]]] = [
        [("P", build.elastic(ec * area * modifiers.area, "EA"))] for _ in range(2)
    ]
    if three:
        twist = build.elastic(0.4 * ec * torsion * modifiers.torsion, "GJ")
        for pair in pairs:
            pair.append(("T", twist))
    axes: tuple[Axis, ...] = ("y", "z") if three else ("y",)
    bent = axes
    if three and member.kind == "beam":
        upright = abs(float(member.local_y[2])) >= abs(float(member.local_z[2]))
        bent = ("y",) if upright else ("z",)
    stops = [_continues(project, frame, member, n) for n in element.nodes[:2]]
    for axis in axes:
        stiffness = ec * factor * (iz if axis == "y" else iy)
        dof = "Mz" if axis == "y" else "My"
        if axis not in bent:  # a beam yields about its horizontal axis only
            for pair in pairs:
                pair.append((dof, build.elastic(stiffness, "EI")))
            continue
        slots = (1, 4) if len(first) == 6 else (1, 7) if axis == "y" else (2, 8)
        shear = abs(float(first[slots[0]]) + float(first[slots[1]])) / 2.0
        curves, limited = _backbones(model, axis, axial, shear)
        for end in (0, 1):
            # The sense of an end: compression on its + side.
            plus = curves[1.0 if end == 0 else -1.0][end]
            minus = curves[-1.0 if end == 0 else 1.0][end]
            row = HingeRow(
                element.id, element_label(element), "ij"[end], member.kind, axis, axial, factor
            )
            if stops[end] or plus[1].limits.elastic:
                pairs[end].append((dof, build.elastic(stiffness, "EI")))
                plan.rows.append(replace(row, note=CONTINUES if stops[end] else ELASTIC))
                continue
            up, down = (
                side[0].curve(stiffness, hinge, hardening)
                for side in ((plus, minus) if axis == "y" else (minus, plus))
            )
            # OpenSees: a positive Mz compresses the +y side, a positive My the -z one.
            pairs[end].append((dof, build.law(up, down)))
            plan.rows.append(
                replace(
                    row,
                    positive=plus[0],
                    negative=minus[0],
                    note=BY_SHEAR if limited else "",
                )
            )
    weight = section_weight_per_length(project, element.section_id)
    return BeamWithHingesElement(
        id=element.id,
        name=element.name,
        nodes=(element.nodes[0], element.nodes[1]),
        section_i_id=build.section(pairs[0]),
        section_j_id=build.section(pairs[1]),
        lp_i=hinge,
        lp_j=hinge,
        E=ec,
        A=area,
        Iz=iz,
        Iy=iy if three else None,
        G=0.4 * ec if three else None,
        J=torsion if three else None,
        geom_transf=element.geom_transf,
        section_id=element.section_id,
        rho=getattr(element, "rho", 0.0),
        unit_weight=weight / area,
        releases=element.releases,
        end_offsets=element.end_offsets,
        insertion=element.insertion,
        modifiers=modifiers,
        local_axis_angle=element.local_axis_angle,
        auto_mesh=False,
    )


def remove_hinges(project: Any, element_ids: Collection[int] | None = None) -> HingePlan:
    """``project`` with the generated hinges taken out (all, or those of ``element_ids``).

    A member with an elastic section goes back to an elastic frame, with the effective
    stiffness it had in its modifiers; one with a fibre section to a force-based frame.
    """
    ids = hinged_ids(project)
    if element_ids is not None:
        ids &= set(element_ids)
    build = _Builder(project, *_own_parts(project, ids))
    plan = HingePlan(build.materials, build.sections, [], changed=len(ids))
    sections = {s.id: s for s in project.sections}
    for element in project.elements:
        if element.id not in ids:
            plan.elements.append(element)
            continue
        common: dict[str, Any] = {
            "id": element.id,
            "name": element.name,
            "nodes": element.nodes,
            "section_id": element.section_id,
            "geom_transf": element.geom_transf,
            "releases": element.releases,
            "end_offsets": element.end_offsets,
            "insertion": element.insertion,
            "local_axis_angle": element.local_axis_angle,
        }
        if isinstance(sections.get(element.section_id), ElasticSection):
            plan.elements.append(
                ElasticBeamColumn(**common, rho=element.rho, modifiers=element.modifiers)
            )
        else:
            plan.elements.append(ForceBeamColumn(**common))
    return plan


HEADERS = [
    "Member",
    "End",
    "Role",
    "Axis",
    "NUG",
    "EI/EIg",
    "My+",
    "My-",
    "a+ [rad]",
    "b+ [rad]",
    "c+",
    "a- [rad]",
    "b- [rad]",
    "c-",
    "Note",
]


def hinge_table(plan: HingePlan) -> list[list[str]]:
    """One row per end and axis, then the members that keep their element."""

    def side(backbone: Backbone | None) -> tuple[str, str, str, str]:
        if backbone is None:
            return ("—",) * 4
        limits = backbone.limits
        values = (backbone.strength, limits.a, limits.b, limits.c)
        return tuple(format_number(v) for v in values)  # type: ignore[return-value]

    rows = []
    for row in plan.rows:
        plus, minus = side(row.positive), side(row.negative)
        rows.append(
            [
                row.label,
                row.end,
                row.kind.capitalize(),
                "M3" if row.axis == "y" else "M2",
                format_number(row.axial),
                format_number(row.factor),
                plus[0],
                minus[0],
                *plus[1:],
                *minus[1:],
                row.note,
            ]
        )
    blank = [""] * (len(HEADERS) - 2)
    return rows + [[label, *blank, reason] for label, reason in plan.skipped.items()]


__all__ = [
    "HARDENING",
    "HEADERS",
    "Backbone",
    "HingePlan",
    "HingeRow",
    "hinge_table",
    "hinged_ids",
    "plan_hinges",
    "remove_hinges",
]
