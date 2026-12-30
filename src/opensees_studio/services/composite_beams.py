"""Design → Composite Beams: AISC 360-22 Chapter I over the analysis results.

Each beam of ``DesignSettings.composite`` is a physical member
(:func:`core.design.members.design_members`, known by its first element) with a
steel I-shape, carrying a slab of ``CompositeSettings.decks``. What the check
needs from the model:

* **Span and effective width.** A span runs between the joints where the member
  is held vertically (a support, a column, a stiffer girder it is connected to:
  ``core.design.members``); each one is a row, known by its first element. The distance
  to the next beam on each side is the nearest member parallel to it, at the
  same elevation, that runs alongside it for at least a quarter of the span
  (or the user's value); the effective width follows I3.1a.
* **Strength demands.** The load sets of the steel check (its own or the
  default ones): the largest sagging moment along the member and the largest
  shear. Sagging is compression on the top flange: the diagrams put
  compression on +y negative, so with local y pointing up the sagging moment
  is ``-M3``. A member whose local y is not vertical is not checked.
* **Construction stage** (I3.1b). The construction cases (the dead load cases
  unless the user chose others) are the loads on the steel alone; LRFD takes
  ``max(1.4 D, 1.2 D + 1.6 Lc)`` and ASD ``D + Lc``, with ``Lc`` the
  construction live load per area (25 psf unless set) over the tributary width
  (half the distance to each neighbour, or to the slab edge).
* **Deflections.** The analysis solved the steel section, so the live load
  deflection (the live load cases unless chosen) is measured from the chord
  along the elastic curve and scaled by ``Is / I`` to the composite inertia
  (ILB or Iequiv). The construction cases' deflection gives the camber.
* **Supports** (I3.2b). A member that hogs in some load set is a continuous
  beam: the largest hogging moment of each half is checked with its own Cb
  (C-F1-5 over the span, F1-1 over a shorter unbraced length the user gives,
  1.0 at a cantilever), and the studs of the sagging region go between the
  point of maximum moment and the points of zero moment of the governing load
  set. The construction live load adds ``w L² / 8`` there.

:func:`propose_shapes` looks for the lightest W the beams pass with.

No Qt.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

import numpy as np

from opensees_studio.core import StaticCase
from opensees_studio.core.aisc import SOURCE_UNITS, load_shapes
from opensees_studio.core.auto_select import SectionChange
from opensees_studio.core.combinations import guess_load_role
from opensees_studio.core.design.aisc360 import IShape, Steel, cb_from_moments
from opensees_studio.core.design.composite_beam import (
    CompositeBeamInput,
    CompositeBeamResult,
    Slab,
    SlabBars,
    Studs,
    SupportDemand,
    check_composite_beam,
    concrete_modulus,
    effective_width,
    gravity_cb,
)
from opensees_studio.core.design.composite_model import CompositeBeam, CompositeDeck
from opensees_studio.core.design.members import DesignMember, design_members
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.core.frame_members import member_layout
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.labels import element_label
from opensees_studio.core.material_kinds import element_materials, steel_with_fy
from opensees_studio.core.units import length_scale, stress_scale
from opensees_studio.services.deflection_check import _member_field
from opensees_studio.services.live_load_reduction import reduced_fields, reduction_note
from opensees_studio.services.member_steel import member_steel
from opensees_studio.services.results import StaticResults
from opensees_studio.services.steel_demands import Alternative, Field
from opensees_studio.services.steel_design import (
    UnsupportedLoadSetError,
    default_load_sets,
    expand,
    load_set_label,
    shape_family,
    shape_in_units,
    spectrum_field,
    static_field,
)

#: The steel frame check's note on a member of a composite beam.
COMPOSITE_NOTE = "Composite beam: checked by Design → Composite Beams (AISC 360-22 Chapter I)."

#: Members parallel within this sine and this share of the span alongside are neighbours.
_PARALLEL = 0.02
_OVERLAP = 0.25
#: A hogging moment under this share of the largest one is a simple span's round-off.
_HOGGING = 1e-3


@dataclass
class CompositeRow:
    """One composite beam of the report."""

    element_id: int
    label: str
    shape: str = ""
    deck: str = ""
    span: float = 0.0
    result: CompositeBeamResult | None = None
    load_set: str = ""
    notes: list[str] = field(default_factory=list)
    element_ids: tuple[int, ...] = ()
    """The elements of this span."""

    @property
    def ratio(self) -> float:
        return self.result.ratio if self.result is not None else 0.0

    @property
    def status(self) -> str:
        if self.result is None:
            return "not checked"
        return "OK" if self.result.ok else "NG"


@dataclass
class CompositeReport:
    rows: list[CompositeRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def failing(self) -> list[CompositeRow]:
        return [r for r in self.rows if r.status == "NG"]

    def summary(self) -> str:
        checked = [r for r in self.rows if r.result is not None]
        if not checked:
            return "No composite beam was checked."
        worst = max(checked, key=lambda r: r.ratio)
        return (
            f"{len(checked)} composite beam(s) checked, {len(self.failing)} not satisfied; "
            f"largest ratio {worst.ratio:.3f} ({worst.label})."
        )


# ──────────────────────────── units ────────────────────────────
def code_units(units: Any) -> tuple[float, float]:
    """``(inch, ksi)``: one inch and one ksi in the project's units."""
    return length_scale(SOURCE_UNITS, units), stress_scale(SOURCE_UNITS, units)


