"""The file the Revit link exchanges: Revit's analytical model, in SI.

Revit does not export its analytical model to IFC, so an add-in inside Revit
writes it to this file (``.osrevit``, JSON) and File → Import → Revit reads it.
Everything that depends on Revit's API stays in the add-in, and everything that
depends on this application stays here; the file is the whole contract between
the two, so it states its conventions instead of leaving them to be guessed:

- **Units** are always metres, newtons, radians, pascals and kg/m³, whatever
  either program shows.
- **Axes** are Revit's internal ones, Z up. Every vector is global: the add-in
  has already turned what Revit keeps in a member's or a work plane's axes.
- **Ids** are Revit's ``UniqueId``: they survive saving, synchronising and
  editing the element, which is what a later update needs.
- A member's section stands along ``depth_direction``, a global vector, and its
  releases are named by what they release (``torsion``, ``strong``, ``weak``),
  so neither program has to know the other's local axes.

An unknown key is ignored, so a newer add-in can add information; a change that
an older reader would get wrong raises :data:`EXCHANGE_VERSION`.

No Qt, no OpenSees.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, PositiveFloat, model_validator

EXCHANGE_FORMAT = "opensees-studio-revit"
EXCHANGE_VERSION = 1
EXCHANGE_SUFFIX = ".osrevit"

Point = tuple[float, float, float]
"""A point or a vector in global axes."""

Ring = Annotated[list[Point], Field(min_length=3)]
Fixity = Literal["fixed", "free"] | PositiveFloat
"""A direction of a support: fixed, free, or the stiffness of its spring."""
Release = Literal["axial", "shear", "torsion", "strong", "weak"]
"""What a member's end does not carry; ``strong`` is the moment about the strong axis."""


class _Record(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False, frozen=True)


class RevitSource(_Record):
    """Where the file comes from."""

    application: str = ""
    document: str = ""
    exported_at: str = ""


class RevitLevel(_Record):
    id: str
    name: str = ""
    elevation: float


class RevitMaterial(_Record):
    """A material's structural asset; what Revit does not know is left out."""

    id: str
    name: str
    kind: Literal["steel", "concrete", "other"] = "other"
    E: PositiveFloat | None = None
    G: PositiveFloat | None = None
    nu: float | None = Field(default=None, ge=0.0, lt=0.5)
    density: NonNegativeFloat | None = None
    fy: PositiveFloat | None = None
    fu: PositiveFloat | None = None
    fc: PositiveFloat | None = None


class RevitShape(_Record):
    """A section's dimensions: ``d`` along the depth, ``b`` across it."""

    kind: Literal["I", "channel", "tee", "angle", "tube", "pipe", "rectangle", "round"]
    d: PositiveFloat
    b: PositiveFloat | None = None
    tw: PositiveFloat | None = Field(default=None, description="Web, or the wall of a tube.")
    tf: PositiveFloat | None = None


class RevitSection(_Record):
    """A framing or column type."""

    id: str
    name: str
    family: str = ""
    shape: RevitShape | None = None
    A: PositiveFloat | None = None
    I_strong: PositiveFloat | None = None
    I_weak: PositiveFloat | None = None
    J: PositiveFloat | None = None


class RevitReleases(_Record):
    start: tuple[Release, ...] = ()
    end: tuple[Release, ...] = ()


class RevitMember(_Record):
    """An analytical member; a curved one is given as the chords of its axis."""

    id: str
    mark: str = ""
    role: Literal["beam", "column", "brace", "member"] = "member"
    axis: list[Point] = Field(min_length=2)
    section: str | None = None
    material: str | None = None
    depth_direction: Point | None = None
    releases: RevitReleases = RevitReleases()


class RevitPanel(_Record):
    """An analytical panel: a flat floor or wall, with its openings."""

    id: str
    mark: str = ""
    role: Literal["floor", "wall", "panel"] = "panel"
    contour: Ring
    openings: list[Ring] = Field(default_factory=list)
    thickness: PositiveFloat | None = None
    material: str | None = None


class RevitSupport(_Record):
    """A boundary condition: at a point, or along a line (``points`` holds one or two)."""

    id: str
    points: list[Point] = Field(min_length=1, max_length=2)
    fixity: tuple[Fixity, Fixity, Fixity, Fixity, Fixity, Fixity]
    axes: tuple[Point, Point, Point] | None = Field(
        default=None, description="The directions ``fixity`` acts along; None for global."
    )


class RevitLoadCase(_Record):
    id: str
    name: str
    nature: str = Field(default="", description="dead, live, wind, snow, seismic…")


class _Load(_Record):
    id: str
    case: str
    host: str | None = Field(default=None, description="The member or panel it was drawn on.")


class RevitPointLoad(_Load):
    point: Point
    force: Point = (0.0, 0.0, 0.0)
    moment: Point = (0.0, 0.0, 0.0)


class RevitLineLoad(_Load):
    """A force per length, linear from start to end."""

    start: Point
    end: Point
    force_start: Point
    force_end: Point
    moment_start: Point = (0.0, 0.0, 0.0)
    moment_end: Point = (0.0, 0.0, 0.0)
    projected: bool = False


class RevitAreaLoad(_Load):
    """A uniform force per area over ``contour``, or over the whole host without one."""

    force: Point
    contour: Ring | None = None
    openings: list[Ring] = Field(default_factory=list)
    projected: bool = False

    @model_validator(mode="after")
    def _somewhere(self) -> RevitAreaLoad:
        if self.contour is None and self.host is None:
            raise ValueError("An area load needs a contour or a host.")
        return self


class RevitCombinationTerm(_Record):
    ref: str
    factor: float


class RevitCombination(_Record):
    id: str
    name: str
    envelope: bool = False
    terms: list[RevitCombinationTerm] = Field(default_factory=list)


class RevitExchange(_Record):
    """The whole file."""

    format: Literal["opensees-studio-revit"]
    version: int = Field(ge=1)
    source: RevitSource = RevitSource()
    levels: list[RevitLevel] = Field(default_factory=list)
    materials: list[RevitMaterial] = Field(default_factory=list)
    sections: list[RevitSection] = Field(default_factory=list)
    members: list[RevitMember] = Field(default_factory=list)
    panels: list[RevitPanel] = Field(default_factory=list)
    supports: list[RevitSupport] = Field(default_factory=list)
    load_cases: list[RevitLoadCase] = Field(default_factory=list)
    point_loads: list[RevitPointLoad] = Field(default_factory=list)
    line_loads: list[RevitLineLoad] = Field(default_factory=list)
    area_loads: list[RevitAreaLoad] = Field(default_factory=list)
    combinations: list[RevitCombination] = Field(default_factory=list)
    notes: list[str] = Field(
        default_factory=list, description="What the add-in found and could not write."
    )
