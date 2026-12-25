"""Settings of Design → Target Displacement (ASCE 41-23 Nonlinear Static Procedure).

Every ``None`` means "take it from the model": the first period of the modal
results for ``ti``, Table 7-5 for ``c0``, Table 7-4 for ``cm``, the project's
storeys for ``stories`` and g times the translational mass along the push for
``weight``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt

from opensees_studio.core._base import omit_when_default

NspSystem = Literal[
    "concrete_moment_frame",
    "concrete_shear_wall",
    "concrete_pier_spandrel",
    "steel_moment_frame",
    "steel_cbf",
    "steel_ebf",
    "other",
]


HingeEndCondition = Literal["flexure", "splice", "embedment"]


class MemberHinge(BaseModel):
    """What controls the ends of one beam or column, instead of the project's answer."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    element_id: PositiveInt
    end_i: HingeEndCondition | None = Field(
        default=None,
        description="End i: developed bars, a splice or the embedment (None: project).",
    )
    end_j: HingeEndCondition | None = None
    length: PositiveFloat | None = Field(
        default=None,
        description="Length provided, of the lap or of the embedment, for Eq. (3.5.2) and (3.5.3). "
        "None: too short, with the bars at yield.",
    )
    hooked: bool = Field(default=False, description="The bars embedded in the joint have hooks.")
    ties_anchored: bool | None = Field(
        default=None, description="Ties anchored in the core (None: project)."
    )
    serialize_without_defaults = omit_when_default(
        "end_i", "end_j", "length", "hooked", "ties_anchored"
    )

    @property
    def is_default(self) -> bool:
        """Nothing here differs from the project's answers."""
        return self == MemberHinge(element_id=self.element_id)


class ConcreteHingeSettings(BaseModel):
    """What the ACI 369.1-22 hinge tables need that the model does not say."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    nominal_strengths: bool = Field(
        default=False,
        description="The concrete, bars and stirrups are nominal: take them times 1.50, 1.25 "
        "and 1.25 (Table 2.2.1.2). False: they are the expected strengths already.",
    )
    beams: Literal["flexure", "splice", "embedment"] = Field(
        default="flexure",
        description="What controls the beams (Table 4.2.2.2.2a): neither of the other two, "
        "inadequate development or splices along the span, or embedment into the joint.",
    )
    columns_spliced: bool = Field(
        default=False,
        description="Columns controlled by inadequate development or splices (Table 4.2.2.2.2b).",
    )
    ties_anchored: bool = Field(
        default=True, description="Ties anchored in the core (135° hooks): larger ρt limit."
    )
    joints_hooped: bool = Field(
        default=False,
        description="Hoops in the beam-column joints at hc / 2 or less (Table 4.2.2.2.2d).",
    )
    walls_overlapping_hoops: bool = Field(
        default=False,
        description="Overlapping hoops at the ends of the walls (Table 7.4.1.1.1a).",
    )
    slab_continuity_bars: bool = Field(
        default=False,
        description="Bottom bars of the slab continuous through the column cage, each way at "
        "least 0.5 Vg / (φ fy) (Table 4.4.2.2).",
    )
    members: list[MemberHinge] = Field(
        default_factory=list,
        description="The beams and columns that differ from the answers above.",
    )
    serialize_without_defaults = omit_when_default(
        "nominal_strengths",
        "beams",
        "columns_spliced",
        "ties_anchored",
        "joints_hooped",
        "walls_overlapping_hoops",
        "slab_continuity_bars",
        "members",
    )

    def member(self, element_id: int) -> MemberHinge:
        """The answers for one member, all ``None`` when it follows the project."""
        return next(
            (m for m in self.members if m.element_id == element_id),
            MemberHinge(element_id=element_id),
        )

    def condition(self, element_id: int, end: str, kind: str) -> HingeEndCondition:
        """What controls end ``i`` or ``j`` of a ``beam`` or a ``column``."""
        choice = self.member(element_id)
        own = choice.end_i if end == "i" else choice.end_j
        if own is not None:
            return own
        if kind == "beam":
            return self.beams
        return "splice" if self.columns_spliced else "flexure"

    def anchored(self, element_id: int) -> bool:
        """Whether the ties of the member are anchored in its core."""
        own = self.member(element_id).ties_anchored
        return self.ties_anchored if own is None else own


class NspSettings(BaseModel):
    """What Eq. 7-29 needs beyond the pushover curve."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    pushover_case_id: PositiveInt | None = None
    target_spectrum_id: PositiveInt | None = Field(
        default=None, description="Target spectrum (in g) at the building's damping: Sa(Te)."
    )
    ti: PositiveFloat | None = Field(
        default=None, description="Elastic fundamental period Ti; None = the first modal period."
    )
    c0: PositiveFloat | None = Field(default=None, description="C0; None = Table 7-5.")
    c0_kind: Literal["shear_triangular", "shear_uniform", "other"] = "other"
    cm: PositiveFloat | None = Field(default=None, description="Cm; None = Table 7-4.")
    system: NspSystem = "other"
    stories: PositiveInt | None = None
    site_class: Literal["A", "B", "C", "D", "E", "F"] = "D"
    near_field: bool = Field(default=False, description="SX1 ≥ 0.6 g for BSE-2N (λ = 0.8).")
    alpha_pdelta: float = Field(default=0.0, le=0.0, description="αP-Δ of Eq. 7-34.")
    weight: PositiveFloat | None = Field(
        default=None, description="Effective seismic weight W; None = g × mass along the push."
    )
    concrete_hinges: ConcreteHingeSettings = Field(default_factory=ConcreteHingeSettings)
    serialize_without_defaults = omit_when_default(
        "ti",
        "c0",
        "c0_kind",
        "cm",
        "system",
        "stories",
        "site_class",
        "near_field",
        "alpha_pdelta",
        "weight",
        "concrete_hinges",
    )