def unit_weight_pcf(wc: float, units: Any) -> float:
    """A unit weight in project units (force per volume) in lb/ft³."""
    inch, ksi = code_units(units)
    pcf = 0.001 * ksi * inch**2 / (12.0 * inch) ** 3
    return wc / pcf


def deck_slab(deck: CompositeDeck, orientation: str, units: Any) -> Slab:
    """The check's :class:`Slab` of a saved deck; ``Ec = wc^1.5 √f'c`` (I8-1)."""
    _inch, ksi = code_units(units)
    ec = concrete_modulus(unit_weight_pcf(deck.wc, units), deck.fc / ksi) * ksi
    solid = orientation == "solid" or deck.hr <= 0.0
    return Slab(
        tc=deck.tc,
        fc=deck.fc,
        Ec=ec,
        orientation="solid" if solid else orientation,  # type: ignore[arg-type]
        hr=0.0 if solid else deck.hr,
        wr=deck.wr,
        pitch=deck.pitch,
        lightweight=deck.lightweight,
    )


def default_studs(beam: CompositeBeam, slab: Slab, units: Any) -> Studs:
    """¾ in. studs of 65 ksi, 1½ in. above the deck and at least 4 dsa long (⅛ in. steps)."""
    inch, ksi = code_units(units)
    diameter = beam.stud_diameter or 0.75 * inch
    height = beam.stud_height
    if height is None:
        eighth = inch / 8.0
        least = max(4.0 * diameter, (slab.hr if slab.orientation != "solid" else 0.0) + 1.5 * inch)
        height = math.ceil(least / eighth - 1e-6) * eighth
    return Studs(
        diameter=diameter,
        Fu=beam.stud_fu or 65.0 * ksi,
        height=height,
        per_rib=beam.studs_per_rib,
        strong=beam.strong_position,
    )


# ──────────────────────────── geometry ────────────────────────────
def _horizontal(project: Any, member: DesignMember) -> tuple[np.ndarray, np.ndarray] | None:
    coords = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
    a, b = coords[member.node_ids[0]], coords[member.node_ids[-1]]
    axis = b - a
    length = float(np.linalg.norm(axis))
    if length <= 0.0 or abs(axis[2]) > 1e-3 * length:
        return None
    return a, axis / length


def neighbour_spacings(
    project: Any, member: DesignMember, members: list[DesignMember]
) -> tuple[float | None, float | None]:
    """Distance to the nearest parallel member on the left and on the right."""
    found = _horizontal(project, member)
    if found is None:
        return None, None
    origin, x = found
    left_dir = np.cross(np.array([0.0, 0.0, 1.0]), x)
    span = member.length
    left: float | None = None
    right: float | None = None
    for other in members:
        if other.id == member.id:
            continue
        hit = _horizontal(project, other)
        if hit is None or other.length <= 0.0:
            continue
        o, ox = hit
        if abs(float(np.cross(x, ox)[2])) > _PARALLEL or abs(o[2] - origin[2]) > 1e-3 * span:
            continue
        s0 = float(np.dot(o - origin, x))
        s1 = s0 + float(np.dot(ox, x)) * other.length
        overlap = min(max(s0, s1), span) - max(min(s0, s1), 0.0)
        if overlap < _OVERLAP * span:
            continue
        offset = float(np.dot(o - origin, left_dir))
        if offset > 1e-6 * span and (left is None or offset < left):
            left = offset
        elif offset < -1e-6 * span and (right is None or -offset < right):
            right = -offset
    return left, right


