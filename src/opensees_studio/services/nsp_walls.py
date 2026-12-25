"""Structural walls and coupling beams on a pushover: ACI 369.1-22 Chapter 7.

The walls and the coupling beams are those of Design → Concrete Walls, of bars or of
shells. At the target step, for each storey of a wall:

- **What controls** (Table 7.3.2a): ``VMCult`` is the storey's shear with every shear of
  the wall scaled until its most demanded section reaches ``MCult = 1.15 MCy``; ``VCE`` the
  less of the shear strength of ACI 318 18.10.4 and the shear friction of 22.9 (a roughened
  joint, μ = 1), without φ. ``VCE / VMCult`` of 1 or more is a wall controlled by flexure.
- **Flexure**: the *total* rotation over ``lp = min(lw / 2, storey height)`` from each end of
  the storey, against Table 7.4.1.1.1a or b. The analysis gives the rotation between two
  stations at least ``lp`` apart; the elastic rotation of what lies beyond ``lp`` (EI of
  Table 3.1.2.2.4) is taken off, and the more demanded end is listed.
- **Shear**: the storey drift against Table 7.4.1.1.2.
- **Force-controlled**: web steel under 0.001, or a wall controlled by shear with more than
  0.15 Ag f'c. The forces over the lower-bound strengths decide.

A coupling beam is controlled by flexure where ``2 My / ln`` is at most its shear strength:
its plastic end rotation goes to Table 7.6.2a, otherwise the chord rotation to 7.6.2b. No Qt.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from opensees_studio.core.design import aci318_coupling as coupling
from opensees_studio.core.design import aci318_ordinary_walls as ordinary
from opensees_studio.core.design import aci318_walls as walls
from opensees_studio.core.design import aci369
from opensees_studio.core.design import aci369_components as tables
from opensees_studio.core.design.aci318_ch18 import nominal_moment
from opensees_studio.core.design.aisc342 import HingeLimits, plastic_rotation
from opensees_studio.core.design.wall_model import CouplingBeam, WallPier, WallSection
from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.sections.concrete import bar_size
from opensees_studio.core.wall_segments import WallCut, WallSegment
from opensees_studio.services.nsp_component import (
    FORCE_CONTROLLED,
    TARGET,
    ComponentState,
    TargetState,
    force_controlled,
)
from opensees_studio.services.wall_members import (
    Actions,
    BeamSpan,
    WallMember,
    beam_spans,
    wall_members,
)

#: Modulus of the bars, MPa.
ES_MPA = 200_000.0
_NOW = {TARGET: 1.0}


@dataclass(frozen=True)
class _Motion:
    """How one cut moves in the plane of the wall."""

    move: np.ndarray
    turn: float
    """About axis 3 = 1 x 2."""


@dataclass(frozen=True)
class _Station:
    z: float
    motion: _Motion
    at: Actions


def _cut_motion(state: TargetState, segment: WallSegment, cut: WallCut) -> _Motion:
    """The plane that fits the joints of a cut of shells: its mean move and its slope."""
    elements = {e.id: e for e in state.project.elements if e.id in dict(cut.members)}
    nodes = sorted({elements[eid].nodes[k] for eid, at in cut.members for k in at})
    along, across = (np.asarray(segment.axes[k]) for k in (0, 1))
    moves = np.array([state.motion(n)[0] for n in nodes])
    place = np.array([float((state.coords[n] - np.asarray(cut.centre)) @ across) for n in nodes])
    slope = 0.0
    if np.ptp(place) > 0.0:
        slope = float(np.polyfit(place, moves @ along, 1)[0])
    return _Motion(moves.mean(axis=0), -slope)


def _frame_plane(
    state: TargetState, element: Any, in_plane: str
) -> tuple[np.ndarray, np.ndarray] | None:
    """Axes 2 (in the plane of the wall) and 3 of a frame member."""
    i, j = (state.coords[n].tolist() for n in element.nodes[:2])
    angle = float(getattr(element, "local_axis_angle", 0.0) or 0.0)
    axes = frame_local_axes(state.project.ndm, i, j, angle)
    if axes is None:
        return None
    across = axes[1] if in_plane == "M3" else axes[2]
    return across, np.cross(axes[0], across)


def _node_motion(state: TargetState, node: int, about: np.ndarray) -> _Motion:
    move, turn = state.motion(node)
    return _Motion(move, float(turn @ about))


# ───────────────────────────── walls ─────────────────────────────
@dataclass
class _Wall:
    """The pieces of one wall, their stations from the base up and what it is made of."""

    state: TargetState
    pier: WallPier
    """With the expected strengths."""
    pieces: list[WallMember]
    line: list[_Station]
    spans: list[tuple[int, int]]
    """First and last station of each piece."""
    across: list[np.ndarray]
    """The horizontal axis of each piece."""

    @property
    def fyt(self) -> float:
        return self.pier.fyt or self.pier.fy

    @property
    def height(self) -> float:
        return self.pieces[-1].top - self.pieces[0].bottom


def _strengths(state: TargetState, pier: WallPier) -> tuple[WallPier, WallPier]:
    """``pier`` with the expected strengths of 7.2.1 and with the lower-bound ones."""

    def times(concrete: float, vertical: float, horizontal: float) -> WallPier:
        return pier.model_copy(
            update={
                "fc": pier.fc * concrete,
                "fy": pier.fy * vertical,
                "fyt": (pier.fyt or pier.fy) * horizontal,
            }
        )

    c, v, h = aci369.EXPECTED_CONCRETE, tables.EXPECTED_WALL_STEEL, aci369.EXPECTED_STEEL
    if state.choices.nominal_strengths:
        return times(c, v, h), pier
    return pier, times(1.0 / c, 1.0 / v, 1.0 / h)


def _pieces(state: TargetState, pier: WallPier) -> tuple[list[WallMember], list[str]]:
    return wall_members(
        state.project,
        pier,
        state.demands,
        state.shells,
        fy=pier.fy,
        es=pier.es or ES_MPA * state.mpa,
        units=state.project.meta.units,
        mpa=state.mpa,
    )


def _wall(state: TargetState, pier: WallPier, pieces: list[WallMember]) -> _Wall:
    wall = _Wall(state, pier, pieces, [], [], [])
    segments = {s.key: s for s in state.shells.segments}
    elements = {e.id: e for e in state.project.elements}
    inside = [n for m in pieces for n in (m.bottom_node, m.top_node)]
    for member in pieces:
        read = member.read(_NOW)
        first = len(wall.line)
        if pier.pier_label:
            segment = segments[member.key]
            wall.across.append(np.asarray(segment.axes[1]))
            for cut, at in zip(segment.cuts, read, strict=True):
                motion = _cut_motion(state, segment, cut)
                wall.line.append(_Station(float(cut.centre[2]), motion, at))
        else:
            plane = _frame_plane(state, elements[member.key], pier.in_plane)
            assert plane is not None, "a wall member has a length"
            wall.across.append(plane[0])
            for node, z, at in (
                (member.bottom_node, member.bottom, read[0]),
                (member.top_node, member.top, read[-1]),
            ):
                # A lumped hinge at the base turns between its two joints.
                if member is pieces[0] and node == member.bottom_node:
                    node = state.beyond_hinge(node, inside)
                wall.line.append(_Station(z, _node_motion(state, node, plane[1]), at))
        wall.spans.append((first, len(wall.line) - 1))
    return wall


def _yield_moment(member: WallMember, at: Actions) -> float:
    """``MCy``: the flexural strength without φ at the station's axial force."""
    return nominal_moment(member.curve, at.pu, at.side)


