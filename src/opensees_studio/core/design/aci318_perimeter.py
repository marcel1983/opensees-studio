"""Closed stirrups of the beams along the perimeter of a structure, ACI 318-25 9.7.7.1(c).

They enclose the structural integrity bars along the clear span at no more than ``d/2``, and
over ``2 h`` from the face of each support at the least of ``d/4``, 8 diameters of the
smallest bar they enclose, 24 of the stirrup and 12 in. (300 mm). 318-19 asks for closed
stirrups with no spacing of their own. Which beams these are: ``core.perimeter_beams``.
"""

from __future__ import annotations

from opensees_studio.core.design.aci318 import Check


def end_spacing(d: float, smallest_bar: float, stirrup: float, mm: float) -> float:
    """The largest stirrup spacing over ``2 h`` from a support (nonprestressed)."""
    return min(d / 4.0, 8.0 * smallest_bar, 24.0 * stirrup, 300.0 * mm)


def perimeter_checks(
    *,
    spacing_end: float | None,
    spacing: float,
    d: float,
    smallest_bar: float,
    stirrup: float,
    mm: float,
) -> list[Check]:
    """``spacing_end`` is the widest one within ``2 h`` of a support, None away from them."""
    out = [Check("Perimeter beam: stirrup spacing", spacing / (d / 2.0), "9.7.7.1(c)", "s / (d/2)")]
    if spacing_end is not None:
        out.append(
            Check(
                "Perimeter beam: stirrup spacing at the supports",
                spacing_end / end_spacing(d, smallest_bar, stirrup, mm),
                "9.7.7.1(c)",
                "s / min(d/4, 8 db, 24 ds, 300 mm)",
            )
        )
    return out


__all__ = ["end_spacing", "perimeter_checks"]