def bending_components(
    project: Any, member: DesignMember, elements: Mapping[int, Any], section: Any
) -> tuple[str, str, float] | None:
    """``(moment, shear, sign)`` of the strong-axis bending in the vertical plane.

    The strong axis is the section's larger of Iy and Iz (Iz in 2D): ``M3``
    bends the member along local y, ``M2`` along local z, and that axis must be
    vertical. ``sign`` turns the diagram's value into sagging (compression on
    the top flange) positive: compression on +y is a negative M3, on +z a
    positive M2.
    """
    if project.ndm == 2:
        moment, shear, toward = "M3", "V2", "y"
    else:
        iy = float(getattr(section, "Iy", 0.0) or 0.0)
        iz = float(getattr(section, "Iz", 0.0) or 0.0)
        moment, shear, toward = ("M2", "V3", "z") if iy >= iz else ("M3", "V2", "y")
    signs: set[float] = set()
    for eid in member.element_ids:
        layout = member_layout(project, elements[eid])
        if layout is None:
            return None
        axis = layout.y if toward == "y" else layout.z
        up = float(axis[2])
        if abs(up) < 0.9:
            return None
        signs.add(1.0 if up > 0.0 else -1.0)
    if len(signs) != 1:
        return None
    up_sign = signs.pop()
    return moment, shear, (-up_sign if moment == "M3" else up_sign)


def member_spans(member: DesignMember, moment: str) -> list[DesignMember]:
    """``member`` cut at the joints that hold it vertically; ``moment`` is its strong axis'."""
    held = member.braced_y if moment == "M3" else member.braced_z
    last = len(member.node_ids) - 1
    cuts = [k for k in range(last + 1) if held[k] or k in (0, last)]
    return [
        replace(
            member,
            element_ids=member.element_ids[a:b],
            node_ids=member.node_ids[a : b + 1],
            stations=tuple(s - member.stations[a] for s in member.stations[a : b + 1]),
            braced_y=member.braced_y[a : b + 1],
            braced_z=member.braced_z[a : b + 1],
            free_ends=(a == 0 and member.free_ends[0], b == last and member.free_ends[1]),
        )
        for a, b in itertools.pairwise(cuts)
    ]


# ──────────────────────────── demands ────────────────────────────
class _Fields:
    """Station fields of each case, read once; with ``settings``, the live load reduced."""

    def __init__(
        self,
        project: Any,
        results: Mapping[int, Any],
        settings: DesignSettings | None = None,
    ) -> None:
        self._project = project
        self._settings = settings
        self._results = results
        self._cache: dict[int, Field | None] = {}

    def get(self, case_id: int) -> Field | None:
        if case_id not in self._cache:
            found = self._results.get(case_id)
            if found is None:
                self._cache[case_id] = None
            elif isinstance(found, StaticResults):
                read = static_field(self._project, found)
                if self._settings is not None:
                    read = reduced_fields(self._project, self._settings, {case_id: read})[case_id]
                self._cache[case_id] = read
            else:
                self._cache[case_id] = spectrum_field(self._project, found)
        return self._cache[case_id]


def _member_values(
    fields: _Fields, alternative: Alternative, member: DesignMember, component: str
) -> np.ndarray | None:
    """The component summed over ``alternative``, along the member's elements."""
    parts: list[np.ndarray] = []
    for eid in member.element_ids:
        total: np.ndarray | None = None
        for cid, factor in alternative.items():
            found = fields.get(cid)
            if found is None:
                return None
            values = found.get(component, {}).get(eid)
            if values is None:
                return None
            total = factor * values if total is None else total + factor * values
        if total is None:
            return None
        parts.append(total)
    return np.concatenate(parts) if parts else None


