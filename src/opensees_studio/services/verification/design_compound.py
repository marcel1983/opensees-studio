"""Compound steel sections of AISC 360: boxes of plates, cover plates and pairs of shapes."""

from __future__ import annotations

import math
from typing import Any

from opensees_studio.services.verification.base import Case, Check
from opensees_studio.services.verification.sources import AISC_360_22, READ, Citation

_E, _G, _FY = 29000.0, 11200.0, 50.0  # ksi


def _shape(spec: Any) -> tuple[Any, Any]:
    from opensees_studio.core.design.aisc360 import Steel
    from opensees_studio.core.units import UnitSystem
    from opensees_studio.services.steel_design import compound_shape

    return compound_shape(spec, UnitSystem.US_IN_KIP), Steel(Fy=_FY, E=_E, G=_G)


def _column(fe: float) -> float:
    """E3-2 and E3-3 with the reduction written as an exponential of base e."""
    if _FY / fe <= 2.25:
        return _FY * math.exp(math.log(0.658) * _FY / fe)
    return 0.877 * fe


def _box() -> list[Check]:
    """A 24 x 18 in. box, flanges 1/2 in., webs 5/8 in.: slender flange in compression."""
    from opensees_studio.core.design.compound_model import PlateBox

    shape, steel = _shape(PlateBox(name="BOX", d=24.0, b=18.0, tf=0.5, tw=0.625))
    # Plate by plate: two flanges 18 x 1/2 at 11.75 in. and two webs 23 x 5/8 at 8.6875 in.
    area = 2 * 18 * 0.5 + 2 * 23 * 0.625
    ix = 2 * (18 * 0.5**3 / 12 + 9 * 11.75**2) + 2 * 0.625 * 23**3 / 12
    iy = 2 * 0.5 * 18**3 / 12 + 2 * (23 * 0.625**3 / 12 + 14.375 * 8.6875**2)
    zx = 2 * 9 * 11.75 + 2 * 2 * (11.5 * 0.625) * 5.75
    # Compression over 30 ft about both axes: y governs; b/t = 33.5 of the flange, 36.8 of the web.
    fe = math.pi**2 * _E * iy / area / 360.0**2
    fcr = _column(fe)
    limit = 1.49 * math.sqrt(_E / _FY)
    effective = area
    for b, t in ((16.75, 0.5), (23.0, 0.625)):
        if b / t > limit * math.sqrt(_FY / fcr):
            fel = (1.31 * limit / (b / t)) ** 2 * _FY
            root = math.sqrt(fel / fcr)
            effective -= 2 * t * b * (1 - root * (1 - 0.18 * root))
    # Flexure about x: the flange is noncompact (F7-2), the web compact.
    sx = ix / 12.0
    slope = (33.5 - 1.12 * math.sqrt(_E / _FY)) / (0.37 * math.sqrt(_E / _FY))
    mn = _FY * zx - (_FY * zx - _FY * sx) * slope
    comp = shape.compression(steel, "LRFD", length_x=360.0, length_y=360.0)
    bend = shape.flexure_major(steel, "LRFD", unbraced=0.0)
    shear = shape.shear_major(steel, "LRFD", length=360.0)
    return [
        Check("Box, Ix", "in⁴", shape.Ix, ix, 1e-9),
        Check("Box, Iy", "in⁴", shape.Iy, iy, 1e-9),
        Check("Box, Pn over 30 ft", "kip", comp.nominal, fcr * effective, 1e-6),
        Check("Box, Mn", "kip-in", bend.nominal, mn, 2e-3),
        Check("Box, Vn", "kip", shear.nominal, 0.6 * _FY * 2 * 23 * 0.625, 1e-9),
    ]


