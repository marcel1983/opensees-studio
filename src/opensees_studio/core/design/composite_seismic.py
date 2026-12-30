"""AISC 341-22 for composite columns and braces (Sections D1.1, D1.4b, F2.5b and G3.4a).

:func:`seismic_requirements` gives, for one member, the detailing that a moderately or a
highly ductile composite member has to have: the wall slenderness of a filled section
(Table D1.1, cases 5, 6, 17 and 18) and the transverse and longitudinal bars of an encased
one (D1.4b.1 and 2). The Commentary (C-D1.4b) says why an encased shape has no limit on its
own plates: the ties and the cover hold them.

:func:`reduced_moment` is ``Mpcc`` of Eq. G3-1, the nominal moment of the section with the
axial force of the column; the joints are put together in
:mod:`services.composite_seismic`. No Qt, no OpenSees.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from opensees_studio.core.design.aisc341 import Method, alpha_s, limit
from opensees_studio.core.design.composite_column import (
    ColumnSection,
    ColumnStrengths,
    Requirement,
    interaction_coefficients,
    squash_strength,
)
from opensees_studio.core.design.composite_column_model import ColumnSeismic, Encasement
from opensees_studio.core.number_format import format_number as _fmt

#: A3.2: expected over specified strength of the concrete.
RC = 1.3
#: ACI 318-19 18.6.5.1 and 18.7.6.1.1: the bars at 1.25 fy in the probable moment.
BAR_OVERSTRENGTH = 1.25


@dataclass(frozen=True)
class SeismicDemand:
    """What the requirements need to know of one member."""

    compression: float = 0.0
    """The largest required compression of the load sets."""
    slenderness: float = 0.0
    """The larger ``Lc/r`` with ``r`` of the steel section alone (H2.5b)."""


def expected_moment(section: ColumnSection, ry: float, *, major: bool) -> float:
    """The plastic moment with ``Ry Fy``, ``Rc f'c`` and ``1.25 fy`` of the bars."""
    profile = section.major if major else section.minor
    return profile.plastic(
        ry * section.steel.Fy, section.c2 * RC * section.fc, BAR_OVERSTRENGTH * section.fyr
    )


def reduced_moment(
    strengths: ColumnStrengths, compression: float, *, major: bool, method: Method
) -> float:
    """``Mpcc``: the nominal moment left with ``compression``, on the same curve as the check.

    The axial strength is that of the section, ``Pno``, without the reduction for length.
    """
    section = strengths.section
    nominal = (strengths.major if major else strengths.minor).nominal
    pno = squash_strength(section)[0]
    p = alpha_s(method) * max(compression, 0.0)
    share = p / pno
    if share >= 1.0:
        return 0.0
    if strengths.interaction == "h1":
        return nominal * min(9.0 / 8.0 * (1.0 - share), 1.0 - share / 2.0)
    if strengths.coefficients is not None:
        cp, cm = interaction_coefficients(section)
        if share >= cp:
            return nominal * cm * (1.0 - share) / (1.0 - cp)
        return nominal * (1.0 - (1.0 - cm) / cp * share)
    pc = section.c2 * section.fc * section.Ac
    return nominal * float(np.clip((pno - p) / (pno - pc), 0.0, 1.0))


def _core(enc: Encasement) -> tuple[float, float]:
    """The confined core, centre to centre of the hoop, along ``h`` and along ``b``."""
    out = 2.0 * (enc.bar_centre - enc.bar_diameter / 2.0 - enc.tie_diameter / 2.0)
    return enc.h - out, enc.b - out


def _walls(section: ColumnSection, spec: ColumnSeismic, ry: float) -> list[Requirement]:
    steel, round_ = section.steel, section.kind == "filled round"
    if spec.role == "brace":
        case, table = (6 if round_ else 5), "D1.1a"
    else:
        case, table = (18 if round_ else 17), "D1.1b"
    most = limit(case, steel.E, ry, steel.Fy, ductility=spec.ductility)
    name = f"Table {table} case {case} wall slenderness"
    return [
        Requirement(
            name, e.value <= most * (1 + 1e-9), f"{e.element} = {_fmt(e.value)} ≤ {_fmt(most)}"
        )
        for e in section.axial_elements
    ]


