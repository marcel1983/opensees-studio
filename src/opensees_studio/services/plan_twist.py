"""The twist in service of steel beams curved in plan: AISC Design Guide 33, Section 7.7.

A frame analysis twists an open shape by St. Venant torsion alone, which overstates its
rotation. Here the rotation of each joint about the axis of the beam is that of the
analysis plus a correction: the difference between the rate of twist with warping
(:class:`~opensees_studio.core.design.curved_torsion.WarpingResponse`) and the one the
analysis gave the element, put on the curved beam as an initial twist. The beam takes it
as a grid in the plane of the curve, held where the supports and the other members hold
it, because a curved beam that twists also bends.

The largest rotation is compared with a limit of the design settings. Neither the
building codes nor the Design Guides set one: it depends on what the beam carries. The
elastic stress under the same loads is compared with Fy, since the rotation is elastic.

The load sets are ``DesignSettings.curved_twist_sets``, else the combinations whose name
says they are of service, as for the soil of the footings. No Qt.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from opensees_studio.core.design import curved_torsion as torsion
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.services.footings import is_service_name, load_alternatives
from opensees_studio.services.plan_curves import PlanCurveCheck
from opensees_studio.services.steel_demands import STATIONS, Alternative, Field
from opensees_studio.services.steel_design import default_load_sets, static_field

NO_SERVICE_NOTE = (
    "Twist of beams curved in plan: there is no service (ASD) combination, so it is checked "
    "with the strength loads, which is conservative. Name service combinations ASD or SLS, "
    "or pick them."
)
SKIPPED_NOTE = (
    "Twist of beams curved in plan: {sets} left out. Only static cases with results are read."
)


@dataclass(frozen=True)
class TwistRow:
    """The largest rotation of one beam curved in plan."""

    element_ids: tuple[int, ...]
    shape: str
    node_id: int
    load_set: str
    analysis: float
    """Rotation the analysis gives there, in degrees."""
    twist: float
    """Rotation with warping and the second-order factor, in degrees."""
    limit: float
    stress: float
    """Largest elastic normal stress of the member under the service loads."""
    fy: float
    stress_set: str

    @property
    def ratio(self) -> float:
        return self.twist / self.limit

    @property
    def stress_ratio(self) -> float:
        return self.stress / self.fy

    @property
    def status(self) -> str:
        return "OK" if max(self.ratio, self.stress_ratio) <= 1.0 else "NG"


@dataclass
class TwistReport:
    """The beams curved in plan of a steel frame check, worst first."""

    rows: list[TwistRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def failing(self) -> list[TwistRow]:
        return [row for row in self.rows if row.status == "NG"]

    def summary(self) -> str:
        """One line on the twist of every beam."""
        if not self.rows:
            return "No beam curved in plan was checked for twist."
        largest = max(row.twist for row in self.rows)
        return (
            f"Twist in service: {len(self.rows)} beam(s) curved in plan, {len(self.failing)} "
            f"over the limit; largest {largest:.2f}°."
        )


def service_load_sets(project: Any) -> list[DesignLoadSet]:
    """The combinations whose name says they are of service."""
    return [
        DesignLoadSet(source="combination", ref_id=c.id)
        for c in project.combinations
        if is_service_name(c.name)
    ]


def member_label(
    row: TwistRow, element: Callable[[int], str], pattern: str = "{first} to {last}"
) -> str:
    """``B1 to B16``: the member by its first and last elements."""
    return pattern.format(first=element(row.element_ids[0]), last=element(row.element_ids[-1]))


def twist_load_sets(
    project: Any, settings: DesignSettings
) -> tuple[list[DesignLoadSet], list[str]]:
    """The load sets the twist is checked with, and a note when none of them is of service."""
    service = list(settings.curved_twist_sets) or service_load_sets(project)
    if service:
        return service, []
    return list(settings.load_sets) or default_load_sets(project), [NO_SERVICE_NOTE]


def _holds(mask: Sequence[bool], axis: np.ndarray) -> bool:
    """Whether the restrained global directions of ``mask`` hold a movement along ``axis``."""
    return float(np.sum(np.where(mask, axis**2, 0.0))) > 0.5


class _Beam:
    """The member of ``check`` as a grid in its plane, to put an initial twist on."""

    def __init__(self, project: Any, check: PlanCurveCheck, elements: Mapping[int, Any]) -> None:
        self.check = check
        member = check.member
        nodes = {n.id: n for n in project.nodes}
        points = np.array([nodes[n].coords for n in member.node_ids], dtype=float)
        along = np.diff(points, axis=0)
        self.lengths = np.linalg.norm(along, axis=1)
        chords = along / self.lengths[:, None]
        normal = np.sum(np.cross(chords[:-1], chords[1:]), axis=0)
        normal = normal / np.linalg.norm(normal)
        self.tangents = np.vstack([chords[0], chords[:-1] + chords[1:], chords[-1]])
        self.tangents /= np.linalg.norm(self.tangents, axis=1)[:, None]
        across = np.cross(normal, self.tangents)
        own = set(member.element_ids)
        joined = {int(n) for e in project.elements if e.id not in own for n in e.nodes}

        count = len(points)
        self._gj = check.steel.G * check.shape.J
        stiffness = np.zeros((3 * count, 3 * count))
        for k, length in enumerate(self.lengths.tolist()):
            local = self._element(length, check.steel.E * check.shape.Ix)
            turn = np.eye(6)
            radial = np.cross(normal, chords[k])
            for end in (0, 1):
                t, m = self.tangents[k + end], across[k + end]
                at = 3 * end + 1
                turn[at : at + 2, at : at + 2] = [
                    [chords[k] @ t, chords[k] @ m],
                    [radial @ t, radial @ m],
                ]
            span = slice(3 * k, 3 * k + 6)
            stiffness[span, span] += turn.T @ local @ turn
        held = np.zeros((count, 3), dtype=bool)
        for k, node_id in enumerate(member.node_ids):
            restraint = nodes[node_id].restraint
            other = node_id in joined
            held[k, 0] = other or _holds(restraint[:3], normal)
            held[k, 1] = other or _holds(restraint[3:6], self.tangents[k])
            if k in (0, count - 1):
                element = elements[member.element_ids[0 if k == 0 else -1]]
                held[k, 2] = (other or _holds(restraint[3:6], across[k])) and not _released(
                    element, node_id
                )
        self._free = np.flatnonzero(~held.ravel())
        self._inverse: np.ndarray | None = None
        # Without a hold against twist there is nothing to measure the correction from.
        if held[:, 1].any():
            try:
                self._inverse = np.linalg.inv(stiffness[np.ix_(self._free, self._free)])
            except np.linalg.LinAlgError:
                self._inverse = None
        self._turns = [
            (chords[k] @ self.tangents[k], chords[k] @ across[k]) for k in range(count - 1)
        ]
        self._ends = [
            (chords[k] @ self.tangents[k + 1], chords[k] @ across[k + 1]) for k in range(count - 1)
        ]
        self._rates = np.array([_analysis_gj(project, elements[e]) for e in member.element_ids])

    def _element(self, length: float, ei: float) -> np.ndarray:
        """Stiffness for the deflection, the twist and the bending rotation of both ends."""
        out = np.zeros((6, 6))
        gj = self._gj / length
        out[np.ix_([1, 4], [1, 4])] = [[gj, -gj], [-gj, gj]]
        a, b = 6.0 * length, length**2
        out[np.ix_([0, 2, 3, 5], [0, 2, 3, 5])] = (
            ei
            / length**3
            * np.array(
                [
                    [12.0, -a, -12.0, -a],
                    [-a, 4.0 * b, a, 2.0 * b],
                    [-12.0, a, 12.0, a],
                    [-a, 2.0 * b, a, 4.0 * b],
                ]
            )
        )
        return out

    def correction(self, torque: np.ndarray, rate: np.ndarray) -> np.ndarray:
        """Rotation of each joint about the beam to add to that of the analysis.

        ``torque`` and ``rate`` (``θ'`` with warping) are read at the stations.
        """
        count = len(self.lengths)
        if self._inverse is None or not np.all(self._rates > 0.0):
            return np.zeros(count + 1)
        # A positive torque of the diagrams turns the beam the other way about its tangent.
        extra = torque.reshape(count, -1) / self._rates[:, None] - rate.reshape(count, -1)
        mean = (extra[:, 1:] + extra[:, :-1]).sum(axis=1) / (2.0 * (extra.shape[1] - 1))
        load = np.zeros(3 * (count + 1))
        for k, twist in enumerate((mean * self._gj).tolist()):
            for at, (t, m), sign in (
                (3 * k, self._turns[k], -1.0),
                (3 * k + 3, self._ends[k], 1.0),
            ):
                load[at + 1] += sign * twist * t
                load[at + 2] += sign * twist * m
        moved = np.zeros_like(load)
        moved[self._free] = self._inverse @ load[self._free]
        return moved[1::3]


def _released(element: Any, node_id: int) -> bool:
    releases = getattr(element, "releases", None)
    if releases is None:
        return False
    end = releases.end("i" if int(element.nodes[0]) == node_id else "j")
    return bool({"M2", "M3"}.intersection(end.released))


def _analysis_gj(project: Any, element: Any) -> float:
    """The torsional stiffness the analysis gave ``element``; 0 when it is not known."""
    section = next((s for s in project.sections if s.id == element.section_id), None)
    g, j = getattr(section, "G", None), getattr(section, "J", None)
    if not g or not j:
        return 0.0
    modifiers = getattr(element, "modifiers", None)
    return float(g) * float(j) * float(getattr(modifiers, "torsion", 1.0))


def _along(check: PlanCurveCheck, fields: Mapping[int, Field], alt: Alternative, name: str) -> Any:
    """The diagram ``name`` of ``alt`` at the stations of the member, from its start."""
    parts = []
    for eid, back in zip(check.elements, check.reversed, strict=True):
        total = np.zeros(STATIONS)
        for cid, factor in alt.items():
            values = fields[cid].get(name, {}).get(eid)
            if values is not None:
                total = total + factor * values
        parts.append(total[::-1] if back else total)
    return np.concatenate(parts)


def _member_row(
    project: Any,
    results: Mapping[int, Any],
    checks: Sequence[PlanCurveCheck],
    alternatives: Sequence[tuple[str, Alternative]],
    fields: Mapping[int, Field],
    limit: float,
    elements: Mapping[int, Any],
) -> TwistRow:
    check = checks[0]
    shape, steel = check.shape, check.steel
    minor = "M2" if check.major == "M3" else "M3"
    beam = _Beam(project, check, elements)
    node_ids = check.member.node_ids
    worst = (-1.0, 0.0, node_ids[0], "")
    stressed = (-1.0, "")
    for label, alt in alternatives:
        rotation = np.zeros(len(node_ids))
        for cid, factor in alt.items():
            rows = [np.atleast_2d(results[cid].node_disp[n])[-1][3:6] for n in node_ids]
            rotation += factor * np.einsum("ij,ij->i", np.array(rows, dtype=float), beam.tangents)
        torque = _along(check, fields, alt, "T")
        moment = np.abs(_along(check, fields, alt, check.major))
        # Section 7.7: alpha = 1.0 in service, whatever the method.
        amplifier = max(
            torsion.torsion_amplifier(
                max(
                    float(np.max(moment[k * STATIONS : (k + 1) * STATIONS]))
                    for k in (one.elements.index(e) for e in one.segment)
                ),
                one.critical,
                alpha=1.0,
            )
            for one in checks
        )
        direct = (
            np.abs(_along(check, fields, alt, "N")) / shape.A
            + moment / shape.Sx
            + np.abs(_along(check, fields, alt, minor)) / shape.Sy
        )
        for response in check.responses:
            rate, second, _third = response.solve(torque)
            twist = amplifier * np.abs(rotation + beam.correction(torque, rate))
            k = int(np.argmax(twist))
            if twist[k] > worst[0]:
                worst = (float(twist[k]), abs(float(rotation[k])), node_ids[k], label)
            warping = amplifier * steel.E * check.section.wno * np.abs(second)
            peak = float(np.max(direct + warping))
            if peak > stressed[0]:
                stressed = (peak, label)
    return TwistRow(
        element_ids=check.elements,
        shape=shape.name,
        node_id=int(worst[2]),
        load_set=worst[3],
        analysis=math.degrees(worst[1]),
        twist=math.degrees(worst[0]),
        limit=limit,
        stress=stressed[0],
        fy=steel.Fy,
        stress_set=stressed[1],
    )


def plan_twist_check(
    project: Any,
    results: Mapping[int, Any],
    settings: DesignSettings,
    checks: Sequence[PlanCurveCheck],
) -> TwistReport | None:
    """The twist of the members ``checks`` belong to; None when there are none."""
    if not checks:
        return None
    sets, notes = twist_load_sets(project, settings)
    alternatives, skipped = load_alternatives(project, results, sets)
    if skipped:
        notes.append(SKIPPED_NOTE.format(sets=", ".join(skipped)))
    report = TwistReport(notes=notes)
    if not alternatives:
        return report
    cases = sorted({cid for _label, alt in alternatives for cid in alt})
    fields = {cid: static_field(project, results[cid]) for cid in cases}
    elements = {e.id: e for e in project.elements}
    members: dict[int, list[PlanCurveCheck]] = {}
    for check in checks:
        members.setdefault(check.member.id, []).append(check)
    report.rows = [
        _member_row(
            project, results, own, alternatives, fields, settings.curved_twist_limit, elements
        )
        for own in members.values()
    ]
    report.rows.sort(key=lambda row: -max(row.ratio, row.stress_ratio))
    return report


__all__ = [
    "TwistReport",
    "TwistRow",
    "member_label",
    "plan_twist_check",
    "service_load_sets",
    "twist_load_sets",
]
