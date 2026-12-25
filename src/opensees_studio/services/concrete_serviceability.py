"""Deflection and crack control of the RC beams of a solved frame (ACI 318-19 24.2 and 24.3).

* A **span** is a run of beam elements between the joints that hold it up: a vertical
  restraint, a member or a wall that comes from below or above, a deeper beam that crosses
  it. Its deflection is measured from the chord between those joints. A cantilever, a span
  with a free end and no sagging, is measured from the tangent at its support.
* The deflection integrates the moments of the analysis over ``Ec Ie``, so the stiffness
  factors of the model do not enter, only how they shared the moments. ``Ie`` is one for the
  span and the load: the middle's, averaged with the ends that crack (24.2.3.6), or the
  support's in a cantilever (24.2.3.7).
* Loads: ``D``, ``D + ψ L`` (sustained) and ``D + L``. The live load deflects ``Δ(D + L) -
  Δ(D)``; the long-term check adds to it ``λΔ Δ(D + ψ L)``.
* The bars are the designed ones when the beam has them, else its section's.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from opensees_studio.core.combinations import guess_load_role
from opensees_studio.core.design import aci318_serviceability as service
from opensees_studio.core.design.aci318 import RcSection
from opensees_studio.core.design.aci318_serviceability import RoundServiceSection, ServiceSection
from opensees_studio.core.design.rc_round import round_bar_gap
from opensees_studio.core.design.rc_shapes import CircGeometry
from opensees_studio.core.design.settings import (
    ConcreteDesign,
    ConcreteServiceability,
    DesignSettings,
)
from opensees_studio.core.geometry.elements import (
    FRAME_ELEMENT_CLASSES,
    SHELL_ELEMENT_CLASSES,
    CorotTrussElement,
    TrussElement,
)
from opensees_studio.core.i18n import resource
from opensees_studio.core.sections.concrete import concrete_modulus
from opensees_studio.core.units import UnitSystem, length_scale
from opensees_studio.services.rc_detail_sections import detail_fits, detail_sections, zone_of
from opensees_studio.services.rc_frame_geometry import RcFrame, RcMember, rc_frame
from opensees_studio.services.results import StaticResults
from opensees_studio.services.steel_demands import _GRID
from opensees_studio.services.steel_design import static_field

_TEXTS = resource("es_case_names")

#: A member steeper than this (sine) holds a beam up, or hangs it.
_STEEP = math.sin(math.radians(10.0))
#: Sagging below this share of the hogging is no sagging.
_NO_SAG = 0.02
# Below this share of the span's largest moment, an end moment is round-off.
_NO_MOMENT = 1e-6
#: Case names that say what a case carries: Spanish ones from the data, and the
#: English ones a role guess would miss.
_CASE_NAMES: dict[str, list[str]] = {
    "D": [*_TEXTS["_SPANISH"]["D"], "SUPERDEAD"],
    "L": [*_TEXTS["_SPANISH"]["L"], "ROOF LIVE", "STAIR LIVE"],
}


def service_role(name: str) -> str | None:
    """``D`` or ``L`` when a case name is the dead or a live load, None for the rest.

    A name with an operator (``1.2D + 1.6L``) is a combination solved as a case.
    """
    text = " ".join((name or "").upper().split())
    if re.search(r"[+:]|\d\s*[.*]\s*\d", text):
        return None
    for role, names in _CASE_NAMES.items():
        if text in names:
            return role
    guessed = guess_load_role(text)
    return "L" if guessed in ("L", "Lr") else "D" if guessed == "D" else None


def deflection_scale(units: UnitSystem) -> tuple[str, float]:
    """The unit deflections are shown in, and the factor from the project's length."""
    if units in (UnitSystem.US_IN_KIP, UnitSystem.US_FT_KIP):
        return "in", length_scale(units, UnitSystem.US_IN_KIP)
    return "mm", length_scale(units, UnitSystem.SI_MM_N)