def _inertia(member: WallMember) -> float:
    y, area = member.section.concrete[:, 0], member.section.concrete[:, 2]
    centre = float(area @ y) / float(area.sum())
    return float(area @ (y - centre) ** 2)


def _stiffness(state: TargetState, member: WallMember) -> float:
    modulus = 4700.0 * math.sqrt(member.section.fc / state.mpa) * state.mpa
    return tables.WALL_STIFFNESS * modulus * _inertia(member)


def _elastic_turn(near: float, far: float, start: float, length: float, ei: float) -> float:
    """``∫ M / EI`` from ``start`` to ``length`` of a moment that goes from near to far."""
    s = np.linspace(start, length, 41)
    m = near + (far - near) * s / length
    return float(np.sum((m[1:] + m[:-1]) / 2.0 * np.diff(s))) / ei


def _hinge_rotation(wall: _Wall, index: int, up: bool, lp: float) -> tuple[float, float]:
    """``(rotation, θy)`` over ``lp`` from an end of piece ``index``."""
    member = wall.pieces[index]
    start = wall.spans[index][0 if up else 1]
    here = wall.line[start]
    step = 1 if up else -1
    stop = start
    while 0 <= stop + step < len(wall.line):
        stop += step
        if abs(wall.line[stop].z - here.z) >= lp * (1.0 - 1e-6):
            break
    there = wall.line[stop]
    length = abs(there.z - here.z)
    my = _yield_moment(member, here.at)
    ei = _stiffness(wall.state, member)
    theta_y = my * lp / ei
    share = min(abs(here.at.mu) / my, 1.0) if my > 0.0 else 1.0
    total = abs(there.motion.turn - here.motion.turn)
    if length > lp:
        sense = -1.0 if here.at.mu < 0.0 else 1.0
        near = min(abs(here.at.mu), my)
        far = max(-my, min(sense * there.at.mu, my))
        total -= _elastic_turn(near, far, lp, length, ei)
    return max(total, theta_y * share), theta_y


