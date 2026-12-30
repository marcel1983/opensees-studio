"""What a project saves about its composite plate shear walls (Design → Composite Plate Walls).

``DesignSettings.composite_walls`` is ``None`` until the user opens the dialog, so a
project that never used it saves byte-identical. A wall, or a coupling beam, is a
*section* defined once by its name; every frame member whose section carries that name is
checked with it, as with the composite columns. A wall is modelled as one line of members
at its centroid. Lengths, stresses and unit weights are in the project's units.

Kept apart from :mod:`core.design.composite_wall`, which computes with it.
"""

from __future__ import annotations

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

WallShape = Literal["planar", "C", "I", "L"]
WallEnds = Literal["closure", "half_round", "round"]
WallSystem = Literal["none", "uncoupled", "coupled"]


class WallTies(BaseModel):
    """The bars that join the two plates of a wall, on a grid."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("base_vertical", "base_horizontal")

    diameter: PositiveFloat
    fy: PositiveFloat = Field(..., description="Yield stress of the ties.")
    vertical: PositiveFloat = Field(..., description="Spacing up the wall, centre to centre.")
    horizontal: PositiveFloat = Field(..., description="Spacing along the wall.")
    base_vertical: NonNegativeFloat = Field(
        default=0.0, description="Spacing up the wall where it yields (the base); 0: the same."
    )
    base_horizontal: NonNegativeFloat = Field(
        default=0.0, description="Spacing along the wall where it yields; 0: the same."
    )

    @property
    def largest(self) -> float:
        return max(self.vertical, self.horizontal)

    def at_base(self) -> tuple[float, float]:
        """``(vertical, horizontal)`` spacing in the yielding region."""
        return self.base_vertical or self.vertical, self.base_horizontal or self.horizontal


class CompositeWall(BaseModel):
    """Two steel plates with concrete between them, straight or with flange walls.

    The flange walls of a C or an I are at both ends of the web wall and that of an L at
    its start; the free ends have a closure plate. Only a straight wall can have round ends.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default(
        "shape", "flange", "flange_thickness", "ends", "end_diameter", "system", "height"
    )

    name: str = Field(..., min_length=1, description="The name sections and members refer to.")
    shape: WallShape = "planar"
    length: PositiveFloat = Field(..., description="Overall length Lw of the web wall.")
    thickness: PositiveFloat = Field(..., description="Overall thickness tsc of the web wall.")
    plate: PositiveFloat = Field(..., description="Thickness of each steel plate.")
    end_plate: PositiveFloat = Field(
        ..., description="Thickness of the closure plates, or of the round ends."
    )
    flange: NonNegativeFloat = Field(default=0.0, description="Overall length of a flange wall.")
    flange_thickness: NonNegativeFloat = Field(
        default=0.0, description="Overall thickness of the flange walls; 0: the web wall's."
    )
    ends: WallEnds = "closure"
    end_diameter: NonNegativeFloat = Field(
        default=0.0, description="Outside diameter of the round tubes at the ends."
    )
    fy: PositiveFloat = Field(..., description="Yield stress of the plates.")
    fc: PositiveFloat = Field(..., description="Specified compressive strength f'c.")
    wc: PositiveFloat = Field(..., description="Unit weight of the concrete (force per volume).")
    ties: WallTies
    system: WallSystem = Field(
        default="none", description="AISC 341: H7 (uncoupled), H8 (coupled), or not seismic."
    )
    height: NonNegativeFloat = Field(
        default=0.0, description="Height hw of the wall; 0: from the model."
    )

    @property
    def flange_width(self) -> float:
        """The overall thickness of the flange walls."""
        return self.flange_thickness or self.thickness

    @model_validator(mode="after")
    def _fits(self) -> CompositeWall:
        if 2.0 * self.plate >= self.thickness:
            raise ValueError(f"{self.name}: the plates leave no room for the concrete.")
        flanges = {"planar": 0, "L": 1, "C": 2, "I": 2}[self.shape]
        if flanges:
            if self.ends != "closure":
                raise ValueError(f"{self.name}: only a straight wall has round ends.")
            if self.flange <= self.thickness:
                raise ValueError(f"{self.name}: the flange wall must be longer than tsc.")
            if 2.0 * self.plate >= self.flange_width:
                raise ValueError(f"{self.name}: the plates leave no room in the flange walls.")
            if self.length <= flanges * self.flange_width + self.end_plate:
                raise ValueError(f"{self.name}: the flange walls take the whole length.")
        elif self.ends == "round":
            if self.end_diameter < self.thickness:
                raise ValueError(f"{self.name}: the tubes are at least as wide as the wall.")
            if self.length <= 2.0 * self.end_diameter:
                raise ValueError(f"{self.name}: the two tubes take the whole length.")
        elif self.length <= max(self.thickness, 2.0 * self.end_plate):
            raise ValueError(f"{self.name}: a wall is longer than it is thick.")
        if self.ends != "closure" and 2.0 * self.end_plate >= self.thickness:
            raise ValueError(f"{self.name}: the round ends leave no room for the concrete.")
        if self.system == "uncoupled" and self.shape == "L":
            raise ValueError(f"{self.name}: H7 covers straight, C and I walls, not an L.")
        if self.system == "coupled" and self.ends != "closure":
            raise ValueError(f"{self.name}: the walls of H8 have closure plates.")
        return self


class FilledCouplingBeam(BaseModel):
    """A box of four plates filled with concrete that joins two walls (H8.5)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("clear_span")

    name: str = Field(..., min_length=1, description="The name sections and members refer to.")
    h: PositiveFloat = Field(..., description="Overall depth.")
    b: PositiveFloat = Field(..., description="Overall width.")
    tf: PositiveFloat = Field(..., description="Thickness of the flanges, between the webs.")
    tw: PositiveFloat = Field(..., description="Thickness of the webs, over the whole depth.")
    fy: PositiveFloat = Field(..., description="Yield stress of the plates.")
    fc: PositiveFloat = Field(..., description="Specified compressive strength f'c.")
    wc: PositiveFloat = Field(..., description="Unit weight of the concrete (force per volume).")
    clear_span: NonNegativeFloat = Field(
        default=0.0, description="Clear span Lcb between walls; 0: from the member."
    )

    @model_validator(mode="after")
    def _hollow(self) -> FilledCouplingBeam:
        if 2.0 * self.tf >= self.h or 2.0 * self.tw >= self.b:
            raise ValueError(f"{self.name}: the plates leave no room for the concrete.")
        return self


class CompositeWallSettings(BaseModel):
    """The composite plate walls and coupling beams of a project."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)
    serialize_without_defaults = omit_when_default("walls", "beams")

    walls: list[CompositeWall] = Field(default_factory=list)
    beams: list[FilledCouplingBeam] = Field(default_factory=list)

    @model_validator(mode="after")
    def _names_once(self) -> CompositeWallSettings:
        names = [i.name.strip().upper() for i in self._items()]
        twice = next((n for n in names if names.count(n) > 1), None)
        if twice is not None:
            raise ValueError(f"The name {twice} is used twice.")
        return self

    def by_name(self) -> dict[str, CompositeWall | FilledCouplingBeam]:
        """Walls and beams by upper-case name (names are matched case-blind)."""
        return {i.name.strip().upper(): i for i in self._items()}

    def _items(self) -> list[CompositeWall | FilledCouplingBeam]:
        return [*self.walls, *self.beams]


__all__ = [
    "CompositeWall",
    "CompositeWallSettings",
    "FilledCouplingBeam",
    "WallEnds",
    "WallShape",
    "WallSystem",
    "WallTies",
]