@dataclass
class _Line:
    """The sagging-positive moment along the whole member for one load set."""

    s: np.ndarray
    m: np.ndarray

    def at(self, x: float) -> float:
        return float(np.interp(x, self.s, self.m))

    @property
    def sagging(self) -> float:
        """Largest sagging moment (compression on top), 0 when none."""
        return max(float(np.max(self.m, initial=0.0)), 0.0)

    @property
    def hogs(self) -> bool:
        """The member hogs by more than what the numbers of a simple span leave."""
        largest = float(np.max(np.abs(self.m), initial=0.0))
        return float(np.min(self.m, initial=0.0)) < -_HOGGING * largest

    def zeros(self) -> np.ndarray:
        """Where the moment changes sign."""
        a, b = self.m[:-1], self.m[1:]
        k = np.nonzero(a * b < 0.0)[0]
        found: np.ndarray = self.s[k] + (self.s[k + 1] - self.s[k]) * a[k] / (a[k] - b[k])
        return found

    def shear_span(self) -> float:
        """The shorter distance from the largest sagging moment to a zero moment."""
        x = float(self.s[int(np.argmax(self.m))])
        points = [float(self.s[0]), *self.zeros().tolist(), float(self.s[-1])]
        left = max((p for p in points if p <= x), default=0.0)
        right = min((p for p in points if p >= x), default=float(self.s[-1]))
        sides = [d for d in (x - left, right - x) if d > 1e-6 * float(self.s[-1])]
        return min(sides, default=float(self.s[-1]) / 2.0)


def _line(
    fields: _Fields,
    alternative: Alternative,
    member: DesignMember,
    elements: Mapping[int, Any],
    axes: tuple[str, str, float],
) -> _Line | None:
    """The moment diagram of the member, read from its start to its end."""
    values = _member_values(fields, alternative, member, axes[0])
    if values is None:
        return None
    per = values.size // len(member.element_ids)
    grid = np.linspace(0.0, 1.0, per)
    s: list[np.ndarray] = []
    m: list[np.ndarray] = []
    for k, eid in enumerate(member.element_ids):
        part = axes[2] * values[k * per : (k + 1) * per]
        if int(elements[eid].nodes[0]) != int(member.node_ids[k]):
            part = part[::-1]
        start, end = member.stations[k], member.stations[k + 1]
        s.append(start + (end - start) * grid)
        m.append(part)
    return _Line(np.concatenate(s), np.concatenate(m))


def _segment_cb(line: _Line, start: float, end: float) -> float:
    """F1-1 over ``start`` to ``end``."""
    inside = line.m[(line.s >= start - 1e-9) & (line.s <= end + 1e-9)]
    quarter = [abs(line.at(start + (end - start) * f)) for f in (0.25, 0.5, 0.75)]
    largest = max(float(np.max(np.abs(inside), initial=0.0)), abs(line.at(start)))
    largest = max(largest, abs(line.at(end)))
    return cb_from_moments(largest, *quarter) if largest > 0.0 else 1.0


def _support_demands(
    line: _Line,
    member: DesignMember,
    unbraced: float | None,
    label: str,
    *,
    top_held: bool = True,
) -> list[SupportDemand]:
    """The largest hogging moment of each half of the member (none when it does not hog)."""
    if not line.hogs:
        return []
    span = member.length
    whole = unbraced is None or unbraced >= span * (1.0 - 1e-9)
    lb = span if whole or unbraced is None else unbraced
    zeros = line.zeros()
    found: list[SupportDemand] = []
    for end, free in zip(("start", "end"), member.free_ends, strict=True):
        half = line.s <= span / 2.0 if end == "start" else line.s >= span / 2.0
        mu = max(-float(np.min(line.m[half], initial=0.0)), 0.0)
        if mu <= 0.0:
            continue
        x = float(line.s[half][int(np.argmin(line.m[half]))])
        if end == "start":
            distance = min((float(z) - x for z in zeros if z > x), default=span / 2.0)
        else:
            distance = min((x - float(z) for z in zeros if z < x), default=span / 2.0)
        if any(member.free_ends):
            cb = 1.0
        elif not whole:
            cb = _segment_cb(line, *((0.0, lb) if end == "start" else (span - lb, span)))
        elif top_held:
            cb = gravity_cb(line.at(0.0), line.at(span / 2.0), line.at(span))
        else:
            cb = _segment_cb(line, 0.0, span)
        if free:
            continue
        found.append(SupportDemand(end, mu, cb, lb, distance, label))  # type: ignore[arg-type]
    return found


def _governing_supports(found: list[SupportDemand]) -> tuple[SupportDemand, ...]:
    """The demands no other one exceeds with a smaller or equal Cb."""
    kept: list[SupportDemand] = []
    for demand in sorted(found, key=lambda d: (-d.mu, d.cb)):
        if all(k.cb > demand.cb for k in kept):
            kept.append(demand)
    return tuple(kept)