def _cover_plates() -> list[Check]:
    """A W14X90 with plates of 12 x 3/4 in.: A 26.5, Ix 999, Iy 362, Zx 157, d 14.0, J 4.06."""
    from opensees_studio.core.design.compound_model import CoverPlatedShape

    spec = CoverPlatedShape(name="CP", shape="W14X90", plate_width=12.0, plate_thickness=0.75)
    shape, steel = _shape(spec)
    area, arm = 26.5 + 2 * 9.0, 7.375
    ix = 999.0 + 2 * (9.0 * arm**2 + 12 * 0.75**3 / 12)
    iy = 362.0 + 2 * 0.75 * 12.0**3 / 12
    zx = 157.0 + 2 * 9.0 * arm
    pn = area * _column(math.pi**2 * _E * iy / area / 240.0**2)
    comp = shape.compression(steel, "LRFD", length_x=240.0, length_y=240.0)
    # Half flange b/t = 7.25/0.71 = 10.2 (limit 9.15): F3-1.
    sx = 2.0 * ix / 15.5
    slope = (14.5 / 2 / 0.71 - 0.38 * math.sqrt(_E / _FY)) / (0.62 * math.sqrt(_E / _FY))
    mn = _FY * zx - (_FY * zx - 0.7 * _FY * sx) * slope
    bend = shape.flexure_major(steel, "LRFD", unbraced=0.0)
    return [
        Check("Cover plates, Ix", "in⁴", shape.Ix, ix, 1e-9),
        Check("Cover plates, Pn over 20 ft", "kip", comp.nominal, pn, 1e-6),
        Check("Cover plates, Mn", "kip-in", bend.nominal, mn, 2e-3),
        Check("Cover plates, Q/I", "1/in", shape.shear_flow, 9.0 * arm / ix, 1e-9),
    ]


def _pair() -> list[Check]:
    """Two C10X20 toe to toe, 4 in. apart, joined every 36 in.: A 5.87, Ix 78.9, Iy 2.80."""
    from opensees_studio.core.design.compound_model import DoubleSection

    spec = DoubleSection(
        name="2C",
        shape="C10X20",
        facing="toes",
        gap=4.0,
        connector_spacing=36.0,
        batten_length=6.0,
        batten_thickness=0.375,
    )
    shape, steel = _shape(spec)
    a, iy1 = 5.87, 2.80
    e = 2.74 - 0.606 + 2.0  # flange width less the centroid from the back, and half the gap
    iy = 2 * (iy1 + a * e**2)
    ry = math.sqrt(iy / (2 * a))
    ri = 0.690
    slenderness = math.hypot(480.0 / ry, 0.86 * 36.0 / ri)
    # Forty feet about y, ten about x.
    pn = 2 * a * _column(math.pi**2 * _E / slenderness**2)
    comp = shape.compression(steel, "LRFD", length_x=120.0, length_y=480.0)
    # Shear along x: each channel bends over half a panel, V a / 4 = φ Mn; Zy = 2.70, Sy = 1.31.
    shear = shape.shear_minor(steel, "LRFD", length=480.0)
    chord = min(_FY * 2.70, 1.6 * _FY * 1.31)
    return [
        Check("Pair, Iy", "in⁴", shape.Iy, iy, 5e-3),
        Check("Pair, Pn with (Lc/r)m", "kip", comp.nominal, pn, 5e-3),
        Check("Pair, Vn of the panels", "kip", shear.nominal, 4 * chord / 36.0, 5e-3),
    ]


def _compound() -> list[Check]:
    return [*_box(), *_cover_plates(), *_pair()]


CASES = [
    Case(
        "D-73",
        "AISC 360: boxes, cover plates and pairs of shapes",
        "Design, AISC 360-22",
        "Properties from the plates one by one, compression with E7 and with the modified "
        "slenderness of E6-2b, local buckling in flexure and the shear of the panels between "
        "battens as a Vierendeel girder, by hand.",
        "Box of 24 x 18 in. with 1/2 and 5/8 in. plates; W14X90 with 12 x 3/4 in. plates; two "
        "C10X20 toe to toe, 4 in. apart, joined every 36 in. Fy = 50 ksi.",
        _compound,
        source=(Citation(AISC_360_22, item="E3, E6.1, E7, F3, F7, F13.3 and G4", checked=READ),),
    ),
]