def _capacity_scale(wall: _Wall) -> float:
    """``MCult / M`` at the section of the wall nearest to its strength.

    A wall with a section that tension leaves without flexural strength is past its
    strength already: its shears stay as the analysis gives them."""
    worst = 0.0
    for member, (first, last) in zip(wall.pieces, wall.spans, strict=True):
        for station in wall.line[first : last + 1]:
            my = _yield_moment(member, station.at)
            if my <= 0.0:
                return 1.0
            worst = max(worst, abs(station.at.mu) / my)
    return tables.ULTIMATE_OVER_YIELD / worst if worst > 0.0 else 1.0


def _shear_strength(wall: _Wall, member: WallMember, pier: WallPier, pu: float) -> float:
    """``VC``: the less of 18.10.4 and 22.9 (7.2.2 and 7.2.3), φ = 1, with ``pier``'s strengths."""
    state = wall.state
    lam = state.concrete.lam
    lw = member.spec.length
    rho_t = walls.web_ratios(member.spec, state.project.meta.units)[1]
    diagonal = walls.shear_strength(
        acv=member.acv,
        fc=pier.fc,
        rho_t=rho_t,
        fyt=pier.fyt or pier.fy,
        hw_lw=max(wall.height, member.top - member.bottom) / lw,
        lam=lam,
        mpa=state.mpa,
    )
    friction = walls.shear_friction(
        avf=member.section.steel_area,
        fy=pier.fy,
        nu=pu,
        ac=member.section.gross_area,
        fc=pier.fc,
        lam=lam,
        mpa=state.mpa,
    )
    return min(diagonal, friction / 0.75)  # without the φ of the design check


@dataclass(frozen=True)
class _Detail:
    """What 7.3.2 asks of the ends of a wall."""

    conforming: bool
    ash_ratio: float
    spacing_ratio: float


def _detail(wall: _Wall, spec: WallSection) -> _Detail:
    units, pier = wall.state.project.meta.units, wall.pier
    region = walls.boundary_region(spec)
    if not region or spec.tie is None or spec.tie_spacing is None:
        return _Detail(False, 0.0, math.inf)
    need, long, thick = walls.boundary_ash(spec, region, fc=pier.fc, fyt=wall.fyt, units=units)
    ash = min(long, thick) / need
    spacing = spec.tie_spacing / bar_size(spec.boundary_bar, units)[0]
    least = tables.wall_conforming_steel(pier.fc, pier.fy, wall.state.mpa)
    steel = walls.end_ratio(spec, units, region)
    conforming = spec.curtains >= 2 and steel >= least and ash >= 0.7 and spacing <= 8.0
    return _Detail(conforming, ash, spacing)


def _flexure_limits(
    wall: _Wall, member: WallMember, at: Actions, theta_y: float, shear: float, axial: float
) -> HingeLimits:
    state = wall.state
    c = walls.neutral_axis_depth(member.section, at.pu, at.side)
    if math.isnan(c):
        slenderness = math.inf
    else:
        slenderness = member.spec.length * c / member.compressed_width(at.side, c) ** 2
    detail = _detail(wall, member.spec)
    if detail.conforming:
        return tables.conforming_wall_limits(
            theta_y=theta_y,
            slenderness=slenderness,
            shear_ratio=tables.root_psi_ratio(shear, member.acv, wall.pier.fc, state.mpa),
            axial_ratio=axial,
            overlapping_hoops=state.choices.walls_overlapping_hoops,
        )
    return tables.nonconforming_wall_limits(
        theta_y=theta_y,
        slenderness=slenderness,
        axial_ratio=axial,
        ash_ratio=detail.ash_ratio,
        spacing_ratio=detail.spacing_ratio,
        rho_lw=walls.web_ratios(member.spec, state.project.meta.units)[0],
        boundary_ties=detail.ash_ratio > 0.0,
    )