def service_cases(
    project: Any, results: Mapping[int, Any], settings: ConcreteServiceability
) -> tuple[list[int], list[int]]:
    """The dead and the live cases with results: the chosen ones, or by their names."""
    static = [
        c for c in project.analyses if c.id in results and isinstance(results[c.id], StaticResults)
    ]
    known = {c.id for c in static}
    dead = [cid for cid in settings.dead_cases if cid in known]
    live = [cid for cid in settings.live_cases if cid in known]
    if not settings.dead_cases and not settings.live_cases:
        dead = [c.id for c in static if service_role(c.name) == "D"]
        live = [c.id for c in static if service_role(c.name) == "L"]
    return dead, live


@dataclass
class BeamSpan:
    """The beam elements between two joints that hold them, in order."""

    elements: list[int]
    nodes: list[int]
    stations: list[float]
    """Distance of each node from the start."""
    held: tuple[bool, bool] = (True, True)
    """Whether each end has something below, above or deeper that holds it."""
    continues: tuple[bool, bool] = (False, False)
    """Whether another beam goes on in line beyond each end."""

    @property
    def length(self) -> float:
        return self.stations[-1]


@dataclass
class CrackCheck:
    """Bars closest to the tension face at one critical section."""

    face: str
    """``bottom`` or ``top``."""
    element_id: int
    moment: float
    stress: float
    """``fs``."""
    spacing: float
    limit: float
    skin: bool = False
    """The web needs skin reinforcement it does not have (9.7.2.3)."""

    @property
    def ratio(self) -> float:
        return self.spacing / self.limit if self.limit > 0.0 else math.inf


@dataclass
class BeamService:
    """Deflections and cracks of one span, in project units."""

    element_ids: tuple[int, ...]
    section: str
    length: float
    cantilever: bool = False
    held: str = "simple"
    """How the span is held, for Table 9.3.1.1."""
    depth: float = 0.0
    minimum_depth: float = 0.0
    ig: float = 0.0
    ie_dead: float = 0.0
    ie_total: float = 0.0
    dead: float = 0.0
    """Immediate deflections: the largest along the span."""
    live: float = 0.0
    long_term_factor: float = 0.0
    long_term: float = 0.0
    """``λΔ Δ(D + ψ L) + Δ(L)``."""
    live_limit: float = 0.0
    long_term_limit: float = 0.0
    cracks: list[CrackCheck] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ratios(self) -> dict[str, float]:
        out = {
            "Live load deflection": self.live / self.live_limit,
            "Long-term deflection": self.long_term / self.long_term_limit,
        }
        if self.cracks:
            out["Crack control"] = max(c.ratio for c in self.cracks)
        return out

    @property
    def ratio(self) -> float:
        return max(self.ratios.values())

    @property
    def governing(self) -> str:
        ratios = self.ratios
        return max(ratios, key=lambda name: ratios[name])

    @property
    def status(self) -> str:
        return "NG" if self.ratio > 1.0 else "OK"


@dataclass
class ServiceReport:
    spans: list[BeamService] = field(default_factory=list)
    dead: list[str] = field(default_factory=list)
    """Names of the cases taken as dead load."""
    live: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    code: str = "ACI 318-19"

    @property
    def failing(self) -> list[BeamService]:
        return [s for s in self.spans if s.status == "NG"]

    def summary(self) -> str:
        if not self.spans:
            return "No reinforced concrete beam was checked."
        worst = max(self.spans, key=lambda s: s.ratio)
        return (
            f"{len(self.spans)} beam span(s) checked, {len(self.failing)} over the limit; "
            f"largest ratio {worst.ratio:.3f} ({worst.governing}, member {worst.element_ids[0]})."
        )


