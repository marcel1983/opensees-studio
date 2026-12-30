"""The steel sections of several parts a project defines (Design → Built-Up Shapes).

Boxes of four plates, W-shapes with cover plates and pairs of rolled shapes. Kept
apart from :mod:`core.design.compound`, which turns them into the shapes the member
check uses: ``core.design.settings`` imports this model and ``Project`` imports the
settings, so it must not pull the checks back in.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    PositiveFloat,
    model_validator,
)

#: Which way two channels face: web against web, or flange tips towards each other.
Facing = Literal["backs", "toes"]


class PlateBox(BaseModel):
    """A doubly symmetric box welded from four plates, the flanges over the webs."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    kind: Literal["box"] = "box"
    name: str = Field(min_length=1, description="The name sections and members refer to.")
    d: PositiveFloat = Field(description="Overall depth.")
    b: PositiveFloat = Field(description="Overall width: the flange plates' width.")
    tf: PositiveFloat = Field(description="Flange plate thickness.")
    tw: PositiveFloat = Field(description="Thickness of each web plate.")

    @model_validator(mode="after")
    def _hollow(self) -> PlateBox:
        if 2.0 * self.tf >= self.d or 2.0 * self.tw >= self.b:
            raise ValueError(f"{self.name}: the plates leave no hollow inside.")
        return self


class CoverPlatedShape(BaseModel):
    """A rolled I-shape with an equal plate welded on each flange, over the whole member."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    kind: Literal["cover_plated"] = "cover_plated"
    name: str = Field(min_length=1, description="The name sections and members refer to.")
    shape: str = Field(min_length=1, description="The AISC W, M, S or HP shape.")
    plate_width: PositiveFloat
    plate_thickness: PositiveFloat


class DoubleSection(BaseModel):
    """Two equal rolled shapes side by side, joined at intervals: channels, W or HSS."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)

    kind: Literal["double"] = "double"
    name: str = Field(min_length=1, description="The name sections and members refer to.")
    shape: str = Field(min_length=1, description="The AISC C, MC, W, M, S, HP or HSS shape.")
    facing: Facing = Field(default="backs", description="How two channels face each other.")
    gap: NonNegativeFloat = Field(default=0.0, description="Clear distance between the two shapes.")
    connectors: Literal["welded", "snug"] = Field(
        default="welded",
        description="Welded or pretensioned-bolt connectors (E6-2), or snug-tight bolts (E6-1).",
    )
    connector_spacing: PositiveFloat = Field(
        description="Distance a between the connectors or the battens, centre to centre."
    )
    batten_length: PositiveFloat | None = Field(
        default=None, description="Batten dimension along the member; None = no battens."
    )
    batten_thickness: PositiveFloat | None = Field(
        default=None, description="Thickness of the batten on each side of the pair."
    )

    @model_validator(mode="after")
    def _battens(self) -> DoubleSection:
        if (self.batten_length is None) != (self.batten_thickness is None):
            raise ValueError(f"{self.name}: give both dimensions of the battens, or neither.")
        if self.batten_length is not None and self.gap <= 0.0:
            raise ValueError(f"{self.name}: battens need a gap between the two shapes.")
        if self.batten_length is not None and self.batten_length >= self.connector_spacing:
            raise ValueError(f"{self.name}: the battens are longer than their spacing.")
        return self


CompoundSection = Annotated[
    PlateBox | CoverPlatedShape | DoubleSection, Field(discriminator="kind")
]

__all__ = ["CompoundSection", "CoverPlatedShape", "DoubleSection", "Facing", "PlateBox"]
