"""A steel I-beam curved in plan as Design Guide 33, Chapter 7, takes it. No Qt.

Its loads act across the plane of the curve, so they bend it about the major axis and
twist it. :func:`plan_curve_check` prepares what the check of one element needs:
the torque diagram of the whole member becomes warping stress and St. Venant shear
(:class:`core.design.curved_torsion.WarpingResponse`), ``Cb`` is that of Eq. 7-24, and
:meth:`PlanCurveCheck.ratios` adds the interaction of bending with warping (Eq. 7-39)
and the shear with torsion to those of AISC 360.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from opensees_studio.core.design import curved_torsion as torsion
from opensees_studio.core.design.aisc360 import TORSION_NOTE, IShape, MemberCheck, Method, Steel
from opensees_studio.core.design.calc import CalcStep, LimitStateCheck
from opensees_studio.core.design.members import DesignMember
from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.number_format import format_number

BENDING = "Bending and warping"
SHEAR = "Shear and torsion"
BENDING_EQUATION = "DG33 7-39"
SHEAR_EQUATION = "DG33 Example 8.3, 0.6 Fy"

WARPING_NOTE = (
    "Member curved in plan: its torsion is carried by St. Venant and by warping, solved along "
    "the arc from the torque of the analysis, and combined with bending (Design Guide 33, Eq. 7-39)."
)
FREE_NOTE = "Member curved in plan: its ends are taken as free to warp."
HELD_NOTE = (
    "Member curved in plan: an end with every rotation restrained is checked both free to warp "
    "and held against warping."
)
CB_NOTE = (
    "Member curved in plan: Cb is multiplied by {factor} for the {angle} degrees between its "
    "braces (Design Guide 33, Eq. 7-24)."
)
SPECTRUM_NOTE = (
    "Member curved in plan: a response spectrum gives its torque without a sign, so the warping "
    "it causes is not reliable."
)


PlanCurveDemandValues = tuple[float, float, float, float]
"""Shear along the web, and the ``warping``, ``twist`` and ``warping_shear`` of a station."""


@dataclass(frozen=True)
class PlanCurveCheck:
    """What the curvature adds to the check of one element of a beam curved in plan."""

    major: str
    """The moment component across the plane of the curve, about the major axis."""
    member: DesignMember
    elements: tuple[int, ...]
    """The elements of the member, in order along it."""
    reversed: tuple[bool, ...]
    responses: tuple[torsion.WarpingResponse, ...]
    index: int
    """The place of this element among :attr:`elements`."""
    segment: tuple[int, ...]
    """The elements between the braces around this one."""
    cb_factor: float
    critical: float
    """``Meo`` with ``Cbs = 1``."""
    shape: IShape
    section: torsion.WarpingSection
    steel: Steel
    method: Method

    def cb(self, major_moment: Any, cb: Any) -> Any:
        """``Cbo`` for the ``Cb`` of the equivalent straight member."""
        return cb * self.cb_factor

    def demands(
        self, values: Mapping[str, np.ndarray], diagram: Callable[[str, int], np.ndarray]
    ) -> dict[str, np.ndarray]:
        """``values`` of one load set with the torsion of the element, amplified by ``Bo``.

        ``warping`` is the normal stress at the flange tips, ``twist`` is ``θ'`` and
        ``warping_shear`` the shear stress of the flanges, all without a sign.
        """
        parts = [
            diagram("T", eid)[::-1] if back else diagram("T", eid)
            for eid, back in zip(self.elements, self.reversed, strict=True)
        ]
        count = len(parts[0])
        here = slice(self.index * count, (self.index + 1) * count)
        solved = [
            [np.abs(one[here]) for one in response.solve(np.concatenate(parts))]
            for response in self.responses
        ]
        twist, second, third = (np.maximum.reduce(rows) for rows in zip(*solved, strict=True))
        largest = max(float(np.max(np.abs(diagram(self.major, eid)))) for eid in self.segment)
        alpha = 1.0 if self.method == "LRFD" else 1.6
        factor = torsion.torsion_amplifier(largest, self.critical, alpha=alpha)
        e = self.steel.E
        found = {
            "warping": factor * e * self.section.wno * second,
            "twist": factor * twist,
            "warping_shear": factor * e * self.section.sw1 / self.shape.tf * third,
        }
        if self.reversed[self.index]:
            found = {name: array[::-1] for name, array in found.items()}
        return {**values, **found}

    @property
    def normal_available(self) -> float:
        fy = self.steel.Fy
        return 0.90 * fy if self.method == "LRFD" else fy / 1.67

    @property
    def shear_available(self) -> float:
        fy = 0.6 * self.steel.Fy
        return fy if self.method == "LRFD" else fy / 1.50

    def _shears(self, shear: Any, twist: Any, warping_shear: Any) -> tuple[Any, Any]:
        """The shear stress of the web and that of a flange."""
        shape, section, g = self.shape, self.section, self.steel.G
        web = abs(shear) * (section.qw / (shape.Ix * shape.tw)) + g * shape.tw * twist
        flange = (
            abs(shear) * (section.qf / (shape.Ix * shape.tf)) + g * shape.tf * twist + warping_shear
        )
        return web, flange

    def ratios(
        self, interaction: Any, shear: Any, warping: Any, twist: Any, warping_shear: Any
    ) -> dict[str, Any]:
        """The two ratios of the torsion, of numbers or of arrays.

        ``interaction`` is the ratio of H1-1 without torsion: with no axial force and no
        minor-axis moment the first is Eq. 7-39 itself.
        """
        web, flange = self._shears(shear, twist, warping_shear)
        return {
            BENDING: interaction + torsion.SHAPE_CONSTANT * (warping / self.normal_available),
            SHEAR: np.maximum(web, flange) / self.shear_available,
        }

    def add_to(self, check: MemberCheck, demand: PlanCurveDemandValues, *, records: bool) -> None:
        """Add both ratios, and with ``records`` their steps, to the AISC 360 ``check``."""
        shear, warping, twist, warping_shear = demand
        interaction = check.ratios["P-M interaction"]
        for name, value in self.ratios(interaction, shear, warping, twist, warping_shear).items():
            check.ratios[name] = float(value)
        check.equations[BENDING] = BENDING_EQUATION
        check.equations[SHEAR] = SHEAR_EQUATION
        if not records:
            return
        check.notes = [note for note in check.notes if note != TORSION_NOTE]

        def step(label: str, formula: str, value: float) -> CalcStep:
            return CalcStep(label, formula, format_number(value), value)

        web, flange = (float(v) for v in self._shears(shear, twist, warping_shear))
        bending, both = check.ratios[BENDING], check.ratios[SHEAR]
        check.checks += [
            LimitStateCheck(
                BENDING,
                BENDING_EQUATION,
                bending,
                1.0,
                bending,
                (
                    step("Ratio without torsion", "H1-1", interaction),
                    step("Warping stress", "Bo E Wno theta''", warping),
                    step("Available warping stress", "Fy", self.normal_available),
                    step("Interaction", "r + 16/27 frw / fcw", bending),
                ),
            ),
            LimitStateCheck(
                SHEAR,
                SHEAR_EQUATION,
                max(web, flange),
                self.shear_available,
                both,
                (
                    step("Shear stress of the web", "V Qw / (Ix tw) + Bo G tw theta'", web),
                    step(
                        "Shear stress of the flanges",
                        "V Qf / (Ix tf) + Bo (G tf theta' + E Sw1 theta''' / tf)",
                        flange,
                    ),
                    step("Available shear stress", "0.6 Fy", self.shear_available),
                ),
            ),
        ]


def _fixed(project: Any, node_id: int, element: Any) -> bool:
    """Whether an end is held in bending and in torsion, so its flanges may be too."""
    restraint = next(n.restraint for n in project.nodes if n.id == node_id)
    releases = getattr(element, "releases", None)
    end = releases.end("i" if int(element.nodes[0]) == node_id else "j") if releases else None
    return all(restraint[3:6]) and not (end and {"M2", "M3"}.intersection(end.released))


def plan_curve_check(
    project: Any,
    member: DesignMember | None,
    element: Any,
    shape: Any,
    steel: Steel,
    *,
    m_major: str,
    length_ltb: float,
    method: Method,
    elements: Mapping[int, Any],
    stations: int,
    cache: dict[Any, tuple[torsion.WarpingResponse, ...]],
) -> tuple[PlanCurveCheck | None, list[str]]:
    """The curved beam ``element`` belongs to and the notes on it; ``(None, [])`` for others.

    Only an I-shape bent about its major axis by the loads: an HSS carries its torsion
    without warping and AISC 360 H3 checks it. ``cache`` keeps the solved torsion of
    each member between its elements, which share it.
    """
    if member is None or member.curve is None or not member.curve.in_plan:
        return None, []
    if not isinstance(shape, IShape) or project.ndm != 3:
        return None, []
    points = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
    # The major moment must bend it out of the plane of the curve: the axis it displaces
    # the beam along is across the plane.
    i, j = (int(n) for n in element.nodes)
    axes = frame_local_axes(
        project.ndm,
        points[i].tolist(),
        points[j].tolist(),
        float(getattr(element, "local_axis_angle", 0.0) or 0.0),
    )
    along = np.diff([points[n] for n in member.node_ids], axis=0)
    normal = np.sum(np.cross(along[:-1], along[1:]), axis=0)
    normal = normal / float(np.linalg.norm(normal))
    if axes is None or abs(float(axes[1 if m_major == "M3" else 2] @ normal)) < 0.99:
        return None, []

    gj, ecw = steel.G * shape.J, steel.E * shape.Cw
    fixed = (
        _fixed(project, member.node_ids[0], elements[member.element_ids[0]]),
        _fixed(project, member.node_ids[-1], elements[member.element_ids[-1]]),
    )
    key = (member.id, gj, ecw)
    if key not in cache:
        grid = np.linspace(0.0, 1.0, stations)
        along_member = [
            member.stations[k] + grid * (member.stations[k + 1] - member.stations[k])
            for k in range(len(member.element_ids))
        ]
        ends = [(False, False), *([fixed] if any(fixed) else [])]
        cache[key] = tuple(
            torsion.WarpingResponse(along_member, gj=gj, ecw=ecw, held=held) for held in ends
        )
    lateral = "z" if m_major == "M3" else "y"
    start, end = member.segment(element.id, lateral)  # type: ignore[arg-type]
    angle = member.curve.angle * member.curve.pieces / (member.curve.pieces - 1)
    angle *= length_ltb / member.length
    factor = torsion.lateral_buckling_factor(angle)
    critical = torsion.critical_moment(length_ltb, ei=steel.E * shape.Iy, gj=gj, ecw=ecw)
    notes = [WARPING_NOTE, HELD_NOTE if any(fixed) else FREE_NOTE]
    if factor < 1.0:
        notes.append(
            CB_NOTE.format(factor=format_number(factor), angle=format_number(math.degrees(angle)))
        )
    if any(getattr(case, "type", "") == "ResponseSpectrumCase" for case in project.analyses):
        notes.append(SPECTRUM_NOTE)
    return (
        PlanCurveCheck(
            major=m_major,
            member=member,
            elements=member.element_ids,
            reversed=tuple(
                int(elements[eid].nodes[0]) != member.node_ids[k]
                for k, eid in enumerate(member.element_ids)
            ),
            responses=cache[key],
            index=member.element_ids.index(element.id),
            segment=member.element_ids[start:end],
            cb_factor=factor,
            critical=critical * factor,
            shape=shape,
            section=torsion.warping_section(shape),
            steel=steel,
            method=method,
        ),
        notes,
    )


__all__ = ["BENDING", "SHEAR", "PlanCurveCheck", "plan_curve_check"]