def _strength_ratio(wall: _Wall, index: int, lower: WallPier, weak: WallMember) -> float:
    """The forces of a piece over its lower-bound strengths."""
    worst = 0.0
    first, last = wall.spans[index]
    for station in wall.line[first : last + 1]:
        at = station.at
        vc = _shear_strength(wall, weak, lower, at.pu)
        mc = nominal_moment(weak.curve, at.pu, at.side)
        worst = max(worst, abs(at.vu) / vc, abs(at.mu) / mc if mc > 0.0 else math.inf)
    return worst


def _wall_states(state: TargetState, given: WallPier) -> list[ComponentState]:
    expected, lower = _strengths(state, given)
    pieces, notes = _pieces(state, expected)
    state.notes += [f"{given.name}: {note}" for note in notes]
    if not pieces:
        return []
    wall = _wall(state, expected, pieces)
    scale = _capacity_scale(wall)
    weak: list[WallMember] = []
    out = []
    for k, member in enumerate(pieces):
        first, last = wall.spans[k]
        stations = wall.line[first : last + 1]
        base = wall.line[first].at
        area = member.section.gross_area
        axial = max(base.pu, 0.0) / (area * expected.fc)
        shear = max(abs(s.at.vu) for s in stations) * scale
        strength = min(_shear_strength(wall, member, expected, s.at.pu) for s in stations)
        ratio = shear / strength
        rho = walls.web_ratios(member.spec, state.project.meta.units)
        by_shear = ratio > 1.0
        common: dict[str, Any] = {
            "label": given.name,
            "axial_ratio": axial,
            "shear_ratio": ratio,
        }
        light = min(rho) < tables.MIN_WALL_RHO
        if light or (by_shear and axial > tables.MAX_SHEAR_WALL_AXIAL):
            weak = weak or _pieces(state, lower)[0]
            out.append(
                ComponentState(
                    where=member.label,
                    kind="Wall, light web steel" if light else "Wall, shear",
                    measure=FORCE_CONTROLLED,
                    value=_strength_ratio(wall, k, lower, weak[k]),
                    limits=force_controlled("7.3.2" if light else "7.4.1.1.2"),
                    **common,
                )
            )
            continue
        if by_shear:
            moved = wall.line[last].motion.move - wall.line[first].motion.move
            drift = abs(float(moved @ wall.across[k])) / (member.top - member.bottom)
            bars = member.section.bars
            tension = bars[:, 0] * base.side < 0.0
            unbalanced = float(bars[tension, 2].sum() - bars[~tension, 2].sum()) * expected.fy
            out.append(
                ComponentState(
                    where=member.label,
                    kind="Wall, shear",
                    measure="Storey drift ratio",
                    value=drift,
                    limits=tables.shear_wall_limits(axial + unbalanced / (area * expected.fc)),
                    **common,
                )
            )
            continue
        lp = min(member.spec.length / 2.0, member.top - member.bottom)
        ends = []
        for up, where in ((True, "bottom"), (False, "top")):
            at = wall.line[first if up else last].at
            rotation, theta_y = _hinge_rotation(wall, k, up, lp)
            ends.append(
                ComponentState(
                    where=f"{member.label}, {where}",
                    kind="Wall, flexure",
                    measure="Total rotation over lp [rad]",
                    value=rotation,
                    limits=_flexure_limits(wall, member, at, theta_y, shear, axial),
                    **common,
                )
            )
        out.append(max(ends, key=lambda s: s.demand))
    return out


def wall_states(state: TargetState) -> list[ComponentState]:
    """Every storey of every wall of the design settings."""
    return [row for pier in state.concrete.walls for row in _wall_states(state, pier)]


# ───────────────────────────── coupling beams ─────────────────────────────
def _span_motion(
    state: TargetState, beam: CouplingBeam, span: BeamSpan
) -> tuple[float, float, float] | None:
    """``(rotation at the left, at the right, chord)`` between the faces of the walls."""
    if beam.spandrel_label:
        segment = next(s for s in state.shells.segments if s.element_ids == span.element_ids)
        left, right = (_cut_motion(state, segment, c) for c in (segment.start, segment.end))
        across, length, reach = np.asarray(segment.axes[1]), segment.span, 0.0
    else:
        elements = {e.id: e for e in state.project.elements}
        members = [elements[e] for e in span.element_ids]
        count: dict[int, int] = {}
        for n in (n for e in members for n in e.nodes[:2]):
            count[n] = count.get(n, 0) + 1
        ends = [n for n, times in count.items() if times == 1]
        plane = _frame_plane(state, members[0], beam.in_plane)
        if len(ends) != 2 or plane is None:
            return None
        across, about = plane
        axis = np.cross(across, about)
        ends.sort(key=lambda n: float(state.coords[n] @ axis))
        left, right = (_node_motion(state, state.beyond_hinge(n, list(count)), about) for n in ends)
        length = float(np.linalg.norm(state.coords[ends[1]] - state.coords[ends[0]]))
        reach = max((length - span.ln) / 2.0, 0.0)
    # The faces move with the walls: rigidly from the joint to the end of the clear span.
    v_left = float(left.move @ across) + reach * left.turn
    v_right = float(right.move @ across) - reach * right.turn
    chord = (v_right - v_left) / (length - 2.0 * reach)
    return left.turn, right.turn, chord