@dataclass
class _Demands:
    mu: float = 0.0
    vu: float = 0.0
    load_set: str = ""
    supports: tuple[SupportDemand, ...] = ()
    positive_length: float | None = None


def _strength_demands(
    project: Any,
    fields: _Fields,
    load_sets: list[DesignLoadSet],
    member: DesignMember,
    elements: Mapping[int, Any],
    axes: tuple[str, str, float],
    unbraced: float | None,
    notes: list[str],
) -> _Demands:
    out = _Demands()
    supports: list[SupportDemand] = []
    governing: _Line | None = None
    for load_set in load_sets:
        label = load_set_label(project, load_set)
        try:
            alternatives = expand(project, load_set.source, load_set.ref_id)
        except UnsupportedLoadSetError as exc:
            notes.append(f"{label} not used: {exc}.")
            continue
        for alt in alternatives:
            line = _line(fields, alt, member, elements, axes)
            shears = _member_values(fields, alt, member, axes[1])
            if line is None:
                continue
            m = line.sagging
            if m > out.mu:
                out.mu, out.load_set, governing = m, label, line
            supports.extend(_support_demands(line, member, unbraced, label))
            if shears is not None:
                out.vu = max(out.vu, float(np.max(np.abs(shears), initial=0.0)))
    out.supports = _governing_supports(supports)
    if out.supports and governing is not None and governing.hogs:
        out.positive_length = governing.shear_span()
    return out


def _case_line(
    fields: _Fields,
    case_ids: list[int],
    member: DesignMember,
    elements: Mapping[int, Any],
    axes: tuple[str, str, float],
) -> _Line | None:
    """The moment diagram of the sum of ``case_ids``, those with results."""
    known = {cid: 1.0 for cid in case_ids if fields.get(cid) is not None}
    return _line(fields, known, member, elements, axes) if known else None


def _deflection(
    project: Any,
    results: Mapping[int, Any],
    case_ids: list[int],
    member: DesignMember,
    elements: Mapping[int, Any],
) -> float | None:
    """Largest vertical deflection from the chord under the sum of ``case_ids``."""
    total: np.ndarray | None = None
    s: np.ndarray | None = None
    for cid in case_ids:
        found = results.get(cid)
        if not isinstance(found, StaticResults):
            return None
        field_ = _member_field(project, member, found, elements)
        if field_ is None:
            return None
        s, u = field_
        total = u if total is None else total + u
    if total is None or s is None or member.length <= 0.0:
        return None
    t = (s / member.length)[:, None]
    relative = total - ((1.0 - t) * total[0] + t * total[-1])
    return float(np.max(np.abs(relative[:, 2]), initial=0.0))


def _cases_of_role(project: Any, role: str) -> list[int]:
    return [
        c.id
        for c in project.analyses
        if isinstance(c, StaticCase) and guess_load_role(c.name or "") == role
    ]


def _case_ids(project: Any, chosen: list[DesignLoadSet] | None, role: str) -> list[int]:
    if chosen is None:
        return _cases_of_role(project, role)
    return [s.ref_id for s in chosen if s.source == "case"]


