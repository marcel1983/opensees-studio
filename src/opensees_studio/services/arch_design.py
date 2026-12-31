"""A vertically curved member of the project as Design Guide 33, Chapter 6, takes it. No Qt.

:func:`arch_check` reads the arch from the model: its form and rise, how its ends are
held, where it is braced out of its plane, and which flange is the inner one. The
strengths stay those of AISC 360 (:mod:`core.design.aisc360`): what changes are the
effective length factors, ``Cb``, the section moduli and the demands
(:meth:`ArchCheck.demands`). The equations are in :mod:`core.design.arch`.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from opensees_studio.core.design import arch
from opensees_studio.core.design.aisc360 import IShape, Method, Steel, squash_load
from opensees_studio.core.design.aisc360_shapes import RectHSS, RoundHSS
from opensees_studio.core.design.members import DesignMember
from opensees_studio.core.design.stability import tau_b
from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.number_format import format_number
from opensees_studio.core.units import labels_for

FIT = 0.02
"""A form is recognised when no joint is farther from it than this part of the rise."""

KI_NOTE = (
    "Arch, {form}, {ends} ends: in-plane K = {k} for H/Ls = {ratio} (Design Guide 33, Table 6-2)."
)
KO_NOTE = (
    "Arch: out-of-plane K = {k} over {length} {unit} along the arc between braces "
    "(Design Guide 33, Eq. 6-6)."
)
CB_NOTE = (
    "Arch: Cb is multiplied by {closing} where the moment compresses the inner flange and by "
    "{opening} where it compresses the outer one (Design Guide 33, Eq. 6-12)."
)
MOMENTS_NOTE = (
    "Arch: its in-plane moments are amplified by 1/(1 - a Pr/Pei) (Design Guide 33, Eq. 6-10), "
    "also when the analysis is already second-order."
)
LOCAL_NOTE = (
    "Arch: the in-plane section modulus is reduced to {k} of the straight member's by the local "
    "effects of the curvature (Design Guide 33, Section 6.7)."
)
WEB_NOTE = (
    "Arch bent about the minor axis: the local bending of the web by the curvature "
    "(Design Guide 33, Section 6.7.1) is not checked."
)
WIDE_NOTE = (
    "Arch: its out-of-plane braces are 180 degrees of arc or more apart, where Design Guide 33 "
    "gives it no buckling strength. Brace it out of its plane or enter K."
)
NO_KI = "Arch outside Table 6-2 of Design Guide 33: {reason} The in-plane K is the one entered."
SUPPORTS = "its two ends are not supports that hold it in its plane, so it can spread."
INTERMEDIATE = "it is held in its plane between its ends."
FORM = "it is neither a circular nor a parabolic arc."
RISE = "its rise-to-span ratio H/Ls is {ratio}; check snap-through with a second-order analysis."
SNAP = (
    "Ls/ri = {found} is under the {limit} of Table 6-1, so it can snap through; check "
    "it with a second-order analysis."
)


@dataclass(frozen=True)
class ArchCheck:
    """What the curvature changes in the check of one element of an arch."""

    in_plane_major: bool
    """The arch bends about the major axis of its shape (bent the hard way)."""
    in_plane: str
    """The moment component in the plane of the arch, ``"M2"`` or ``"M3"``."""
    out_of_plane: str
    shape: Any
    """The shape with the section moduli of Section 6.7."""
    k_in: float
    k_out: float
    length_in: float
    length_out: float
    closing_sign: float
    """Sign of the in-plane moment that compresses the inner flange."""
    cb_closing: float
    cb_opening: float
    segment: tuple[int, ...]
    """The elements between the out-of-plane braces around this one."""
    elements: tuple[int, ...]
    steel: Steel
    method: Method
    p_delta: bool
    """The settings ask for P-delta on 0.8 tau_b EI, as for a straight member."""

    @property
    def k_factors(self) -> tuple[float, float]:
        """K about the major and the minor axis."""
        return (self.k_in, self.k_out) if self.in_plane_major else (self.k_out, self.k_in)

    def cb(self, major_moment: Any, cb: Any) -> Any:
        """``Cbi`` where the major moment is ``major_moment`` (a number or an array)."""
        if not self.in_plane_major:
            return cb
        if isinstance(major_moment, np.ndarray):
            return np.where(
                major_moment * self.closing_sign >= 0.0,
                cb * self.cb_closing,
                cb * self.cb_opening,
            )
        closing = major_moment * self.closing_sign >= 0.0
        return cb * (self.cb_closing if closing else self.cb_opening)

    def _amplifier(self, pressed: float, inertia: float, k: float, length: float) -> float:
        rigidity = self.steel.E
        alpha = 1.0 if self.method == "LRFD" else 1.6
        if self.p_delta:
            pns = squash_load(self.shape, self.steel, self.method)
            rigidity *= 0.8 * tau_b(pressed, pns, alpha=alpha)
        critical = math.pi**2 * rigidity * inertia / (k * length) ** 2
        return arch.amplifier(pressed, critical, alpha=alpha)

    def demands(
        self, values: Mapping[str, np.ndarray], diagram: Callable[[str, int], np.ndarray]
    ) -> dict[str, np.ndarray]:
        """``values`` of one load set with the axial forces and moments of the guide.

        ``diagram(component, element id)`` is the same load set on another element.

        Section 6.5: the in-plane axial ratio takes the largest compression of the
        whole arch (``N_in``), the out-of-plane one that of the segment between
        braces (``N_out``; a station in tension keeps its own). Section 6.4.1: the
        in-plane moment is amplified with the arch's compression.
        """
        out = dict(values)
        peaks = {eid: max(0.0, -float(np.min(diagram("N", eid)))) for eid in self.elements}
        whole = max(peaks.values())
        part = max(peaks[eid] for eid in self.segment)
        n = values["N"]
        out["N_in"] = np.full_like(n, -whole) if whole > 0.0 else n
        out["N_out"] = np.where(n >= 0.0, n, -part)
        i_in, i_out = self.shape.Ix, self.shape.Iy
        if not self.in_plane_major:
            i_in, i_out = i_out, i_in
        if whole > 0.0:
            factor = self._amplifier(whole, i_in, self.k_in, self.length_in)
            out[self.in_plane] = values[self.in_plane] * factor
        if self.p_delta and part > 0.0:
            factor = self._amplifier(part, i_out, self.k_out, self.length_out)
            out[self.out_of_plane] = values[self.out_of_plane] * factor
        return out


@dataclass(frozen=True)
class _Line:
    """The arch as its bends: stations and points of the ends and of every bend."""

    stations: np.ndarray
    points: np.ndarray
    turns: np.ndarray
    """The turn at each point, 0 at the ends."""
    normal: np.ndarray

    def curvatures(self) -> np.ndarray:
        """Curvature of each piece, from the bends at its ends."""
        lengths = np.diff(self.stations)
        at = self.turns[1:-1] / (0.5 * (lengths[:-1] + lengths[1:]))
        padded = np.concatenate([at[:1], at, at[-1:]])
        out: np.ndarray = 0.5 * (padded[:-1] + padded[1:])
        return out

    def angle(self, start: float, end: float) -> float:
        """What the arc turns between two stations."""
        low = np.maximum(self.stations[:-1], start)
        high = np.minimum(self.stations[1:], end)
        return float(np.sum(self.curvatures() * np.maximum(0.0, high - low)))


def _line(member: DesignMember, coords: Mapping[int, np.ndarray]) -> _Line:
    points = [coords[n] for n in member.node_ids]
    along = [(b - a) / float(np.linalg.norm(b - a)) for a, b in itertools.pairwise(points)]
    keep, turns = [0], [0.0]
    normal = np.zeros(3)
    for k, (a, b) in enumerate(itertools.pairwise(along), start=1):
        cross = np.cross(a, b)
        turn = math.atan2(float(np.linalg.norm(cross)), float(a @ b))
        if turn > math.radians(0.5):
            keep.append(k)
            turns.append(turn)
            normal = normal + cross
    keep.append(len(points) - 1)
    turns.append(0.0)
    return _Line(
        np.array([member.stations[k] for k in keep]),
        np.array([points[k] for k in keep]),
        np.array(turns),
        normal / float(np.linalg.norm(normal)),
    )


def arch_form(points: np.ndarray, normal: np.ndarray) -> tuple[arch.Form, float] | None:
    """``(form, rise)`` of the arc through ``points``, None when it is neither form."""
    chord = points[-1] - points[0]
    span = float(np.linalg.norm(chord))
    if span <= 0.0:
        return None
    unit = chord / span
    up = np.cross(unit, normal)
    u = (points[1:-1] - points[0]) @ unit
    v = (points[1:-1] - points[0]) @ up
    if float(np.sum(v)) < 0.0:
        v = -v
    if float(np.min(v)) <= 0.0:
        return None
    # The circle through the ends whose centre is ``c`` under the chord, by least squares.
    c = float(np.sum(v * (u * span - u**2 - v**2)) / (2.0 * np.sum(v**2)))
    radius = math.hypot(span / 2.0, c)
    circle = np.max(np.abs(np.hypot(u - span / 2.0, v + c) - radius))
    shape = 4.0 * u * (span - u) / span**2
    height = float(np.sum(v * shape) / np.sum(shape**2))
    parabola = np.max(np.abs(v - height * shape))
    found: tuple[arch.Form, float] = (
        ("circular", radius - c) if circle <= parabola else ("parabolic", height)
    )
    return found if min(circle, parabola) <= FIT * found[1] else None


def _held(project: Any, node_id: int, normal: np.ndarray) -> tuple[bool, bool]:
    """Whether the support at a joint holds it in the plane of ``normal``, and its rotation."""
    restraint = next(n.restraint for n in project.nodes if n.id == node_id)
    moves = all(restraint[i] for i in range(3) if 1.0 - float(normal[i]) ** 2 > 1e-3)
    turns = all(restraint[3 + i] for i in range(3) if abs(float(normal[i])) > 0.03)
    return moves, turns


def _in_plane(
    project: Any,
    member: DesignMember,
    line: _Line,
    component: str,
    radius_of_gyration: float,
    whole: bool,
    elements: Mapping[int, Any],
) -> tuple[float | None, str]:
    """``Ki`` and its note, or None and why the guide gives none."""
    found = arch_form(line.points, line.normal)
    if found is None:
        return None, NO_KI.format(reason=FORM)
    if not whole:
        return None, NO_KI.format(reason=INTERMEDIATE)
    fixed = True
    for node_id, element_id in (
        (member.node_ids[0], member.element_ids[0]),
        (member.node_ids[-1], member.element_ids[-1]),
    ):
        moves, turns = _held(project, node_id, line.normal)
        if not moves:
            return None, NO_KI.format(reason=SUPPORTS)
        element = elements[element_id]
        releases = getattr(element, "releases", None)
        end = "i" if int(element.nodes[0]) == node_id else "j"
        fixed = fixed and turns and not (releases and component in releases.end(end).released)
    form, rise = found
    span = float(np.linalg.norm(line.points[-1] - line.points[0]))
    ratio = rise / span
    k = arch.in_plane_k(form, ratio, fixed=fixed)
    if k is None:
        return None, NO_KI.format(reason=RISE.format(ratio=format_number(ratio)))
    limit = arch.minimum_span_slenderness(ratio, fixed=fixed)
    if span / radius_of_gyration < limit:
        reason = SNAP.format(
            found=format_number(span / radius_of_gyration), limit=format_number(limit)
        )
        return None, NO_KI.format(reason=reason)
    ends = "fixed" if fixed else "pinned"
    return k, KI_NOTE.format(form=form, ends=ends, k=k, ratio=format_number(ratio))


def _local_effects(shape: Any, major: bool, steel: Steel, radius: float) -> tuple[Any, float]:
    """The shape with the moduli of Section 6.7, and the smallest factor on them."""
    if isinstance(shape, RoundHSS):
        ks, kz = arch.ovalization_factors(shape.D, shape.t, radius)
        return dataclasses.replace(shape, S=ks * shape.S, Z=kz * shape.Z), min(ks, kz)
    if isinstance(shape, RectHSS):
        k = arch.flange_factor_box(shape.B if major else shape.H, shape.t, radius)
    elif major:
        k = arch.flange_factor_i(shape.bf, shape.tf, radius)
        web = arch.web_bend_buckling(steel.E, radius, shape.tw, shape.h)
        k = min(k, web / (steel.Fy * shape.Zx))
    else:
        return shape, 1.0
    if k >= 1.0:
        return shape, 1.0
    names = ("Sx", "Zx") if major else ("Sy", "Zy")
    return dataclasses.replace(shape, **{n: k * getattr(shape, n) for n in names}), k


def arch_check(
    project: Any,
    member: DesignMember | None,
    element: Any,
    shape: Any,
    steel: Steel,
    *,
    m_major: str,
    about_major: bool,
    lengths: tuple[float, float, float],
    overrides: Any,
    k_entered: tuple[float, float],
    method: Method,
    p_delta: bool,
    elements: Mapping[int, Any],
) -> tuple[ArchCheck | None, list[str]]:
    """The arch ``element`` belongs to and the notes on it; ``(None, [])`` when it is none.

    A member curved in plan is not one, nor one whose shape Chapter 6 has no
    equations for (it treats doubly symmetric shapes). A ``K`` other than 1 or a
    length entered for the in-plane axis wins over Table 6-2, a ``K`` for the other
    axis over Eq. 6-6.
    """
    if member is None or member.curve is None or member.curve.in_plan or member.curve.span <= 0.0:
        return None, []
    if not isinstance(shape, IShape | RectHSS | RoundHSS):
        return None, []
    coords = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
    line = _line(member, coords)
    i, j = (int(n) for n in element.nodes)
    axes = frame_local_axes(
        project.ndm,
        coords[i].tolist(),
        coords[j].tolist(),
        float(getattr(element, "local_axis_angle", 0.0) or 0.0),
    )
    index = member.element_ids.index(element.id)
    ahead = coords[member.node_ids[index + 1]] - coords[member.node_ids[index]]
    inward = np.cross(line.normal, ahead / float(np.linalg.norm(ahead)))
    if axes is None:
        return None, []
    on_y, on_z = float(axes[1] @ inward), float(axes[2] @ inward)
    if max(abs(on_y), abs(on_z)) < 0.99:
        return None, []  # its axes are turned out of the plane of the arch
    # A positive M3 compresses the -y flange, a positive M2 the +z one.
    component = "M3" if abs(on_y) > abs(on_z) else "M2"
    sign = -math.copysign(1.0, on_y) if component == "M3" else math.copysign(1.0, on_z)
    major = about_major and component == m_major
    length_in, length_out = lengths[:2] if major else (lengths[1], lengths[0])
    k_in, k_out = k_entered if major else (k_entered[1], k_entered[0])
    r_in = shape.r if isinstance(shape, RoundHSS) else (shape.rx if major else shape.ry)

    notes: list[str] = []
    entered = overrides.length_major if major else overrides.length_minor
    if k_in == 1.0 and not entered:
        whole = length_in >= member.length * (1.0 - 1e-9)
        found, note = _in_plane(project, member, line, component, r_in, whole, elements)
        notes.append(note)
        k_in = found if found is not None else k_in

    # Between the out-of-plane braces around the element.
    first, last = member.segment(element.id, "z" if component == "M3" else "y")
    start, end = member.stations[first], member.stations[last]
    points = np.array([coords[n] for n in member.node_ids[first : last + 1]])
    chord = points[-1] - points[0]
    span = float(np.linalg.norm(chord))
    rise = (
        float(np.max(np.linalg.norm(np.cross(points - points[0], chord / span), axis=1)))
        if span > 0.0
        else 0.0
    )
    turned = line.angle(start, end)
    drawn = max(turned, arch.equivalent_angle(rise, span))
    radius = min((end - start) / turned, arch.equivalent_radius(rise, span))
    e, g = steel.E, steel.G
    i_out = shape.Iy if major else shape.Ix
    warping = float(getattr(shape, "Cw", 0.0) or 0.0)
    if k_out == 1.0:
        angle = drawn * length_out / (end - start)
        if angle >= math.pi:
            notes.append(WIDE_NOTE)
        k_out = arch.out_of_plane_k(
            angle, length=length_out, inertia=i_out, gj_over_e=g * shape.J / e, warping=warping
        )
        unit = labels_for(project.meta.units).length
        notes.append(
            KO_NOTE.format(k=format_number(k_out), length=format_number(length_out), unit=unit)
        )
    closing = opening = 1.0
    if major and not isinstance(shape, RoundHSS):
        closing, opening = arch.ltb_factors(
            lengths[2] / radius,
            radius,
            length=lengths[2],
            ei=e * i_out,
            gj=g * shape.J,
            ecw=e * warping,
        )
        # Section 6.4.2: the equivalent radius overstates the gain of a steep parabola.
        form = arch_form(line.points, line.normal)
        if (form is None or form[0] == "parabolic") and rise > 0.2 * span:
            closing = min(closing, 1.0)
        notes.append(CB_NOTE.format(closing=format_number(closing), opening=format_number(opening)))
    notes.append(MOMENTS_NOTE)
    tightest = 1.0 / float(np.max(line.curvatures()))
    reduced, factor = _local_effects(shape, major, steel, tightest)
    if factor < 1.0:
        notes.append(LOCAL_NOTE.format(k=format_number(factor)))
    if not major and isinstance(shape, IShape):
        notes.append(WEB_NOTE)
    return (
        ArchCheck(
            in_plane_major=major,
            in_plane=component,
            out_of_plane="M2" if component == "M3" else "M3",
            shape=reduced,
            k_in=k_in,
            k_out=k_out,
            length_in=length_in,
            length_out=length_out,
            closing_sign=sign,
            cb_closing=closing,
            cb_opening=opening,
            segment=member.element_ids[first:last],
            elements=member.element_ids,
            steel=steel,
            method=method,
            p_delta=p_delta,
        ),
        notes,
    )


__all__ = ["ArchCheck", "arch_check", "arch_form"]
