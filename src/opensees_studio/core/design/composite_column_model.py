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

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    PositiveFloat,
    model_validator,
)

from opensees_studio.core._base import omit_when_default

ColumnInteraction = Literal["plastic", "h1"]
LoadedPart = Literal["steel", "concrete", "both"]
TransferMechanism = Literal["bond", "bearing", "anchors"]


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


class BearingPlates(BaseModel):
    """Internal plates that bear on the concrete: a ring inside a filled section, or a
    plate each side of the web, between the flanges, of an encased shape."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    thickness: PositiveFloat
    fy: PositiveFloat = Field(..., description="Yield stress of the plates.")
    projection: NonNegativeFloat = Field(
        default=0.0, description="Filled section: how far the ring reaches in from the wall."
    )
    clip: NonNegativeFloat = Field(
        default=0.0, description="Encased shape: leg of the two clipped corners at the web."
    )
    sets: int = Field(default=1, ge=1, le=20, description="Levels with plates.")


class ColumnStuds(BaseModel):
    """Headed studs inside the load introduction length, in rows across the steel."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("tension")

    diameter: PositiveFloat
    length: PositiveFloat = Field(..., description="Base to top of the head, once installed.")
    fu: PositiveFloat = Field(..., description="Tensile strength of the studs.")
    faces: int = Field(default=2, ge=1, le=4, description="Faces with studs (two flanges: 2).")
    per_face: int = Field(default=2, ge=1, le=10, description="Studs in a row on each face.")
    gage: PositiveFloat = Field(..., description="Distance between the studs of a row.")
    rows: int = Field(default=4, ge=1, le=100, description="Rows in the introduction length.")
    spacing: PositiveFloat = Field(..., description="Distance between rows, along the column.")
    tension: NonNegativeFloat = Field(
        default=0.0, description="Required tension of each stud, from the connection."
    )

    @property
    def count(self) -> int:
        return self.faces * self.per_face * self.rows


class LoadTransfer(BaseModel):
    """How the force of a joint gets into the composite section (I6)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("connection_depth", "plates", "studs")

    applied_to: LoadedPart = Field(default="steel", description="What the connection loads.")
    mechanism: TransferMechanism = "bond"
    connection_depth: NonNegativeFloat = Field(
        default=0.0, description="Depth of the connection: the load transfer region (I6.4)."
    )
    plates: BearingPlates | None = None
    studs: ColumnStuds | None = None

    @model_validator(mode="after")
    def _has_its_parts(self) -> LoadTransfer:
        if self.mechanism == "bearing" and self.plates is None:
            raise ValueError("Direct bearing needs the internal plates.")
        if self.mechanism == "anchors" and self.studs is None:
            raise ValueError("The shear connection needs the studs.")
        return self


class ColumnSeismic(BaseModel):
    """The ductility AISC 341 asks of a composite member, and its bars for it."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("discontinued", "steel_carries_gravity")

    ductility: Literal["moderate", "high"] = "high"
    role: Literal["column", "brace"] = "column"
    frame: Literal["moment", "braced"] = "moment"
    clear_height: NonNegativeFloat = Field(default=0.0, description="Encased: clear height.")
    end_spacing: NonNegativeFloat = Field(
        default=0.0, description="Encased: tie spacing in the end regions."
    )
    end_length: NonNegativeFloat = Field(
        default=0.0, description="Encased: length of the end regions, from the joint faces."
    )
    legs_h: int = Field(default=2, ge=2, le=20, description="Tie legs parallel to the size h.")
    legs_b: int = Field(default=2, ge=2, le=20, description="Tie legs parallel to the size b.")
    discontinued: bool = Field(
        default=False, description="Holds a wall or a braced frame that stops above (D1.4b.2(d))."
    )
    steel_carries_gravity: bool = Field(
        default=False,
        description="The steel shape alone resists 1.0D + 0.5L: D1-8 and the full-length "
        "confinement are waived.",
    )


class CompositeColumn(BaseModel):
    """A filled HSS, pipe or box, or a W-shape encased in reinforced concrete.

    With ``encasement`` it is an encased member and ``steel`` an I-shape; without it a
    filled one, and ``steel`` an HSS or a pipe, or ``box`` gives the plates.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default(
        "steel", "box", "lightweight", "encasement", "transfer", "seismic"
    )

    name: str = Field(..., min_length=1, description="The name sections and members refer to.")
    steel: str = Field(default="", description="AISC shape; empty for a box of plates.")
    box: SteelBox | None = None
    fy: PositiveFloat = Field(..., description="Yield stress of the steel shape.")
    fc: PositiveFloat = Field(..., description="Specified compressive strength f'c.")
    wc: PositiveFloat = Field(..., description="Unit weight of the concrete (force per volume).")
    lightweight: bool = False
    encasement: Encasement | None = None
    transfer: LoadTransfer | None = Field(
        default=None, description="Load transfer at its joints (I6); None: not checked."
    )
    seismic: ColumnSeismic | None = Field(
        default=None, description="Its seismic detailing (AISC 341-22); None: not checked."
    )

    @model_validator(mode="after")
    def _seismic_fits(self) -> CompositeColumn:
        if self.seismic is not None and self.encasement is not None:
            if self.seismic.role == "brace":
                raise ValueError(f"{self.name}: a composite brace is filled, not encased (H2).")
            if (
                min(self.seismic.clear_height, self.seismic.end_spacing, self.seismic.end_length)
                <= 0.0
            ):
                raise ValueError(
                    f"{self.name}: give the clear height, and the spacing and length of the ties "
                    "at the ends."
                )
        return self

    @model_validator(mode="after")
    def _one_steel(self) -> CompositeColumn:
        if bool(self.steel.strip()) == (self.box is not None):
            raise ValueError(f"{self.name}: give an AISC shape or a box of plates, one of them.")
        if self.box is not None and self.encasement is not None:
            raise ValueError(f"{self.name}: a box is filled, not encased.")
        if self.encasement is not None and self.transfer is not None:
            if self.transfer.mechanism == "bond":
                raise ValueError(f"{self.name}: bond does not count in an encased shape (I6.3).")
            if self.transfer.studs is not None and self.transfer.studs.faces != 2:
                raise ValueError(f"{self.name}: the studs of an encased shape go on its 2 flanges.")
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
    "BearingPlates",
    "ColumnInteraction",
    "ColumnSeismic",
    "ColumnStuds",
    "CompositeColumn",
    "CompositeColumnSettings",
    "Encasement",
    "LoadTransfer",
    "LoadedPart",
    "SteelBox",
    "TransferMechanism",
]