class _Supports:
    """Which joints hold a beam up."""

    def __init__(self, project: Any, frame: RcFrame) -> None:
        self.project, self.frame = project, frame
        self.at: dict[int, list[Any]] = {}
        for element in project.elements:
            for node in element.nodes:
                self.at.setdefault(int(node), []).append(element)
        self.vertical = 1 if project.ndm == 2 else 2

    def _steep(self, element: Any) -> bool:
        i, j = (np.asarray(self.project.node(n).coords, dtype=float) for n in element.nodes[:2])
        length = float(np.linalg.norm(j - i))
        return length > 0.0 and abs(float(j[2] - i[2])) > _STEEP * length

    def _wall(self, element: Any) -> bool:
        z = [float(self.project.node(n).coords[2]) for n in element.nodes]
        return max(z) - min(z) > 1e-6 * (1.0 + abs(max(z)))

    def holds(self, node: int, beam: RcMember) -> bool:
        if self.project.node(node).restraint[2]:
            return True
        for element in self.at.get(node, []):
            if isinstance(element, (*FRAME_ELEMENT_CLASSES, TrussElement, CorotTrussElement)):
                if self._steep(element):
                    return True
                other = self.frame.members.get(element.id)
                if (
                    other is not None
                    and abs(float(other.axis @ beam.axis)) < 0.5
                    and other.geometry.h > beam.geometry.h * 1.001
                ):
                    return True
            elif isinstance(element, SHELL_ELEMENT_CLASSES):
                if self._wall(element):
                    return True
            else:
                return True  # a spring, a link or a bearing
        return False


def beam_spans(project: Any, frame: RcFrame) -> list[BeamSpan]:
    """Every beam of ``frame`` cut at the joints that hold it up."""
    supports = _Supports(project, frame)
    beams = {eid: m for eid, m in frame.members.items() if m.kind == "beam"}
    by_node: dict[int, list[int]] = {}
    for eid, member in beams.items():
        for node in member.element.nodes[:2]:
            by_node.setdefault(int(node), []).append(eid)

    def following(eid: int, node: int) -> int | None:
        """The beam that goes on in line past ``node``."""
        inline = [
            other
            for other in by_node[node]
            if other != eid and abs(float(beams[other].axis @ beams[eid].axis)) > 0.9998
        ]
        return inline[0] if len(inline) == 1 else None

    def far(eid: int, node: int) -> int:
        i, j = map(int, beams[eid].element.nodes[:2])
        return j if node == i else i

    def next_piece(eid: int, node: int) -> int | None:
        other = following(eid, node)
        if other is None or supports.holds(node, beams[eid]):
            return None
        return other

    out: list[BeamSpan] = []
    seen: set[int] = set()
    for eid, member in beams.items():
        if eid in seen:
            continue
        # Back to the start of the run, then forward to its end.
        start, node = eid, int(member.element.nodes[0])
        visited = {eid}
        while (before := next_piece(start, node)) is not None and before not in visited:
            visited.add(before)
            start, node = before, far(before, node)
        elements, nodes, stations = [start], [node], [0.0]
        while True:
            node = far(elements[-1], node)
            nodes.append(node)
            stations.append(stations[-1] + beams[elements[-1]].length)
            after = next_piece(elements[-1], node)
            if after is None or after in elements:
                break
            elements.append(after)
        seen.update(elements)
        ends = ((elements[0], nodes[0]), (elements[-1], nodes[-1]))
        out.append(
            BeamSpan(
                elements,
                nodes,
                stations,
                held=(supports.holds(nodes[0], beams[start]), supports.holds(node, beams[start])),
                continues=(following(*ends[0]) is not None, following(*ends[1]) is not None),
            )
        )
    return out


