"""What a project saves about its composite columns (Design → Composite Columns).

``DesignSettings.composite_columns`` is ``None`` until the user opens the dialog, so a
project that never used it saves byte-identical. A composite column is a *section*
defined once by its name; every member whose section (or shape override) carries that
name is checked with it, as with the built-up shapes. Lengths, stresses and unit
weights are in the project's units.

Kept apart from :mod:`core.design.composite_column`, which computes with it:
``core.design.settings`` imports this model and ``Project`` imports the settings.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, model_validator

from opensees_studio.core._base import omit_when_default

ColumnInteraction = Literal["plastic", "h1"]


class SteelBox(BaseModel):
    """A box welded from four plates of one thickness, to be filled with concrete."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    h: PositiveFloat = Field(..., description="Overall depth.")
    b: PositiveFloat = Field(..., description="Overall width.")
    t: PositiveFloat = Field(..., description="Plate thickness.")

    @model_validator(mode="after")
    def _hollow(self) -> SteelBox:
        if 2.0 * self.t >= min(self.h, self.b):
            raise ValueError("The plates (2 t) take the whole box: there is no room for concrete.")
        return self


class Encasement(BaseModel):
    """The rectangular concrete around a steel shape, and its bars and ties."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("anchors")

    h: PositiveFloat = Field(..., description="Concrete size along the depth of the steel shape.")
    b: PositiveFloat = Field(..., description="Concrete size along its flanges.")
    bar_diameter: PositiveFloat = Field(..., description="Longitudinal bar diameter.")
    bars_h: int = Field(default=3, ge=2, le=20, description="Bars on each face of size h.")
    bars_b: int = Field(default=3, ge=2, le=20, description="Bars on each face of size b.")
    bar_centre: PositiveFloat = Field(..., description="Concrete face to the centre of the bars.")
    fyr: PositiveFloat = Field(..., description="Yield stress of the bars and the ties.")
    tie_diameter: PositiveFloat
    tie_spacing: PositiveFloat
    anchors: bool = Field(
        default=False,
        description="Steel anchors join the shape and the concrete, so the plastic moment is "
        "that of the composite section (I3.3a(3)); without them, the steel's alone.",
    )

    @property
    def bar_count(self) -> int:
        return 2 * self.bars_h + 2 * self.bars_b - 4

    @property
    def bar_area(self) -> float:
        return math.pi * self.bar_diameter**2 / 4.0

    @model_validator(mode="after")
    def _bars_inside(self) -> Encasement:
        if 2.0 * self.bar_centre >= min(self.h, self.b):
            raise ValueError("The bars do not fit: their distance to the face passes the middle.")
        return self


class CompositeColumn(BaseModel):
    """A filled HSS, pipe or box, or a W-shape encased in reinforced concrete.

    With ``encasement`` it is an encased member and ``steel`` an I-shape; without it a
    filled one, and ``steel`` an HSS or a pipe, or ``box`` gives the plates.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("steel", "box", "lightweight", "encasement")

    name: str = Field(..., min_length=1, description="The name sections and members refer to.")
    steel: str = Field(default="", description="AISC shape; empty for a box of plates.")
    box: SteelBox | None = None
    fy: PositiveFloat = Field(..., description="Yield stress of the steel shape.")
    fc: PositiveFloat = Field(..., description="Specified compressive strength f'c.")
    wc: PositiveFloat = Field(..., description="Unit weight of the concrete (force per volume).")
    lightweight: bool = False
    encasement: Encasement | None = None

    @model_validator(mode="after")
    def _one_steel(self) -> CompositeColumn:
        if bool(self.steel.strip()) == (self.box is not None):
            raise ValueError(f"{self.name}: give an AISC shape or a box of plates, one of them.")
        if self.box is not None and self.encasement is not None:
            raise ValueError(f"{self.name}: a box is filled, not encased.")
        return self


class CompositeColumnSettings(BaseModel):
    """The composite column sections of a project and how they are checked."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("columns", "interaction")

    columns: list[CompositeColumn] = Field(default_factory=list)
    interaction: ColumnInteraction = Field(
        default="plastic",
        description="'plastic': C-I5-1 (compact and encased) or I5-1 (noncompact and "
        "slender); 'h1': the equations of H1.1, more conservative.",
    )

    @model_validator(mode="after")
    def _names_once(self) -> CompositeColumnSettings:
        names = [c.name.strip().upper() for c in self.columns]
        twice = next((n for n in names if names.count(n) > 1), None)
        if twice is not None:
            raise ValueError(f"The name {twice} is used twice.")
        return self

    def by_name(self) -> dict[str, CompositeColumn]:
        """Columns by upper-case name (names are matched case-blind)."""
        return {c.name.strip().upper(): c for c in self.columns}


__all__ = [
    "ColumnInteraction",
    "CompositeColumn",
    "CompositeColumnSettings",
    "Encasement",
    "SteelBox",
]