def seismic_requirements(
    strengths: ColumnStrengths,
    spec: ColumnSeismic,
    demand: SeismicDemand,
    *,
    ry: float,
    method: Method,
) -> list[Requirement]:
    """Every requirement of AISC 341-22 on one composite member, met or not."""
    section = strengths.section
    enc, inch = section.encasement, section.inch
    out: list[Requirement] = []

    def at_most(name: str, value: float, most: float) -> None:
        out.append(Requirement(name, value <= most * (1 + 1e-9), f"{_fmt(value)} ≤ {_fmt(most)}"))

    def at_least(name: str, value: float, least: float) -> None:
        out.append(Requirement(name, value >= least * (1 - 1e-9), f"{_fmt(value)} ≥ {_fmt(least)}"))

    if enc is None:
        out += _walls(section, spec, ry)
        if spec.role == "brace":
            at_most("F2.5b(a) Lc/r of the steel section", demand.slenderness, 200.0)
        return out

    high = spec.ductility == "high"
    least = min(enc.h, enc.b)
    ends = min(least / 2.0, 8.0 * enc.bar_diameter, 24.0 * enc.tie_diameter, 12.0 * inch)
    length = max(spec.clear_height / 6.0, enc.h, enc.b, 18.0 * inch)
    between = 2.0 * ends
    full_length = False
    if high:
        tight = min(6.0 * enc.bar_diameter, 6.0 * inch)
        ends, between = min(ends, tight), min(between, tight)
        pressed = alpha_s(method) * demand.compression
        pn = strengths.compression.nominal
        braced = spec.frame == "braced" and pressed > 0.2 * pn
        below = spec.discontinued and pressed > 0.1 * pn
        full_length = (braced or below) and not spec.steel_carries_gravity
    end_name, between_name = "D1.4b.1(a)", "D1.4b.1(c)"
    if high:
        end_name = between_name = "D1.4b.2(b)(2)"
    if full_length:
        closest = min(least / 4.0, 4.0 * inch)
        if closest < ends:
            ends, end_name = closest, "D1.4b.2(b)(3)"
        if closest < between:
            between, between_name = closest, "D1.4b.2(b)(3)"
    at_most(f"{end_name} tie spacing at the ends", spec.end_spacing, ends)
    at_most(f"{between_name} tie spacing between the ends", enc.tie_spacing, between)
    at_least("D1.4b.1(b) length of the end regions", spec.end_length, length)
    if not high:
        return out
    ratio = section.Asr / section.Ag
    at_least("D1.4b.2(a) least bar area over the gross area", ratio, 0.01)
    at_most("D1.4b.2(a) largest bar area over the gross area", ratio, 0.06)
    core_h, core_b = _core(enc)
    leg = np.pi * enc.tie_diameter**2 / 4.0
    if not spec.steel_carries_gravity:
        left = 1.0 - section.steel.Fy * section.As / strengths.compression.nominal
        spacing = max(spec.end_spacing, enc.tie_spacing)
        for legs, core, along in ((spec.legs_h, core_b, "h"), (spec.legs_b, core_h, "b")):
            needed = 0.09 * core * spacing * max(left, 0.0) * section.fc / enc.fyr
            at_least(f"D1-8 hoop area Ash of the legs along {along}", legs * leg, needed)
    if full_length:
        for legs, core, along in ((spec.legs_h, core_b, "h"), (spec.legs_b, core_h, "b")):
            at_most(
                f"D1.4b.2(b)(3) distance between the legs along {along}",
                core / (legs - 1),
                14.0 * inch,
            )
    if spec.frame == "moment":
        for major in (True, False):
            available = strengths.shear_major if major else strengths.shear_minor
            required = 2.0 * expected_moment(section, ry, major=major) / spec.clear_height
            if method == "ASD":
                required /= 1.5
            axis = "major" if major else "minor"
            at_least(
                f"D1.4b.2(e)(3) shear strength with hinges at both ends, {axis} axis",
                available.available,
                required,
            )
    return out


__all__ = [
    "BAR_OVERSTRENGTH",
    "RC",
    "SeismicDemand",
    "expected_moment",
    "reduced_moment",
    "seismic_requirements",
]
