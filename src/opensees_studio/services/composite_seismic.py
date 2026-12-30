"""Strong column and weak beam at the joints of composite columns (AISC 341-22 G3.4a).

Every joint where a composite column whose section asks for a highly ductile member of a
moment frame meets beams that carry their moment into it is checked once per vertical plane
of the beams: ``ΣM*pcc / ΣM*pbe > 1`` (G3-1). ``Mpcc`` is the nominal moment of each column
with its axial force (:func:`core.design.composite_seismic.reduced_moment`), and each beam
gives ``1.1 Mpbe + Muv``: ``Mpbe`` is ``Ry Fy Zx`` of a steel beam, or the plastic moment of a
composite one with ``Ry Fy`` and ``Rc f'c``, and ``Muv`` brings its shear at the hinge, on the
face of the column, to the centre line. The exceptions of E3.4a are not used. No Qt.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from opensees_studio.core.design.aisc341 import mpbe_star_beam
from opensees_studio.core.design.aisc360 import IShape
from opensees_studio.core.design.composite_beam import (
    CompositeBeamInput,
    concrete_area,
    plastic_moment,
    stud_strength,
)
from opensees_studio.core.design.composite_column import ColumnStrengths
from opensees_studio.core.design.composite_seismic import RC, reduced_moment
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.labels import element_label, node_label
from opensees_studio.core.material_kinds import element_materials, steel_with_fy
from opensees_studio.services.member_steel import member_ry, member_steel
from opensees_studio.services.smf_hinges import gravity_alternative
from opensees_studio.services.smf_joints import _SAME_PLANE_COS, _STRONG_COS, _direction_label
from opensees_studio.services.steel_demands import STATIONS


@dataclass
class SeismicJointRow:
    """G3-1 at one joint, in one vertical plane."""

    node_id: int
    joint: str
    direction: str
    columns: str
    beams: str
    element_ids: tuple[int, ...] = ()
    """The columns of the joint."""
    column_moment: float = 0.0
    beam_moment: float = 0.0
    load_set: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        """``ΣM*pbe / ΣM*pcc``: under 1.0 the columns are stronger."""
        return self.beam_moment / self.column_moment if self.column_moment > 0.0 else math.inf

    @property
    def status(self) -> str:
        return "OK" if self.ratio < 1.0 else "NG"


@dataclass(frozen=True)
class _Beam:
    element: Any
    length: float
    """Of the whole member, between its joints."""
    moment: float
    """``Mpbe``."""
    shear: str


def _composite_moment(inp: CompositeBeamInput, ry: float) -> float:
    """The plastic moment with ``Ry Fy`` and ``Rc f'c``, and the studs the beam has."""
    fy = ry * inp.steel.Fy
    slab = inp.slab
    push = 0.85 * RC * slab.fc * concrete_area(slab, inp.b)
    force = min(fy * inp.shape.A, push)
    if inp.studs_per_half:
        force = min(force, inp.studs_per_half * stud_strength(slab, inp.studs)[0])
    # The block is measured with f'c: the same force over Rc f'c is that of C / Rc.
    scaled = plastic_moment(inp.shape, fy / RC, slab, inp.b, force / RC)
    return RC * scaled.Mn


def _composite_inputs(
    project: Any, results: Mapping[int, Any], settings: DesignSettings
) -> dict[int, CompositeBeamInput]:
    """Element id → the input of the composite beam it belongs to."""
    from opensees_studio.services.composite_beams import _Checker

    if settings.composite is None or not settings.composite.beams:
        return {}
    checker = _Checker(project, results, settings)
    return {
        eid: inp
        for beam in settings.composite.beams
        for row, inp in checker.prepare(beam)
        if inp is not None
        for eid in row.element_ids
    }


def _released(element: Any, node_id: int, moment: str) -> bool:
    releases = getattr(element, "releases", None)
    if releases is None:
        return False
    return moment in (releases.i if element.nodes[0] == node_id else releases.j).released


