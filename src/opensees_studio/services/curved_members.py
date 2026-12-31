"""What the steel check says about a curved member modelled as straight pieces. No Qt."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from opensees_studio.core.design.aisc360 import Method, Steel
from opensees_studio.core.design.aisc360_torsion import is_hss
from opensees_studio.core.design.members import DesignMember
from opensees_studio.core.number_format import format_number
from opensees_studio.core.units import labels_for
from opensees_studio.services.arch_design import ArchCheck, arch_check
from opensees_studio.services.plan_curves import PlanCurveCheck, plan_curve_check
from opensees_studio.services.steel_demands import STATIONS

LENGTHS_NOTE = (
    "Curved member of {n} straight pieces, {arc} {unit} along the arc: Lx, Ly and Lb run "
    "along it between bracing points."
)
CB_NOTE = "Curved member: Cb = 1.0, without the gain of F1-1."
IN_PLANE_NOTE = (
    "Curved member: the in-plane length is the whole arc with the K entered; for an arch "
    "Design Guide 33, Table 6-2, gives K = 0.35 to 0.60."
)
NOT_CHECKED_NOTE = (
    "Curved member: the effect of the curvature on out-of-plane buckling (Design Guide 33, "
    "Sections 6.3.2 and 6.4.2), snap-through and the local effects of Section 6.7 are not checked."
)
TORSION_NOTE = (
    "Member curved in plan: its loads twist it, and torsion and warping of this shape are "
    "not checked (Design Guide 33, Chapter 7)."
)


def curved_member_notes(
    member: DesignMember, shape: Any, units: Any, covered: list[str] | None = None
) -> list[str]:
    """The notes of a curved member's check; none for a straight one.

    ``covered`` are those of the check of Design Guide 33, when the member has one.
    """
    curve = member.curve
    if curve is None:
        return []
    notes = [
        LENGTHS_NOTE.format(
            n=curve.pieces, arc=format_number(member.length), unit=labels_for(units).length
        )
    ]
    if covered is not None:
        return [*notes, *covered]
    notes.append(CB_NOTE)
    if not curve.in_plan:
        notes.append(IN_PLANE_NOTE)
    elif not is_hss(shape):
        notes.append(TORSION_NOTE)
    notes.append(NOT_CHECKED_NOTE)
    return notes


def curved_checks(
    project: Any,
    member: DesignMember | None,
    element: Any,
    shape: Any,
    steel: Steel,
    *,
    by_aisc360: bool,
    m_major: str,
    about_major: bool,
    lengths: tuple[float, float, float],
    overrides: Any,
    k_entered: tuple[float, float],
    method: Method,
    p_delta: bool,
    elements: Mapping[int, Any],
    cache: dict[Any, Any],
) -> tuple[ArchCheck | None, PlanCurveCheck | None, list[str]]:
    """The check of Design Guide 33 for ``element``, if it has one, and its member's notes."""
    if member is None or member.curve is None:
        return None, None, []
    units = project.meta.units
    if not by_aisc360:
        return None, None, curved_member_notes(member, shape, units)
    arch, notes = arch_check(
        project,
        member,
        element,
        shape,
        steel,
        m_major=m_major,
        about_major=about_major,
        lengths=lengths,
        overrides=overrides,
        k_entered=k_entered,
        method=method,
        p_delta=p_delta,
        elements=elements,
    )
    if arch is not None:
        return arch, None, curved_member_notes(member, shape, units, notes)
    plan, notes = plan_curve_check(
        project,
        member,
        element,
        shape,
        steel,
        m_major=m_major,
        length_ltb=lengths[2],
        method=method,
        elements=elements,
        stations=STATIONS,
        cache=cache,
    )
    covered = notes if plan is not None else None
    return None, plan, curved_member_notes(member, shape, units, covered)


__all__ = ["curved_checks", "curved_member_notes"]
