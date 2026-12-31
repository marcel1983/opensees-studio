"""What the steel check says about a curved member modelled as straight pieces. No Qt."""

from __future__ import annotations

from typing import Any

from opensees_studio.core.design.aisc360_torsion import is_hss
from opensees_studio.core.design.members import DesignMember
from opensees_studio.core.number_format import format_number
from opensees_studio.core.units import labels_for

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
    member: DesignMember, shape: Any, units: Any, arch_notes: list[str] | None = None
) -> list[str]:
    """The notes of a curved member's check; none for a straight one.

    ``arch_notes`` are those of :func:`services.arch_design.arch_check` when the member is
    checked as an arch.
    """
    curve = member.curve
    if curve is None:
        return []
    notes = [
        LENGTHS_NOTE.format(
            n=curve.pieces, arc=format_number(member.length), unit=labels_for(units).length
        )
    ]
    if arch_notes is not None:
        return [*notes, *arch_notes]
    notes.append(CB_NOTE)
    if not curve.in_plan:
        notes.append(IN_PLANE_NOTE)
    elif not is_hss(shape):
        notes.append(TORSION_NOTE)
    notes.append(NOT_CHECKED_NOTE)
    return notes


__all__ = ["curved_member_notes"]