def seismic_joints(
    project: Any,
    results: Mapping[int, Any],
    settings: DesignSettings,
    strengths: Mapping[int, ColumnStrengths],
    axial: Mapping[int, np.ndarray],
    major: Mapping[int, str],
    labels: list[str],
    physical: Mapping[int, Any],
) -> tuple[list[SeismicJointRow], list[str]]:
    """The joints of the columns in ``strengths``, and what could not be checked.

    ``axial`` holds the axial force of each column, a row per load alternative (``labels``)
    and a column per station; ``major`` its moment about the major axis of the section.
    """
    from opensees_studio.services.composite_beams import _Fields
    from opensees_studio.services.steel_design import (
        _axes,
        _length,
        _member_role,
        shape_family,
        shape_in_units,
    )

    units, method = project.meta.units, settings.method
    coords = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
    sections = {s.id: s for s in project.sections}
    composite = _composite_inputs(project, results, settings)
    fields = _Fields(project, results)
    cases = {c.id: f for c in project.analyses if (f := fields.get(c.id)) is not None}
    gravity = gravity_alternative(project, cases)
    at_node: dict[int, list[Any]] = {}
    for element in project.elements:
        if isinstance(element, FRAME_ELEMENT_CLASSES):
            for nid in element.nodes:
                at_node.setdefault(nid, []).append(element)
    known: dict[int, _Beam | None] = {}
    left_out: set[str] = set()

    def beam_of(element: Any) -> _Beam | None:
        if element.id in known:
            return known[element.id]
        known[element.id] = None
        if element.id in strengths or _member_role(project, element, settings) != "beam":
            return None
        section = sections.get(getattr(element, "section_id", -1))
        overrides = settings.member(element.id)
        name = overrides.shape or (getattr(section, "name", "") or "")
        try:
            shape = shape_in_units(name, units, settings.built_up_by_name())
        except (KeyError, ValueError):
            shape = None
        if not isinstance(shape, IShape):
            left_out.add(element_label(element))
            return None
        _m, shear, _m2, _v2, about_major = _axes(project, section, shape)
        family = shape_family(shape)
        ry = member_ry(settings, family, overrides)
        if element.id in composite:
            moment = _composite_moment(composite[element.id], ry)
        else:
            fy, _fu, _grade = member_steel(
                settings,
                family,
                overrides,
                units,
                steel_with_fy(element_materials(project, element)),
            )
            moment = ry * fy * shape.Zx
        member = physical.get(element.id)
        length = member.length if member is not None else _length(project, element)
        if about_major:
            known[element.id] = _Beam(element, length, moment, shear)
        return known[element.id]

    def bends_major(element: Any, plan: np.ndarray) -> bool:
        if project.ndm == 2:
            return True
        axes = frame_local_axes(
            3,
            coords[element.nodes[0]].tolist(),
            coords[element.nodes[1]].tolist(),
            float(getattr(element, "local_axis_angle", 0.0) or 0.0),
        )
        if axes is None:
            return True
        depth = (axes[2] if major[element.id] == "M2" else axes[1])[:2]
        return abs(float(np.dot(depth, plan))) >= _STRONG_COS * float(np.linalg.norm(depth) or 1.0)

    def size(element: Any, about_major: bool) -> float:
        section = strengths[element.id].section
        return (section.major if about_major else section.minor).depth

    rows: list[SeismicJointRow] = []
    for node in project.nodes:
        here = at_node.get(node.id, [])
        columns = [e for e in here if e.id in strengths]
        if not columns:
            continue
        planes: list[tuple[np.ndarray, list[_Beam]]] = []
        for element in here:
            beam = beam_of(element)
            if beam is None or _released(element, node.id, "M2" if beam.shear == "V3" else "M3"):
                continue
            a, b = (coords[n] for n in element.nodes)
            u = (b - a)[:2] / float(np.linalg.norm((b - a)[:2]))
            for axis, found in planes:
                if abs(float(np.dot(axis, u))) > _SAME_PLANE_COS:
                    found.append(beam)
                    break
            else:
                flip = u[0] < -1e-9 or (abs(u[0]) <= 1e-9 and u[1] < 0)
                planes.append((-u if flip else u, [beam]))
        others = [
            e
            for e in here
            if e.id not in strengths and _member_role(project, e, settings) == "column"
        ]
        for axis, beams in planes:
            row = SeismicJointRow(
                node.id,
                node_label(node),
                _direction_label(axis) if project.ndm == 3 else "",
                ", ".join(element_label(e) for e in columns),
                ", ".join(element_label(b.element) for b in beams),
                tuple(e.id for e in columns),
            )
            if others:
                row.notes.append("The columns of this joint that are not composite are not added.")
            about = {e.id: bends_major(e, axis) for e in columns}
            depth = max(size(e, about[e.id]) for e in columns)
            for beam in beams:
                at = 0 if beam.element.nodes[0] == node.id else STATIONS - 1
                vg = sum(
                    f * float(cases[cid][beam.shear][beam.element.id][at])
                    for cid, f in gravity.items()
                    if beam.element.id in cases[cid].get(beam.shear, {})
                )
                row.beam_moment += mpbe_star_beam(
                    beam.moment, clear=beam.length - depth, half_depth=depth / 2.0, gravity=abs(vg)
                )
            least = math.inf
            for k, label in enumerate(labels):
                total = 0.0
                for e in columns:
                    at = 0 if e.nodes[0] == node.id else STATIONS - 1
                    pressed = max(-float(axial[e.id][k, at]), 0.0) if e.id in axial else 0.0
                    total += reduced_moment(
                        strengths[e.id], pressed, major=about[e.id], method=method
                    )
                if total < least:
                    least, row.load_set = total, label
            row.column_moment = least if math.isfinite(least) else 0.0
            rows.append(row)
    notes = []
    if left_out:
        notes.append(
            "Strong column and weak beam (G3-1): not counted, because they have no I-shape: "
            + ", ".join(sorted(left_out))
            + "."
        )
    return rows, notes


__all__ = ["SeismicJointRow", "seismic_joints"]
