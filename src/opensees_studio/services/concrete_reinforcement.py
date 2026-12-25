"""Design → Concrete Reinforcement (ACI 318-19): bars and stirrups of every RC member.

The demands are those of Design → Concrete Frame Check (the same load sets and
stations, :func:`services.concrete_design.load_set_demands`); the design is
:mod:`core.design.rc_design`. A horizontal member is a beam (bending about
local z, three zones along it), a vertical one a column (axial force with
biaxial bending, the end and middle stations); a sloping member is left alone.
Beams may be a rectangle, a T or an L; columns a rectangle or a circle.

The result is one ``RcBeamDetail`` or ``RcColumnDetail`` per member, which the
dialog saves in ``ConcreteDesign.members``; the frame check then reads those
bars instead of the section's.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Container, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from opensees_studio.core.design.aci318 import Check
from opensees_studio.core.design.aci318_ch18 import (
    moment_strengths,
    projection_factor,
    width_past_column,
)
from opensees_studio.core.design.rc_design import (
    BeamDemand,
    FaceDesign,
    SpecialColumn,
    SpecialFrame,
    design_beam,
    design_column,
)
from opensees_studio.core.design.rc_detail_model import (
    BarGroup,
    RcBeamDetail,
    RcColumnDetail,
)
from opensees_studio.core.design.rc_flanged import design_flanged_column, overhang_count
from opensees_studio.core.design.rc_round import design_round_beam, design_round_column
from opensees_studio.core.design.rc_shapes import CircGeometry
from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.units import UnitSystem, length_scale, stress_scale
from opensees_studio.core.warehouse import portable
from opensees_studio.services.concrete_design import (
    LoadSetDemands,
    column_slenderness,
    design_fibre_section,
    load_set_demands,
    rc_section,
    slenderness_notes,
    stirrups_of,
)
from opensees_studio.services.concrete_development import DevelopmentChecks
from opensees_studio.services.concrete_perimeter import (
    PerimeterBeams,
    perimeter_notes,
    perimeter_of,
)
from opensees_studio.services.rc_detail_sections import (
    bar,
    bar_catalog,
    detail_sections,
    positive_y_is_up,
    section_geometry,
    zone_of,
)
from opensees_studio.services.rc_frame_geometry import DIRECTIONS, RcFrame, rc_frame
from opensees_studio.services.steel_demands import _GRID

#: A member within this angle of the vertical is a column, of the horizontal a beam.
_TOLERANCE_DEG = 10.0


@dataclass
class RcDesignRow:
    """What the dialog, the report and the drawings show of one member."""

    element_id: int
    section: str
    kind: str
    detail: RcBeamDetail | RcColumnDetail | None
    status: str
    """``OK``, ``NG`` (the design could not satisfy a demand) or ``skipped``."""
    required: dict[str, float] = field(default_factory=dict)
    """Required steel per face and zone (beams) or the ratio of the bars (columns)."""
    notes: list[str] = field(default_factory=list)
    too_wide: bool = False
    """A beam past what its column allows (18.6.2.1(c)): more section does not cure it."""


@dataclass
class RcDesignReport:
    rows: list[RcDesignRow] = field(default_factory=list)
    load_sets: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def details(self) -> list[RcBeamDetail | RcColumnDetail]:
        return [r.detail for r in self.rows if r.detail is not None]

    def summary(self) -> str:
        designed = [r for r in self.rows if r.detail is not None]
        failing = [r for r in self.rows if r.status == "NG"]
        if not designed:
            return "No reinforced concrete member was designed."
        beams = sum(r.kind == "beam" for r in designed)
        wide = sum(r.too_wide for r in failing)
        return (
            f"{len(designed)} RC member(s) designed ({beams} beam(s), "
            f"{len(designed) - beams} column(s)); {len(failing) - wide} need a larger section."
            + (f" {wide} beam(s) are wider than their columns allow." if wide else "")
        )


def _orientation(project: Any, element: Any) -> str | None:
    i, j = (np.asarray(project.node(n).coords, dtype=float) for n in element.nodes[:2])
    axis = j - i
    length = float(np.linalg.norm(axis))
    if length <= 0.0:
        return None
    vertical = abs(float(axis[-1])) / length
    angle = math.degrees(math.asin(min(1.0, vertical)))
    if angle >= 90.0 - _TOLERANCE_DEG:
        return "column"
    if angle <= _TOLERANCE_DEG:
        return "beam"
    return None


def _group(face: FaceDesign, zone: int) -> BarGroup:
    name = face.bar.name if face.bar is not None else "—"
    return BarGroup(n=face.counts[zone], bar=name)


@dataclass
class _Member:
    element: Any
    name: str
    kind: str
    geometry: Any
    rc: Any
    rows: list[dict[str, np.ndarray]]
    extra: list[tuple[float, float, float]] = field(default_factory=list)
    """Minimum moments of a slender column (N, M3, M2), without shear or torsion."""
    failures: list[str] = field(default_factory=list)
    """Slenderness limits the column passes whatever its bars."""


@dataclass
class _Context:
    project: Any
    concrete: ConcreteDesign
    fyt: float
    mm: float
    beam_bars: list[Any]
    column_bars: list[Any]
    ties: list[Any]
    frame: RcFrame | None
    """The joints and clear spans, for a special moment frame only."""
    compatibility: bool = False
    """The torsion may drop to φTcr (22.7.3.2)."""
    perimeter: PerimeterBeams | None = None
    """The beams of 9.7.7.1(c), with ACI 318-25."""
    development: DevelopmentChecks | None = None
    """Whether the bars of a member develop at its joints."""
    beam_strengths: dict[int, dict[int, tuple[float, float]]] = field(default_factory=dict)
    """Special frames: (Mn sagging, Mn hogging) of each designed beam at each end node."""


def design_reinforcement(
    project: Any,
    results: Mapping[int, Any],
    settings: DesignSettings | None = None,
    *,
    demands: LoadSetDemands | None = None,
    only: Container[int] | None = None,
) -> RcDesignReport:
    """Design the bars and stirrups of every rectangular RC frame member.

    In a special moment frame (``ConcreteDesign.frame_system``) the beams go first,
    so the columns can be designed for the strong-column rule at their joints.
    ``demands`` are the forces when they are already known, such as those of the sections
    the cases ran with (``services.concrete_autosize``). ``only`` limits the design to those
    elements, and the beams that frame into them in a special frame.
    """
    settings = settings or DesignSettings()
    concrete = settings.concrete or ConcreteDesign()
    units: UnitSystem = project.meta.units
    report = RcDesignReport()
    if demands is None:
        demands = load_set_demands(project, results, settings)
    report.notes += demands.notes
    report.load_sets += demands.labels
    slender = column_slenderness(project, results, concrete, demands)
    beam_bars, column_bars, ties = bar_catalog(units)
    special = concrete.frame_system == "special"
    frame = rc_frame(project, concrete)
    context = _Context(
        project,
        concrete,
        stirrups_of(project, concrete).fyt,
        length_scale(UnitSystem.SI_MM_N, units),
        beam_bars,
        column_bars,
        ties,
        frame if special else None,
        concrete.torsion == "compatibility",
        perimeter_of(project, concrete),
        DevelopmentChecks(project, concrete, frame),
    )
    framed: set[int] = set()
    if only is not None and context.frame is not None:
        for joint in context.frame.joints.values():
            if any(c in only for c in (*joint.below, *joint.above)):
                framed.update(*joint.beams.values())
    sections = {s.id: s for s in project.sections}
    members: list[_Member] = []
    for element in project.elements:
        if not isinstance(element, FRAME_ELEMENT_CLASSES):
            continue
        fibre = design_fibre_section(project, sections.get(getattr(element, "section_id", -1)))
        if fibre is None:
            continue
        rc = rc_section(project, fibre, concrete)
        if rc is None:
            continue
        name = fibre.name or f"#{fibre.id}"
        kind = _orientation(project, element)
        if only is not None and element.id not in only and element.id not in framed:
            continue
        geometry = section_geometry(fibre)
        reason = (
            "the member is neither horizontal nor vertical"
            if kind is None
            else "the section is not a rectangle, a T, an L or a circle with bars"
            if geometry is None
            else "a circular beam is not designed for a special moment frame: 18.6 is for a web"
            if special and kind == "beam" and isinstance(geometry, CircGeometry)
            else "no load set with results"
            if not demands.alternatives
            else None
        )
        if reason is not None or kind is None or geometry is None:
            report.rows.append(
                RcDesignRow(element.id, name, kind or "—", None, "skipped", notes=[reason or ""])
            )
            continue
        if slender is None or not slender.covers(element.id):
            rows = [demands.values(alt, element.id) for _label, alt in demands.alternatives]
            members.append(_Member(element, name, kind, geometry, rc, rows))
            continue
        # The bars are not known yet: (EI)eff takes the concrete alone.
        own = [
            slender.demand(demands, alt, element.id, rc, bars=False)
            for _label, alt in demands.alternatives
        ]
        member = _Member(element, name, kind, geometry, rc, [o.values for o in own])
        member.extra = sorted({row for o in own for row in o.extra})
        failed = {(c.name, c.clause) for o in own for c in o.checks if c.ratio > 1.0}
        member.failures = [
            f"{check} over its limit ({clause}): the column is too slender"
            for check, clause in sorted(failed)
        ]
        members.append(member)
    for member in members:
        if member.kind == "beam":
            report.rows.append(_developed(context, member, _beam_row))
    for member in members:
        if member.kind == "column":
            report.rows.append(_developed(context, member, _column_row))
    report.rows.sort(key=lambda r: r.element_id)
    report.notes += slenderness_notes(slender)
    report.notes += perimeter_notes(project, concrete, context.perimeter)
    fyt_mpa = context.fyt * stress_scale(units, UnitSystem.SI_MM_N)
    report.notes.append(
        f"Stirrup and tie yield fyt = {fyt_mpa:g} MPa; beam zones: the quarters at each end "
        "and the middle half; "
        + (
            "special moment frame (ACI 318-19 Chapter 18): capacity shear, end hoops, "
            "18.6.3.2, column confinement and the strong-column rule at every joint with a "
            "column above."
            if special
            else "the special-frame detailing of ACI 318 Chapter 18 is not applied."
        )
    )
    return report


def _length(project: Any, element: Any) -> float:
    coords = {n.id: n.coords for n in project.nodes}
    i, j = element.nodes[0], element.nodes[1]
    return math.dist(coords[i], coords[j])


def _developed(
    context: _Context, member: _Member, design: Callable[[_Context, _Member], RcDesignRow]
) -> RcDesignRow:
    """The design of ``member`` with bars that develop at its joints.

    When they do not, the design goes again without the largest size; if no size does it,
    the bars that come closest stay and the row is NG, with a note.
    """
    checks = context.development
    best: tuple[float, RcDesignRow, dict[int, tuple[float, float]] | None] | None = None
    worst: Check | None = None
    eid = member.element.id
    trial = context
    while True:
        row = design(trial, member)
        if row.detail is None or checks is None:
            break
        found, notes = checks.member_checks(row.detail, member.rows)
        row.notes += notes
        governing = max(found, key=lambda c: c.ratio, default=None)
        ratio = governing.ratio if governing is not None else 0.0
        if best is None or ratio < best[0]:
            best, worst = (ratio, row, context.beam_strengths.get(eid)), governing
        if ratio <= 1.0:
            break
        used = _largest_bar(row.detail, context.project.meta.units)
        smaller = [
            [b for b in group if b.diameter < used - 1e-9]
            for group in (trial.beam_bars, trial.column_bars)
        ]
        if not smaller[0 if member.kind == "beam" else 1]:
            break
        trial = replace(trial, beam_bars=smaller[0], column_bars=smaller[1])
    if best is None:
        return row
    ratio, row, strengths = best
    if strengths is not None:
        context.beam_strengths[eid] = strengths
    if ratio > 1.0 and worst is not None:
        row.status = "NG"
        row.notes.append(
            f"no bar size develops at its joints ({worst.clause}): enlarge the column or the "
            "beam the bars end in, or anchor them with heads"
        )
    return row


def _largest_bar(detail: RcBeamDetail | RcColumnDetail, units: UnitSystem) -> float:
    if isinstance(detail, RcColumnDetail):
        return bar(detail.bar, units).diameter
    return max(bar(g.bar, units).diameter for g in (*detail.top, *detail.bottom) if g.n)


def _round_beam_row(context: _Context, member: _Member) -> RcDesignRow:
    """A circular beam: one ring of bars for every station, and its hoops."""
    element, geometry = member.element, member.geometry
    points = {
        (float(v["N"][k]), -float(v["M3"][k]), float(v["M2"][k]), abs(float(v["T"][k])))
        for v in member.rows
        for k in range(len(_GRID))
    }
    shear, twist = [0.0, 0.0], [0.0, 0.0]
    for v in member.rows:
        for k, station in enumerate(_GRID):
            middle = int(zone_of(float(station)) == 1)
            shear[middle] = max(shear[middle], math.hypot(float(v["V2"][k]), float(v["V3"][k])))
            twist[middle] = max(twist[middle], abs(float(v["T"][k])))
    beam = design_round_beam(
        member.rc,
        geometry,
        np.asarray(sorted(points), dtype=float),
        (shear[0], shear[1]),
        fyt=context.fyt,
        mm=context.mm,
        bars=context.beam_bars,
        hoops=context.ties,
        lam=context.concrete.lam,
        torsion=(twist[0], twist[1]),
        compatibility=context.compatibility,
        perimeter=context.perimeter is not None and context.perimeter.at_support(element.id),
    )
    detail: RcBeamDetail | None = None
    required = {"ratio": portable(beam.ratio)} if math.isfinite(beam.ratio) else {}
    if beam.ok and beam.bar is not None and beam.hoop is not None:
        half = BarGroup(n=beam.n // 2, bar=beam.bar.name)
        detail = RcBeamDetail(
            element_id=element.id,
            top=(half, half, half),
            bottom=(half, half, half),
            top_is_positive_y=positive_y_is_up(context.project, element),
            cover=portable(geometry.cover),
            stirrup=beam.hoop.name,
            spacing_end=portable(beam.spacing_end or 75.0 * context.mm),
            spacing_middle=portable(beam.spacing_middle or 75.0 * context.mm),
            end_length=portable(2.0 * geometry.diameter),
            n_round=beam.n,
        )
    status = "OK" if beam.ok else "NG"
    return RcDesignRow(element.id, member.name, "beam", detail, status, required, beam.notes)


def _beam_row(context: _Context, member: _Member) -> RcDesignRow:
    if isinstance(member.geometry, CircGeometry):
        return _round_beam_row(context, member)
    project, mm = context.project, context.mm
    element, geometry, rc = member.element, member.geometry, member.rc
    m_pos, m_neg, shear, twist = [0.0] * 3, [0.0] * 3, [0.0] * 3, [0.0] * 3
    gravity = 0.0
    for values in member.rows:
        for k, station in enumerate(_GRID):
            zone = zone_of(float(station))
            m = -float(values["M3"][k])  # compression on +y when positive
            if m > 0.0:
                m_pos[zone] = max(m_pos[zone], m)
            else:
                m_neg[zone] = max(m_neg[zone], -m)
            shear[zone] = max(shear[zone], abs(float(values["V2"][k])))
            twist[zone] = max(twist[zone], abs(float(values["T"][k])))
        # The part of the shear that changes along the span is the gravity load's.
        gravity = max(gravity, abs(float(values["V2"][0]) - float(values["V2"][-1])) / 2.0)
    up = positive_y_is_up(project, element)
    special = (
        SpecialFrame(up, context.frame.beam_clear_span(element.id), gravity)
        if context.frame is not None and element.id in context.frame.members
        else None
    )
    beam = design_beam(
        rc,
        geometry,
        BeamDemand(tuple(m_pos), tuple(m_neg), tuple(shear), tuple(twist)),  # type: ignore[arg-type]
        fyt=context.fyt,
        mm=mm,
        bars=_special_bars(context, element) if special is not None else context.beam_bars,
        stirrups=context.ties,
        lam=context.concrete.lam,
        special=special,
        compatibility=context.compatibility,
        perimeter=context.perimeter is not None and context.perimeter.at_support(element.id),
    )
    top, bottom = (beam.plus_y, beam.minus_y) if up else (beam.minus_y, beam.plus_y)
    detail: RcBeamDetail | None = None
    if beam.ok:
        detail = RcBeamDetail(
            element_id=element.id,
            top=(_group(top, 0), _group(top, 1), _group(top, 2)),
            bottom=(_group(bottom, 0), _group(bottom, 1), _group(bottom, 2)),
            top_is_positive_y=up,
            cover=portable(geometry.cover),
            stirrup=beam.stirrups_end.bar.name,
            legs=max(beam.stirrups_end.legs, beam.stirrups_middle.legs),
            spacing_end=portable(beam.stirrups_end.spacing or 75.0 * mm),
            spacing_middle=portable(beam.stirrups_middle.spacing or 75.0 * mm),
            # The end stirrups were chosen for the end quarter's shear: they run at
            # least that far (2 h of 18.6.4.1 when longer).
            end_length=portable(max(beam.end_length, _length(project, element) / 4.0)),
            side=BarGroup(n=beam.side[1], bar=beam.side[0].name) if beam.side else None,
        )
        if special is not None:
            sections = detail_sections(rc, geometry, detail, project.meta.units)
            ends = {element.nodes[0]: sections[0], element.nodes[1]: sections[2]}
            context.beam_strengths[element.id] = {
                node: _sag_hog(moment_strengths(section), up) for node, section in ends.items()
            }
    required = {
        f"{face} {zone}": portable(design.required[k])
        for face, design in (("top", top), ("bottom", bottom))
        for k, zone in enumerate(("i", "middle", "j"))
    }
    if beam.capacity_shear is not None:
        required["Ve"] = portable(beam.capacity_shear)
    if beam.torsion is not None:
        required["Al"] = portable(max(z.al for z in beam.torsion))
        required["At/s"] = portable(max(z.at_s for z in beam.torsion))
    notes = beam.notes + top.notes + bottom.notes
    if beam.torsion is not None:
        notes.append("torsion over the threshold: closed stirrups and longitudinal bars for it")
    too_wide = False
    if special is not None and context.frame is not None:
        factor = projection_factor(context.concrete.latest_edition)
        wide = width_past_column(geometry.b, context.frame.beam_width_limit(element.id, factor))
        if wide is not None and wide.ratio > 1.0 + 1e-9:
            too_wide = True
            notes.append("wider than its column allows (18.6.2.1(c)): narrow the beam")
    status = "OK" if beam.ok and not too_wide else "NG"
    return RcDesignRow(
        element.id, member.name, "beam", detail, status, required, sorted(set(notes)), too_wide
    )


def _special_bars(context: _Context, element: Any) -> list[Any]:
    """Beam bars of a special frame: 16 mm and up (the end hoops go at 6 db of the
    smallest), and no larger than 1/20 of the column depth at either end (18.8.2.3)."""
    frame = context.frame
    assert frame is not None
    beam = frame.members[element.id]
    depths = [
        frame.members[c].joint_depth(beam.axis)
        for node in element.nodes[:2]
        if (joint := frame.joints.get(node)) is not None
        for c in joint.below + joint.above
    ]
    largest = min(depths, default=float("inf")) / 20.0
    chosen = [b for b in context.beam_bars if 15.0 * context.mm <= b.diameter <= largest + 1e-9]
    return chosen or context.beam_bars


def _sag_hog(pair: tuple[float, float], top_is_plus_y: bool) -> tuple[float, float]:
    return pair if top_is_plus_y else (pair[1], pair[0])


def _beam_moments_at(context: _Context, node: int, direction: str) -> float:
    """ΣMnb of the beams of ``direction`` at joint ``node``, the worse sway sense."""
    frame = context.frame
    assert frame is not None
    joint = frame.joints.get(node)
    if joint is None:
        return 0.0
    axis = DIRECTIONS[direction]
    here = np.asarray(context.project.node(node).coords, dtype=float)
    sense_a = sense_b = 0.0
    for beam_id in joint.beams[direction]:
        strengths = context.beam_strengths.get(beam_id, {}).get(node)
        if strengths is None:
            continue
        sag, hog = strengths
        beam = frame.members[beam_id]
        other = beam.element.nodes[1] if beam.element.nodes[0] == node else beam.element.nodes[0]
        side = float((np.asarray(context.project.node(other).coords, dtype=float) - here) @ axis)
        # Swaying one way, the beam on the negative side hogs where the other sags.
        if side < 0.0:
            sense_a, sense_b = sense_a + hog, sense_b + sag
        else:
            sense_a, sense_b = sense_a + sag, sense_b + hog
    return max(sense_a, sense_b)


def _special_column(context: _Context, element_id: int) -> tuple[SpecialColumn, list[str]]:
    frame = context.frame
    assert frame is not None
    column = frame.members[element_id]
    need: dict[str, float] = {}
    notes: list[str] = []
    for node in frame.column_ends(element_id):
        joint = frame.joints.get(node)
        if joint is None or not joint.above or not joint.below:
            continue  # a footing, or the roof: no column above (18.7.3.2 not applied)
        columns = len(joint.above) + len(joint.below)
        for direction in ("X", "Y"):
            beams = _beam_moments_at(context, node, direction)
            if beams <= 0.0:
                continue
            axis = column.curve_for(DIRECTIONS[direction])
            need[axis] = max(need.get(axis, 0.0), 1.2 * beams / columns)
    if any(not frame.joints[n].above for n in frame.column_ends(element_id)[1:]):
        notes.append("top storey: the strong-column rule is not applied at the roof joint")
    return SpecialColumn(frame.column_clear_height(element_id), need), notes


def _round_row(context: _Context, member: _Member) -> RcDesignRow:
    """A circular column: the resultant moment and shear at both ends and the middle."""
    last = len(_GRID) - 1
    points = {
        (float(v["N"][k]), -float(v["M3"][k]), float(v["M2"][k]), abs(float(v["T"][k])))
        for v in member.rows
        for k in (0, last // 2, last)
    } | {(n, -m3, m2, 0.0) for n, m3, m2 in member.extra}
    ends = [(v, k) for v in member.rows for k in (0, last)]
    special: SpecialColumn | None = None
    placed: list[str] = []
    if context.frame is not None and member.element.id in context.frame.members:
        special, placed = _special_column(context, member.element.id)
    column = design_round_column(
        member.rc,
        member.geometry,
        np.asarray(sorted(points), dtype=float),
        (
            max(math.hypot(float(v["V2"][k]), float(v["V3"][k])) for v, k in ends),
            max(0.0, min(float(v["N"][k]) for v, k in ends)),
        ),
        fyt=context.fyt,
        mm=context.mm,
        bars=context.column_bars,
        ties=context.ties,
        lam=context.concrete.lam,
        torsion=max(abs(float(v["T"][k])) for v, k in ends),
        compatibility=context.compatibility,
        special=special,
    )
    detail = None
    ok = column.ok and not member.failures
    if column.bar is not None and ok:
        detail = RcColumnDetail(
            element_id=member.element.id,
            bar=column.bar.name,
            n_top=2,
            n_side=0,
            n_round=column.n_top,
            spiral=member.rc.transverse == "spiral",
            cover=portable(member.geometry.cover),
            tie=column.ties.bar.name,
            spacing=portable(column.ties.spacing or 75.0 * context.mm),
            spacing_end=portable(column.end_spacing) if column.end_spacing else None,
            end_length=portable(column.end_length) if column.end_length else None,
        )
    required = {"ratio": portable(column.ratio), "rho": portable(column.rho)}
    if special is not None:
        required.update({f"Mn,min {k}": portable(v) for k, v in special.min_moment.items()})
    return RcDesignRow(
        member.element.id,
        member.name,
        "column",
        detail,
        "OK" if ok else "NG",
        required,
        column.notes + member.failures + placed,
    )


def _flanged_row(context: _Context, member: _Member) -> RcDesignRow:
    """A T or L column, by the interaction surface of its section."""
    last, geometry, eid = len(_GRID) - 1, member.geometry, member.element.id
    points = {
        (float(v["N"][k]), -float(v["M3"][k]), float(v["M2"][k]), abs(float(v["T"][k])))
        for v in member.rows
        for k in (0, last // 2, last)
    } | {(n, sign * m3, m2, 0.0) for n, m3, m2 in member.extra for sign in (1.0, -1.0)}
    ends = [(v, k) for v in member.rows for k in (0, last)]
    special: SpecialColumn | None = None
    placed: list[str] = []
    if context.frame is not None and eid in context.frame.members:
        special, placed = _special_column(context, eid)
    column = design_flanged_column(
        member.rc,
        geometry,
        np.asarray(sorted(points), dtype=float),
        (
            max(abs(float(v["V2"][k])) for v, k in ends),
            max(abs(float(v["V3"][k])) for v, k in ends),
            max(0.0, min(float(v["N"][k]) for v, k in ends)),
        ),
        fyt=context.fyt,
        mm=context.mm,
        bars=context.column_bars,
        ties=context.ties,
        lam=context.concrete.lam,
        torsion=max(abs(float(v["T"][k])) for v, k in ends),
        compatibility=context.compatibility,
        special=special,
    )
    ok = column.ok and not member.failures
    detail = None
    if ok and column.bar is not None and column.ties is not None:
        detail = RcColumnDetail(
            element_id=eid,
            bar=column.bar.name,
            n_top=2,
            n_side=column.n_side,
            n_flange=column.n_flange,
            overhangs=2 if overhang_count(geometry) == 2 else 1,
            cover=portable(geometry.cover),
            tie=column.ties.bar.name,
            spacing=portable(column.ties.spacing or 75.0 * context.mm),
            spacing_end=portable(column.end_spacing) if column.end_spacing else None,
            end_length=portable(column.end_length) if column.end_length else None,
        )
    required = {"rho": portable(column.rho)}
    if math.isfinite(column.ratio):
        required["ratio"] = portable(column.ratio)
    if special is not None:
        required.update({f"Mn,min {k}": portable(v) for k, v in special.min_moment.items()})
    return RcDesignRow(
        eid,
        member.name,
        "column",
        detail,
        "OK" if ok else "NG",
        required,
        column.notes + member.failures + placed,
    )


def _column_row(context: _Context, member: _Member) -> RcDesignRow:
    if isinstance(member.geometry, CircGeometry):
        return _round_row(context, member)
    if member.geometry.flanged:
        return _flanged_row(context, member)
    mm = context.mm
    rows = member.rows
    last = len(_GRID) - 1
    points = [
        (float(v["N"][k]), -float(v["M3"][k]), float(v["M2"][k]), abs(float(v["T"][k])))
        for v in rows
        for k in (0, last // 2, last)
    ] + [(n, -m3, m2, 0.0) for n, m3, m2 in member.extra]
    v2 = max(abs(float(v["V2"][k])) for v in rows for k in (0, last))
    v3 = max(abs(float(v["V3"][k])) for v in rows for k in (0, last))
    nu = max(0.0, min(float(v["N"][k]) for v in rows for k in (0, last)))
    special: SpecialColumn | None = None
    notes: list[str] = []
    if context.frame is not None and member.element.id in context.frame.members:
        special, notes = _special_column(context, member.element.id)
    column = design_column(
        member.rc,
        member.geometry,
        np.asarray(sorted(set(points)), dtype=float),
        (v2, v3, nu),
        fyt=context.fyt,
        mm=mm,
        bars=context.column_bars,
        stirrups=context.ties,
        lam=context.concrete.lam,
        special=special,
        torsion=max(abs(float(v["T"][k])) for v in rows for k in (0, last)),
        compatibility=context.compatibility,
    )
    notes += member.failures
    ok = column.ok and not member.failures
    detail = (
        RcColumnDetail(
            element_id=member.element.id,
            bar=column.bar.name,
            n_top=column.n_top,
            n_side=column.n_side,
            cover=portable(member.geometry.cover),
            tie=column.ties.bar.name,
            legs=column.ties.legs,
            spacing=portable(column.ties.spacing or 75.0 * mm),
            legs_z=column.legs_z if column.legs_z != column.ties.legs else None,
            spacing_end=portable(column.end_spacing) if column.end_spacing else None,
            end_length=portable(column.end_length) if column.end_length else None,
        )
        if column.bar is not None and ok
        else None
    )
    required = {"ratio": portable(column.ratio), "rho": portable(column.rho)}
    if special is not None:
        required.update({f"Mn,min {k}": portable(v) for k, v in special.min_moment.items()})
    return RcDesignRow(
        member.element.id,
        member.name,
        "column",
        detail,
        "OK" if ok else "NG",
        required,
        column.notes + notes,
    )


def apply_design(settings: DesignSettings | None, report: RcDesignReport) -> DesignSettings:
    """``settings`` with the designed members in ``ConcreteDesign.members`` (others kept)."""
    base = settings or DesignSettings()
    concrete = base.concrete or ConcreteDesign()
    designed = {d.element_id for d in report.details}
    members = [m for m in concrete.members if m.element_id not in designed] + report.details
    members.sort(key=lambda m: m.element_id)
    return base.model_copy(update={"concrete": concrete.model_copy(update={"members": members})})