class _Checker:
    def __init__(
        self,
        project: Any,
        concrete: ConcreteDesign,
        frame: RcFrame,
        fields: Mapping[int, Any],
        dead: list[int],
        live: list[int],
    ) -> None:
        self.project, self.concrete, self.frame = project, concrete, frame
        self.settings = concrete.serviceability or ConcreteServiceability()
        self.fields, self.dead, self.live = fields, dead, live
        self.units: UnitSystem = project.meta.units
        self.mm = length_scale(UnitSystem.SI_MM_N, self.units)
        self._zones: dict[int, list[RcSection]] = {}

    # ── sections ─────────────────────────────────────────────────────
    def _rc(self, eid: int, fraction: float) -> RcSection:
        """The bars of the element at ``fraction`` of its length."""
        if eid not in self._zones:
            member = self.frame.members[eid]
            detail = self.concrete.detail_of(eid)
            if detail is not None and detail_fits(detail, member.geometry):
                zones = detail_sections(member.rc, member.geometry, detail, self.units)
            else:
                zones = [member.rc]
            self._zones[eid] = zones
        zones = self._zones[eid]
        return zones[zone_of(fraction) if len(zones) == 3 else 0]

    def section(self, eid: int, fraction: float, sagging: bool) -> ServiceSection:
        member = self.frame.members[eid]
        geometry = member.geometry
        rc = self._rc(eid, fraction)
        up = 1.0 if member.local_y[2] >= 0.0 else -1.0
        side = up if sagging else -up  # the local y of the compression face
        face = geometry.yc + side * geometry.h / 2.0
        depths = side * (face - rc.bars[:, 0])
        if isinstance(geometry, CircGeometry):
            return RoundServiceSection(
                h=geometry.diameter,
                b=geometry.diameter,
                bars=service.section_bars(zip(depths, rc.bars[:, 2], strict=True)),
                ec=concrete_modulus(rc.fc, self.units),
                es=rc.es,
                fr=service.rupture_modulus(rc.fc, rc.mpa, self.concrete.lam),
            )
        return ServiceSection(
            h=geometry.h,
            b=geometry.b,
            bars=service.section_bars(zip(depths, rc.bars[:, 2], strict=True)),
            ec=concrete_modulus(rc.fc, self.units),
            es=rc.es,
            fr=service.rupture_modulus(rc.fc, rc.mpa, self.concrete.lam),
            bf=geometry.bf,
            hf=geometry.hf,
            flange_compressed=side == geometry.flange_side,
        )

    # ── moments ──────────────────────────────────────────────────────
    def moments(self, span: BeamSpan, cases: list[int]) -> np.ndarray:
        """Moments along the span, sagging positive: one row per element."""
        rows = []
        for k, eid in enumerate(span.elements):
            member = self.frame.members[eid]
            total = np.zeros(len(_GRID))
            for cid in cases:
                found = self.fields[cid].get("M3", {}).get(eid)
                if found is not None:
                    total = total + found
            if member.local_y[2] >= 0.0:
                total = -total
            rows.append(total if int(member.element.nodes[0]) == span.nodes[k] else total[::-1])
        return np.asarray(rows)

    def _at(self, span: BeamSpan, k: int, s: int) -> tuple[int, float]:
        """The element of row ``k`` and the fraction of its own length at station ``s``."""
        eid = span.elements[k]
        forward = int(self.frame.members[eid].element.nodes[0]) == span.nodes[k]
        fraction = float(_GRID[s])
        return eid, fraction if forward else 1.0 - fraction

    # ── the span ─────────────────────────────────────────────────────
    def check(self, span: BeamSpan) -> BeamService | None:
        first = self.frame.members[span.elements[0]]
        geometry = first.geometry
        dead, live = self.moments(span, self.dead), self.moments(span, self.live)
        total = dead + live
        sagging, hogging = float(total.max()), float(-total.min())
        if max(sagging, hogging) <= 0.0:
            return None
        free = [not held and not on for held, on in zip(span.held, span.continues, strict=True)]
        cantilever = free[0] != free[1] and sagging <= _NO_SAG * hogging
        settings = self.settings
        out = BeamService(
            tuple(span.elements), first.name, span.length, cantilever, depth=geometry.h
        )
        on = sum(span.continues)
        out.held = "cantilever" if cantilever else ("simple", "one end", "both ends")[min(on, 2)]
        fy_mpa = first.rc.fy / first.rc.mpa
        out.minimum_depth = service.minimum_depth(span.length, out.held, fy_mpa)

        if len({self.frame.members[eid].name for eid in span.elements}) > 1:
            out.notes.append(
                "The section changes along the span: its deflection takes the stiffness of the "
                "critical sections."
            )

        # The critical sections: the largest sagging, and the hogging at each end.
        middle = np.unravel_index(int(np.argmax(total)), total.shape)
        places: list[tuple[int, int, bool]] = []
        if not cantilever and sagging > 0.0:
            places.append((int(middle[0]), int(middle[1]), True))
        ends = ((0, 0), (len(span.elements) - 1, len(_GRID) - 1))
        noise = _NO_MOMENT * float(np.max(np.abs(total)))  # a pinned end is not hogging
        for (k, s), is_free in zip(ends, free, strict=True):
            if total[k, s] < -noise and not (cantilever and is_free):
                places.append((k, s, False))
        if not places:  # nothing but hogging between the ends
            lowest = np.unravel_index(int(np.argmin(total)), total.shape)
            places.append((int(lowest[0]), int(lowest[1]), False))
        sections = [self.section(*self._at(span, k, s), sag) for k, s, sag in places]
        if any(section.cracked()[1] <= 0.0 for section in sections):
            out.notes.append("A critical section has no bars in tension.")

        def inertia(moments: np.ndarray) -> float:
            values = [
                section.effective_inertia(max(0.0, float(moments[k, s]) * (1.0 if sag else -1.0)))
                for (k, s, sag), section in zip(places, sections, strict=True)
            ]
            if not places[0][2]:
                return sum(values) / len(values)
            cracked = [
                value
                for value, section in zip(values[1:], sections[1:], strict=True)
                if value < section.gross[0]
            ]
            if not cracked:
                return values[0]
            return (values[0] + sum(cracked) / len(cracked)) / 2.0

        x = np.concatenate(
            [
                start + _GRID * (end - start)
                for start, end in zip(span.stations[:-1], span.stations[1:], strict=True)
            ]
        )
        ec = sections[0].ec
        fixed = ("j" if free[0] else "i") if cantilever else ""

        def shape(moments: np.ndarray) -> tuple[np.ndarray, float]:
            ie = max(inertia(moments), 1e-9 * sections[0].gross[0])
            return service.deflected_shape(x, moments.ravel() / (ec * ie), fixed), ie

        share = settings.sustained_live
        at_dead, out.ie_dead = shape(dead)
        at_total, out.ie_total = shape(total)
        sustained, _ = shape(dead + share * live)
        out.ig = sections[0].gross[0]
        out.long_term_factor = service.long_term_factor(
            service.time_factor(settings.months), sections[0].compression_ratio
        )
        out.dead = float(np.max(np.abs(at_dead)))
        immediate = at_total - at_dead
        out.live = float(np.max(np.abs(immediate)))
        out.long_term = float(np.max(np.abs(out.long_term_factor * sustained + immediate)))
        # Table 24.2.2, note 1: a cantilever counts twice its projection.
        reference = span.length * (2.0 if cantilever else 1.0)
        out.live_limit = reference / settings.live_divisor
        out.long_term_limit = reference / settings.long_term_divisor
        for (k, s, sag), section in zip(places, sections, strict=True):
            crack = self._crack(span, k, s, sag, section, float(abs(total[k, s])))
            if crack is not None:
                out.cracks.append(crack)
        if any(c.skin for c in out.cracks):
            out.notes.append(
                "Deeper than 900 mm: skin reinforcement on both side faces over the half next "
                "to the tension face (9.7.2.3)."
            )
        return out

    def _crack(
        self, span: BeamSpan, k: int, s: int, sagging: bool, section: ServiceSection, moment: float
    ) -> CrackCheck | None:
        """Table 24.3.2 for the layer of bars closest to the tension face."""
        if not section.bars:
            return None
        eid, fraction = self._at(span, k, s)
        member, rc = self.frame.members[eid], self._rc(eid, fraction)
        geometry = member.geometry
        up = 1.0 if member.local_y[2] >= 0.0 else -1.0
        side = -up if sagging else up  # the local y of the tension face
        to_face = geometry.h / 2.0 - side * (rc.bars[:, 0] - geometry.yc)
        radius = np.sqrt(rc.bars[:, 2] / math.pi)
        nearest = int(np.argmin(to_face - radius))
        layer = to_face <= to_face[nearest] + radius[nearest]
        across = np.sort(rc.bars[layer, 1])
        # 24.3.3: a single bar takes the whole width of the face.
        spacing = float(np.max(np.diff(across))) if len(across) > 1 else geometry.b
        if isinstance(geometry, CircGeometry):  # around the ring, not along a flat face
            spacing = round_bar_gap(geometry, 2.0 * float(radius[nearest]), len(rc.bars))
        fs = section.steel_stress(moment)
        if self.settings.fs_two_thirds:
            fs = 2.0 / 3.0 * rc.fy
        cover = float(to_face[nearest] - radius[nearest])
        limit = service.crack_spacing_limit(fs / rc.mpa, cover / self.mm) * self.mm
        skin = False
        if geometry.h > service.SKIN_DEPTH_MM * self.mm:
            half = np.sort(to_face[to_face <= geometry.h / 2.0])
            gaps = np.diff(np.append(half, geometry.h / 2.0))
            skin = float(np.max(gaps, initial=0.0)) > limit
        return CrackCheck(
            "bottom" if sagging else "top", eid, moment, fs, spacing, limit, skin=skin
        )