def _span_state(state: TargetState, beam: CouplingBeam, span: BeamSpan) -> ComponentState | None:
    units, mpa = state.project.meta.units, state.mpa
    nominal = state.choices.nominal_strengths
    steel = aci369.EXPECTED_STEEL if nominal else 1.0
    fc = beam.fc * (aci369.EXPECTED_CONCRETE if nominal else 1.0)
    fy, fyt = beam.fy * steel, (beam.fyt or beam.fy) * steel
    h, bw, ln = span.height, span.width, span.ln
    turned = _span_motion(state, beam, span)
    if turned is None:
        state.notes.append(f"{span.name}: its members are not one line.")
        return None
    left, right, chord = turned
    detail: tables.CouplingDetail
    if beam.diagonal_bar is not None:
        if beam.alpha is not None:
            alpha = math.radians(beam.alpha)
        else:
            alpha = coupling.diagonal_angle(h, ln, beam.diagonal_offset or 0.1 * h)
        avd = beam.diagonal_bars * bar_size(beam.diagonal_bar, units)[1]
        vn = coupling.diagonal_strength(avd=avd, fy=fy, alpha=alpha, fc=fc, acw=bw * h, mpa=mpa)
        my, shear, by_shear, detail = vn * ln / 2.0, vn, False, "diagonal"
    else:
        if beam.longitudinal_bar is None:
            state.notes.append(f"{span.name}: give its longitudinal or diagonal bars.")
            return None
        db, area = bar_size(beam.longitudinal_bar, units)
        stirrup = bar_size(beam.stirrup, units) if beam.stirrup else (0.0, 0.0)
        d = h - beam.cover - stirrup[0] - db / 2.0
        pull = beam.longitudinal_bars * area * fy
        my = pull * (d - 0.5 * pull / (0.85 * fc * bw))
        spacing = beam.stirrup_spacing if beam.stirrup else None
        found = ordinary.beam_shear(
            av=beam.stirrup_legs * stirrup[1],
            fyt=fyt,
            s=spacing,
            d=d,
            bw=bw,
            fc=fc,
            lam=state.concrete.lam,
            mpa=mpa,
        )
        vn = found.vn
        needed = 2.0 * my / ln
        shear, by_shear = min(needed, vn), needed > vn
        tight = spacing is not None and spacing <= d / 3.0 and found.vs >= 0.75 * needed
        detail = "conforming" if tight else "nonconforming"
    ratio = tables.root_psi_ratio(shear, h * bw, fc, mpa)
    ends = max(abs(left - chord), abs(right - chord))
    if by_shear:
        value, measure = ends, "Chord rotation [rad]"
        limits = tables.coupling_shear_limits(detail, ratio)
    else:
        modulus = 4700.0 * math.sqrt(fc / mpa) * mpa
        inertia = bw * h**3 / 12.0
        theta_y = my * ln / (6.0 * tables.coupling_stiffness(ln / h) * modulus * inertia)
        moment = max(abs(at.mu) for at in span.read(_NOW))
        value = plastic_rotation(ends, moment, my, theta_y)
        measure = "Plastic rotation [rad]"
        limits = tables.coupling_flexure_limits(theta_y, detail, ratio)
    return ComponentState(
        label=span.name,
        where="",
        kind="Coupling beam, shear" if by_shear else "Coupling beam, flexure",
        axial_ratio=None,
        shear_ratio=2.0 * my / ln / vn,
        measure=measure,
        value=value,
        limits=limits,
    )


def coupling_states(state: TargetState) -> list[ComponentState]:
    """Every coupling beam of the design settings."""
    out = []
    for beam in state.concrete.coupling_beams:
        spans, notes = beam_spans(state.project, beam, state.demands, state.shells)
        state.notes += notes
        out += [found for s in spans if (found := _span_state(state, beam, s)) is not None]
    return out


__all__ = ["coupling_states", "wall_states"]