# ──────────────────────────── the check ────────────────────────────
class _Checker:
    """What every beam of one check shares: members, load sets, fields and cases."""

    def __init__(self, project: Any, results: Mapping[int, Any], settings: DesignSettings) -> None:
        assert settings.composite is not None
        self.project, self.results, self.settings = project, results, settings
        self.composite = settings.composite
        self.units = project.meta.units
        self.inch, self.ksi = code_units(self.units)
        self.elements = {e.id: e for e in project.elements}
        self.sections = {s.id: s for s in project.sections}
        self.members = [
            m
            for m in design_members(project)
            if all(
                isinstance(self.elements.get(eid), FRAME_ELEMENT_CLASSES) for eid in m.element_ids
            )
        ]
        self.by_id = {m.id: m for m in self.members}
        self.load_sets = settings.load_sets or default_load_sets(project)
        self.fields = _Fields(project, results)
        self.strength_fields = _Fields(project, results, settings)
        self.construction = _case_ids(project, self.composite.construction_cases, "D")
        self.live = _case_ids(project, self.composite.live_cases, "L")
        psf = 0.001 * self.ksi * self.inch**2 / (12.0 * self.inch) ** 2
        self.construction_live = (
            self.composite.construction_live
            if self.composite.construction_live is not None
            else 25.0 * psf
        )

    def factored_construction(self, dead: float, live: float) -> float:
        """``max(1.4 D, 1.2 D + 1.6 Lc)`` in LRFD, ``D + Lc`` in ASD."""
        if self.settings.method == "LRFD":
            return max(1.4 * dead, 1.2 * dead + 1.6 * live)
        return dead + live

    def prepare(self, beam: CompositeBeam) -> list[tuple[CompositeRow, CompositeBeamInput | None]]:
        """A row and its check input per span; None with the reason in the row's notes."""
        element = self.elements.get(beam.element_id)
        member = self.by_id.get(beam.element_id)
        if element is None or member is None:
            label = element_label(element) if element is not None else f"B{beam.element_id}"
            row = CompositeRow(beam.element_id, label, deck=beam.deck)
            row.notes.append("The member is not in the model any more.")
            return [(row, None)]
        section = self.sections.get(getattr(element, "section_id", -1))
        axes = bending_components(self.project, member, self.elements, section)
        spans = [member] if axes is None else member_spans(member, axes[0])
        return [self._span(beam, span, section, axes) for span in spans]

    def _span(
        self,
        beam: CompositeBeam,
        member: DesignMember,
        section: Any,
        axes: tuple[str, str, float] | None,
    ) -> tuple[CompositeRow, CompositeBeamInput | None]:
        project, settings, units = self.project, self.settings, self.units
        element = self.elements[member.id]
        row = CompositeRow(
            member.id, element_label(element), deck=beam.deck, element_ids=member.element_ids
        )
        row.span = member.length
        deck = self.composite.deck(beam.deck)
        if deck is None:
            row.notes.append(f"Slab {beam.deck} is not defined.")
            return row, None
        if axes is None or _horizontal(project, member) is None:
            row.notes.append("Not a horizontal beam bending in the vertical plane.")
            return row, None
        overrides = settings.member(beam.element_id)
        name = overrides.shape or (getattr(section, "name", "") or "")
        try:
            shape = shape_in_units(name, units, settings.built_up_by_name())
        except (KeyError, ValueError) as exc:
            row.notes.append(f"No AISC shape: {exc.args[0] if exc.args else exc}")
            return row, None
        if not isinstance(shape, IShape):
            row.notes.append(f"{shape.name} is not an I-shape.")
            return row, None
        row.shape = shape.name
        fy, fu, _grade = member_steel(
            settings,
            shape_family(shape),
            overrides,
            units,
            steel_with_fy(element_materials(project, element)),
        )
        e = float(getattr(section, "E", 0.0) or 0.0) or 29000.0 * self.ksi
        steel = Steel(Fy=fy, E=e, G=e / 2.6, Fu=fu)
        slab = deck_slab(deck, beam.orientation, units)
        studs = default_studs(beam, slab, units)
        auto_left, auto_right = neighbour_spacings(project, member, self.members)
        left = beam.spacing_left if beam.spacing_left is not None else auto_left
        right = beam.spacing_right if beam.spacing_right is not None else auto_right
        b, width_steps = effective_width(
            member.length, (left, right), (beam.edge_left, beam.edge_right)
        )
        if b <= 0.0:
            row.notes.append("No slab width: no neighbouring beam and no slab edge given.")
            return row, None
        tributary = sum(
            (s / 2.0 if s is not None else (edge or 0.0))
            for s, edge in ((left, beam.edge_left), (right, beam.edge_right))
        )
        demands = _strength_demands(
            project,
            self.strength_fields,
            self.load_sets,
            member,
            self.elements,
            axes,
            beam.bottom_unbraced,
            row.notes,
        )
        row.load_set = demands.load_set
        cantilever = any(member.free_ends)
        dead = _case_line(self.fields, self.construction, member, self.elements, axes)
        m_dead = dead.sagging if dead is not None else 0.0
        m_live = self.construction_live * tributary * member.length**2 / 8.0
        mu_c = self.factored_construction(m_dead, 0.0 if cantilever else m_live)
        across = slab.orientation == "perpendicular"
        construction_supports: tuple[SupportDemand, ...] = ()
        if dead is not None:
            construction_supports = _governing_supports(
                [
                    replace(
                        d,
                        mu=self.factored_construction(d.mu, 4.0 * m_live if cantilever else m_live),
                    )
                    for d in _support_demands(
                        dead, member, beam.bottom_unbraced, "", top_held=across
                    )
                ]
            )
        if beam.construction_unbraced is not None:
            unbraced = beam.construction_unbraced
        else:
            unbraced = 0.0 if across else member.length
        if cantilever:
            row.notes.append(
                "Cantilever: Cb = 1.0 (F1), and its deflection and camber are not checked here."
            )

        def deflection(cases: list[int]) -> float | None:
            if not cases or cantilever:
                return None
            return _deflection(project, self.results, cases, member, self.elements)

        bars = None
        if beam.bars_area is not None:
            bars = SlabBars(
                beam.bars_area,
                beam.bars_fy or 60.0 * self.ksi,
                beam.bars_depth or slab.tc / 2.0,
            )
        return row, CompositeBeamInput(
            name=row.label,
            shape=shape,
            steel=steel,
            slab=slab,
            studs=studs,
            span=member.length,
            b=b,
            mu=demands.mu,
            vu=demands.vu,
            mu_construction=mu_c if self.construction else 0.0,
            construction_unbraced=unbraced,
            shored=beam.shored,
            method=settings.method,
            studs_per_half=beam.studs,
            live_deflection=deflection(self.live),
            live_limit=self.composite.live_limit,
            construction_deflection=deflection(self.construction),
            deflection_method=self.composite.deflection_method,
            inch=self.inch,
            ksi=self.ksi,
            width_steps=width_steps,
            over_web=studs.per_rib == 1,
            supports=demands.supports,
            construction_supports=construction_supports,
            bars=bars,
            support_studs=beam.support_studs,
            positive_length=demands.positive_length,
        )


