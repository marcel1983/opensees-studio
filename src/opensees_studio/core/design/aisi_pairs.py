"""Two cold-formed channels joined into one member, to AISI S100-16 (DSM).

A **box** (toe to toe) or an I (**back to back**) of two equal channels, each
fastened to the other every ``connector_spacing``. :mod:`core.design.aisi_s100`
checks it with the properties of both sheets together and what is here:

* local and distortional buckling: each channel buckles by itself, so the pair
  has twice the ``Pcrl``, ``Pcrd``, ``Mcrl`` and ``Mcrd`` of one channel from its
  finite strips. The help the webs or the lips give each other is not counted.
  About y a whole channel is compressed at up to the stress of the outer fibre:
  the uniform-compression buckling stress is taken there;
* global buckling in compression: both assemblies are doubly symmetric (flexure
  about each axis, and torsion), with the slenderness about y modified for the
  fasteners (I1.2), ``sqrt((KL/r)o² + (a/ri)²)``. I1.2 also asks for
  ``a/ri <= 1/2`` of the governing slenderness: a note says when it is not met;
* lateral-torsional buckling: ``Cb ro A sqrt(sigma_e sigma_t) / Sf`` for the
  axis with the larger inertia. For the box, whose Cw is zero, that is
  ``Cb π sqrt(E G J Iy) / (L Sf)``, the closed-box equation of F2.1.4;
* shear: the flats of both sheets.

Not included: the fasteners themselves, their spacing along a beam (I1.1), the
end connection of I1.2, and the sheeting factor R of I6.2.1.

These provisions were written without the text of S100-16 at hand and have not
been compared with a published example: ``core.unverified`` marks them.

No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING

from opensees_studio.core.number_format import format_number
from opensees_studio.core.sections.cold_formed import (
    ColdFormedProperties,
    ColdFormedShape,
    properties,
)

if TYPE_CHECKING:
    from opensees_studio.core.design.aisi_s100 import Buckling, ColdFormedMember


def _times(buckling: Buckling, factor: float) -> Buckling:
    distortional = buckling.distortional
    return replace(
        buckling,
        local=factor * buckling.local,
        distortional=None if distortional is None else factor * distortional,
    )


def pair_member(single: ColdFormedMember, shape: ColdFormedShape) -> ColdFormedMember:
    """The design member of ``shape``, an assembly of two of ``single``."""
    props: ColdFormedProperties = properties(shape)
    half_width = shape.bf
    # Bending about y: the uniform-compression stress of one channel at the outer fibre.
    minor = _times(single.axial, props.Iy / half_width / single.A)
    return replace(
        single,
        name=shape.dimension_name,
        shape=shape,
        props=props,
        axial=_times(single.axial, 2.0),
        bending_x=_times(single.bending_x, 2.0),
        bending_y_tips=minor,
        bending_y_web=minor,
        cy_tips=half_width,
        cy_web=half_width,
    )


def spacing_ratio(member: ColdFormedMember) -> float:
    """``a / ri`` of I1.2: the fastener spacing over the least radius of one channel."""
    one = properties(member.shape.single)
    return member.shape.connector_spacing / math.sqrt(min(one.Ix, one.Iy) / one.A)


def modified_length(member: ColdFormedMember, length_y: float) -> float:
    """The length about y whose slenderness is the modified one of I1.2."""
    return math.hypot(length_y, spacing_ratio(member) * member.ry) if length_y > 0.0 else 0.0


def compression_notes(member: ColdFormedMember, length_x: float, length_y: float) -> list[str]:
    """How the fasteners changed the slenderness, and the limit of I1.2 on them."""
    if member.shape.connector_spacing <= 0.0:
        return [
            "The spacing of the fasteners between the two channels is not given: the pair is "
            "taken as one section (I1.2 is not applied)."
        ]
    ratio = spacing_ratio(member)
    plain = length_y / member.ry
    modified = modified_length(member, length_y) / member.ry
    notes = [
        f"I1.2: (KL/r)m = {format_number(modified)} from (KL/r)o = {format_number(plain)} "
        f"and a/ri = {format_number(ratio)}."
    ]
    governing = max(length_x / member.rx, modified)
    if governing > 0.0 and ratio > 0.5 * governing:
        notes.append(
            f"I1.2: a/ri = {format_number(ratio)} exceeds half the governing slenderness "
            f"({format_number(0.5 * governing)})."
        )
    return notes


__all__ = ["compression_notes", "modified_length", "pair_member", "spacing_ratio"]
