"""The analysis sections of the boxes, cover-plated shapes and pairs of a project.

``core.design.compound`` holds the sections and :func:`services.steel_design.compound_shape`
brings their rolled shapes from the table; this module turns them into elastic
sections and says what each kind can be made from. No Qt, no OpenSees.
"""

from __future__ import annotations

from typing import Any

from opensees_studio.core.aisc import shapes_of
from opensees_studio.core.design.aisc360 import I_SHAPE_FAMILIES
from opensees_studio.core.design.aisc360_shapes import RECT_HSS_FAMILIES
from opensees_studio.core.design.compound import BoxShape, CoveredShape
from opensees_studio.core.design.compound_model import (
    CompoundSection,
    CoverPlatedShape,
    DoubleSection,
    PlateBox,
)
from opensees_studio.core.sections import (
    ElasticSection,
    SectionShape,
    TubeShape,
    WideFlangeShape,
)
from opensees_studio.core.units import UnitSystem, length_scale, stress_scale
from opensees_studio.services.steel_design import compound_shape

#: What each kind of section can take, by table family.
COVERED_FAMILIES = tuple(sorted(I_SHAPE_FAMILIES, key="WMSHP".index))
PAIR_FAMILIES = ("C", "MC", *COVERED_FAMILIES, *sorted(RECT_HSS_FAMILIES))


def shape_choices(kind: str) -> list[str]:
    """The rolled shapes a ``cover_plated`` or a ``double`` section can be made of."""
    families = COVERED_FAMILIES if kind == "cover_plated" else PAIR_FAMILIES
    return [shape.name for family in families for shape in shapes_of(family)]


def default_section(kind: str, name: str, units: Any) -> CompoundSection:
    """What a section added in the dialog starts from."""
    inch = length_scale(UnitSystem.US_IN_KIP, units)
    if kind == "box":
        return PlateBox(name=name, d=16.0 * inch, b=16.0 * inch, tf=0.75 * inch, tw=0.75 * inch)
    if kind == "cover_plated":
        return CoverPlatedShape(
            name=name, shape="W14X90", plate_width=12.0 * inch, plate_thickness=0.75 * inch
        )
    return DoubleSection(
        name=name,
        shape="C10X20",
        facing="toes",
        gap=4.0 * inch,
        connector_spacing=24.0 * inch,
        batten_length=6.0 * inch,
        batten_thickness=0.375 * inch,
    )


def _drawing(spec: CompoundSection, shape: Any) -> SectionShape | None:
    """How the section is drawn; a pair with its gap has no drawing of its own."""
    if isinstance(shape, BoxShape) and isinstance(spec, PlateBox):
        return TubeShape(d=spec.d, b=spec.b, t=min(spec.tf, spec.tw))
    if isinstance(shape, CoveredShape):
        return WideFlangeShape(
            d=shape.d, bf=shape.width, tw=shape.base.tw, tf=shape.base.tf + shape.tp
        )
    return None


def analysis_section(
    spec: CompoundSection, units: Any, *, section_id: int, ndm: int
) -> ElasticSection:
    """The elastic section of ``spec``, oriented as a rolled shape's (``Iy = Ix`` in 3D).

    Raises:
        KeyError, ValueError: its rolled shape is not in the table or cannot be used.
    """
    shape = compound_shape(spec, units)
    ksi = stress_scale(UnitSystem.US_IN_KIP, units)
    iz, iy = (shape.Iy, shape.Ix) if ndm == 3 else (shape.Ix, shape.Iy)
    return ElasticSection(
        id=section_id,
        name=spec.name,
        E=29000.0 * ksi,
        G=11200.0 * ksi,
        A=shape.A,
        Iz=iz,
        Iy=iy,
        J=shape.J,
        shape=_drawing(spec, shape),
    )


__all__ = [
    "COVERED_FAMILIES",
    "PAIR_FAMILIES",
    "analysis_section",
    "default_section",
    "shape_choices",
]