@dataclass
class ServiceFields:
    """The dead and live cases, and the diagrams of each."""

    dead: list[int]
    live: list[int]
    by_case: dict[int, Any]


def service_fields(
    project: Any, results: Mapping[int, Any], settings: ConcreteServiceability
) -> ServiceFields:
    dead, live = service_cases(project, results, settings)
    return ServiceFields(
        dead, live, {cid: static_field(project, results[cid]) for cid in (*dead, *live)}
    )


def concrete_service_check(
    project: Any,
    results: Mapping[int, Any],
    settings: DesignSettings | None = None,
    *,
    fields: ServiceFields | None = None,
) -> ServiceReport:
    """Deflections and crack control of every beam (rectangle, T, L or circle) bent in its depth.

    ``fields`` are the moments when they are already known (:func:`service_fields`).
    """
    concrete = (settings or DesignSettings()).concrete or ConcreteDesign()
    chosen = concrete.serviceability or ConcreteServiceability()
    report = ServiceReport(code=concrete.code)
    if fields is None:
        fields = service_fields(project, results, chosen)
    dead, live = fields.dead, fields.live
    names = {c.id: c.name for c in project.analyses}
    if not dead and not live:
        report.notes.append(
            "No dead or live static case with results: run them, or choose them by hand."
        )
        return report
    report.dead = [names[c] or f"#{c}" for c in dead]
    report.live = [names[c] or f"#{c}" for c in live]
    frame = rc_frame(project, concrete)
    checker = _Checker(project, concrete, frame, fields.by_case, dead, live)
    left_out = False
    for span in beam_spans(project, frame):
        members = [frame.members[eid] for eid in span.elements]
        if any(abs(float(m.local_y[2])) < 0.9 for m in members):
            left_out = True
            continue
        found = checker.check(span)
        if found is not None:
            report.spans.append(found)
    if left_out:
        report.notes.append("Beams whose depth is not vertical are not checked.")
    return report


__all__ = [
    "BeamService",
    "BeamSpan",
    "CrackCheck",
    "ServiceFields",
    "ServiceReport",
    "beam_spans",
    "concrete_service_check",
    "deflection_scale",
    "service_cases",
    "service_fields",
    "service_role",
]