def composite_beam_check(
    project: Any, results: Mapping[int, Any], settings: DesignSettings | None = None
) -> CompositeReport:
    """Check every composite beam of ``settings`` (the project's when None)."""
    settings = settings or project.design or DesignSettings()
    report = CompositeReport()
    composite = settings.composite
    if composite is None or not composite.beams:
        report.notes.append("No composite beam: assign beams in Design → Composite Beams.")
        return report
    checker = _Checker(project, results, settings)
    if note := reduction_note(settings):
        report.notes.append(note)
    if not results:
        report.notes.append("No results: run the analysis to get the demands.")
    for beam in composite.beams:
        for row, inp in checker.prepare(beam):
            report.rows.append(row)
            if inp is not None:
                row.result = check_composite_beam(inp)
                row.notes.extend(row.result.notes)
    if not checker.construction:
        report.notes.append(
            "No construction (dead load) case: the strength before the concrete hardens "
            "is not checked."
        )
    if not checker.live:
        report.notes.append("No live load case: the live load deflection is not checked.")
    return report


# ──────────────────────────── the lightest W ────────────────────────────
@dataclass
class ShapeProposal:
    """The lightest W for one or more beams, or why there is none."""

    element_ids: list[int]
    """Every element of the beams."""
    labels: list[str]
    current: str
    current_ratio: float
    proposed: str | None = None
    ratio: float = 0.0
    weight: float = 0.0
    """Steel area of the proposed shape over the present one's."""
    studs: int = 0
    """Most studs per half span (or sagging region, each side) of the beams with it."""
    tried: int = 0
    note: str = ""

    @property
    def changes(self) -> bool:
        return self.proposed is not None and self.proposed != self.current


@lru_cache(maxsize=1)
def _wide_flanges() -> tuple[str, ...]:
    """The names of every W, the lightest first."""
    rows = [(s.area, name) for name, s in load_shapes().items() if s.family == "W"]
    return tuple(name for _area, name in sorted(rows))


def _with_shape(inp: CompositeBeamInput, shape: IShape) -> CompositeBeamInput:
    """``inp`` with another shape: the same forces, the deflections by the inertias."""
    scale = inp.shape.Ix / shape.Ix

    def scaled(value: float | None) -> float | None:
        return None if value is None else value * scale

    return replace(
        inp,
        shape=shape,
        live_deflection=scaled(inp.live_deflection),
        construction_deflection=scaled(inp.construction_deflection),
    )


def _present(beams: list[tuple[CompositeRow, CompositeBeamInput]], note: str = "") -> ShapeProposal:
    """What the beams have today, before any shape is tried."""
    return ShapeProposal(
        [eid for row, _ in beams for eid in row.element_ids],
        [row.label for row, _ in beams],
        beams[0][1].shape.name,
        max(check_composite_beam(inp).ratio for _, inp in beams),
        note=note,
    )


def propose_shapes(
    project: Any,
    results: Mapping[int, Any],
    settings: DesignSettings,
    *,
    largest_depth: float = 0.0,
    same_section: bool = True,
) -> list[ShapeProposal]:
    """The lightest W each composite beam passes with, no deeper than ``largest_depth``.

    With ``same_section`` the beams that have the same section today get one shape. A
    beam passes with every ratio within the ratio limit and its detailing met; its studs
    are designed again unless the user gave their number.
    """
    composite = settings.composite
    if composite is None or not composite.beams or not results:
        return []
    checker = _Checker(project, results, settings)
    named: list[ShapeProposal] = []
    groups: dict[Any, list[tuple[CompositeRow, CompositeBeamInput]]] = {}
    for beam in composite.beams:
        found = [(row, inp) for row, inp in checker.prepare(beam) if inp is not None]
        if not found:
            continue
        if settings.member(beam.element_id).shape:
            note = "Its steel design overrides name the shape: clear it there first."
            named.append(_present(found, note))
            continue
        key = found[0][0].shape if same_section else beam.element_id
        groups.setdefault(key, []).extend(found)
    out: list[ShapeProposal] = named
    for beams in groups.values():
        present = beams[0][1].shape
        proposal = _present(beams)
        out.append(proposal)
        if all(inp.mu <= 0.0 and not inp.supports for _, inp in beams):
            proposal.note = "No moment in the load sets: run the analysis first."
            continue
        for name in _wide_flanges():
            shape = shape_in_units(name, checker.units)
            if not isinstance(shape, IShape):
                continue
            if 0.0 < largest_depth * (1.0 + 1e-6) < shape.d:
                continue
            proposal.tried += 1
            worst, studs = 0.0, 0
            for _row, inp in beams:
                result = check_composite_beam(_with_shape(inp, shape))
                worst = max(worst, result.ratio)
                studs = max(studs, result.studs_per_half)
                if worst > settings.ratio_limit or not all(met for _r, met, _t in result.details):
                    break
            else:
                proposal.proposed, proposal.ratio = shape.name, worst
                proposal.weight, proposal.studs = shape.A / present.A, studs
                proposal.note = "Forces of the present analysis: run it again with the new stiffness and weight."
                break
        if proposal.proposed is None:
            proposal.note = "No W passes. Change the slab, the bars, the braces or the depth limit."
    return out


def shape_changes(project: Any, proposals: list[ShapeProposal]) -> list[SectionChange]:
    """``proposals`` as the section changes ``core.auto_select.apply_changes`` makes."""
    elements = {e.id: e for e in project.elements}
    sections = {s.id: s for s in project.sections}
    out: list[SectionChange] = []
    for proposal in proposals:
        if not proposal.changes:
            continue
        by_section: dict[int, list[int]] = {}
        for eid in proposal.element_ids:
            by_section.setdefault(int(elements[eid].section_id), []).append(eid)
        out += [
            SectionChange(
                section_id=section_id,
                list_name="Composite Beams",
                element_ids=element_ids,
                current=sections[section_id].name or proposal.current,
                current_ratio=proposal.current_ratio,
                proposed=proposal.proposed,
                proposed_ratio=proposal.ratio,
            )
            for section_id, element_ids in by_section.items()
        ]
    return out


def composite_element_ids(project: Any, settings: DesignSettings | None) -> set[int]:
    """Every element of the members designed as composite beams."""
    if settings is None or settings.composite is None or not settings.composite.beams:
        return set()
    wanted = {b.element_id for b in settings.composite.beams}
    return {eid for m in design_members(project) if m.id in wanted for eid in m.element_ids}


__all__ = [
    "COMPOSITE_NOTE",
    "CompositeReport",
    "CompositeRow",
    "ShapeProposal",
    "code_units",
    "composite_beam_check",
    "composite_element_ids",
    "deck_slab",
    "default_studs",
    "member_spans",
    "neighbour_spacings",
    "propose_shapes",
    "shape_changes",
    "unit_weight_pcf",
]
