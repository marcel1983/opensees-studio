"""Curved members from a few numbers: an arch, or a beam curved in plan.

The solver has straight frame elements only, so a curved member is a run of straight
pieces whose joints lie on the curve (AISC Design Guide 33, Section 6.6: 10 to 20 for
a semicircle). The curve is a circular arc or a parabola through both ends,
given by its span and its rise; :func:`span_rise` turns the radius and the angle of
an arc into them.

The steel check takes the pieces as one member (:mod:`core.design.curved`), so a
curve with a bend it would not recognise is refused here.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from opensees_studio.core.frames import PLANE_AXES, SUPPORTED_NDF
from opensees_studio.core.geometry.elements import ElasticBeamColumn
from opensees_studio.core.geometry.node import Node

Form = Literal["circular", "parabolic"]
Support = Literal["fixed", "pinned", "free"]

MIN_PIECES = 3
MAX_PIECES = 200
MAX_TURN = math.radians(30.0)
"""The steel check joins pieces that turn by no more than this."""
MIN_TURN = math.radians(1.0)
"""… and by more than this; flatter pieces are one straight member to it."""

DRAWN_TURN = math.radians(180.0 / 16.0)
"""Draw Arc: 16 pieces for a semicircle."""
DRAWN_PIECES = 8


class CurvedMemberError(ValueError):
    """The numbers do not describe a curved member."""


def span_rise(radius: float, angle: float) -> tuple[float, float]:
    """Span and rise of the circular arc of ``radius`` that turns ``angle`` radians."""
    if not (radius > 0.0 and 0.0 < angle < 2.0 * math.pi):
        raise CurvedMemberError("The radius must be positive and the angle between 0 and 360°.")
    return 2.0 * radius * math.sin(angle / 2.0), radius * (1.0 - math.cos(angle / 2.0))


@dataclass(frozen=True)
class CurvedMemberSpec:
    """A curved member between two ends ``span`` apart along the plane's first axis."""

    span: float
    rise: float
    """Height of the crown over the line between the ends (towards +Y in plan)."""
    section_id: int
    pieces: int = 16
    form: Form = "circular"
    plane: Literal["XZ", "YZ", "XY"] = "XZ"
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)
    """The first end."""
    support: Support = "pinned"
    """Both ends: ``pinned`` leaves only the rotation in the plane of the curve free."""

    def __post_init__(self) -> None:
        if not (math.isfinite(self.span) and math.isfinite(self.rise)):
            raise CurvedMemberError("The span and the rise must be finite numbers.")
        if self.span <= 0.0 or self.rise <= 0.0:
            raise CurvedMemberError("The span and the rise must be positive.")
        if not MIN_PIECES <= self.pieces <= MAX_PIECES:
            raise CurvedMemberError("Use between 3 and 200 straight pieces.")
        turns = self._turns()
        if max(turns) > MAX_TURN * (1.0 + 1e-9):
            raise CurvedMemberError(
                "Two pieces would turn by more than 30 degrees: use more pieces."
            )
        if min(turns) <= MIN_TURN:
            raise CurvedMemberError(
                "Two pieces would turn by 1 degree or less, and the steel check would take "
                "them as straight: use fewer pieces or more rise."
            )

    @property
    def radius(self) -> float:
        """Radius of the circular arc through the ends and the crown."""
        return (self.span**2 / 4.0 + self.rise**2) / (2.0 * self.rise)

    @property
    def angle(self) -> float:
        """Angle the circular arc turns, radians."""
        return 4.0 * math.atan2(2.0 * self.rise, self.span)

    def points(self) -> list[tuple[float, float]]:
        """The joints in the plane of the curve, the first end at (0, 0)."""
        n = self.pieces
        if self.form == "parabolic":
            xs = [self.span * k / n for k in range(n + 1)]
            return [(x, 4.0 * self.rise * x * (self.span - x) / self.span**2) for x in xs]
        half, r = self.angle / 2.0, self.radius
        out = []
        for k in range(n + 1):
            a = -half + self.angle * k / n
            out.append((self.span / 2.0 + r * math.sin(a), self.rise - r * (1.0 - math.cos(a))))
        out[0], out[-1] = (0.0, 0.0), (self.span, 0.0)
        return out

    def _turns(self) -> list[float]:
        headings = [
            math.atan2(b[1] - a[1], b[0] - a[0]) for a, b in itertools.pairwise(self.points())
        ]
        return [abs(math.remainder(b - a, 2.0 * math.pi)) for a, b in itertools.pairwise(headings)]

    def length(self) -> float:
        """Length along the pieces."""
        return sum(math.dist(a, b) for a, b in itertools.pairwise(self.points()))


@dataclass(frozen=True)
class CurvedMember:
    """The joints and the pieces, in order from the first end."""

    spec: CurvedMemberSpec
    nodes: list[Node]
    elements: list[ElasticBeamColumn]

    def summary(self) -> str:
        """One line for the log: what was created."""
        spec = self.spec
        return (
            f"Curved member in {spec.plane}: {spec.form}, span {spec.span:g}, rise {spec.rise:g}, "
            f"{len(self.elements)} straight pieces."
        )


def build_curved_member(
    spec: CurvedMemberSpec,
    *,
    ndm: int,
    ndf: int,
    first_node_id: int = 1,
    first_element_id: int = 1,
) -> CurvedMember:
    """The joints and frame elements of ``spec``.

    Raises:
        CurvedMemberError: if the model cannot hold it.
    """
    if (ndm, ndf) not in SUPPORTED_NDF:
        raise CurvedMemberError(
            f"A curved member needs a frame model (2D with ndf 3, or 3D with ndf 6), not ndm {ndm}, "
            f"ndf {ndf}."
        )
    if ndm == 2 and spec.plane != "XZ":
        raise CurvedMemberError("A 2D project builds its curved members in the XZ plane.")
    along, up, across = PLANE_AXES[spec.plane]
    held = [False] * 6
    if spec.support != "free":
        # A 2D model has Ux, Uz and Ry only.
        for dof in (along, up) if ndm == 2 else range(6):
            held[dof] = True
        held[3 + across] = spec.support == "fixed"
    nodes = []
    for k, (u, v) in enumerate(spec.points()):
        coords = list(spec.origin)
        coords[along] += u
        coords[up] += v
        end = k in (0, spec.pieces)
        nodes.append(
            Node(
                id=first_node_id + k,
                coords=(coords[0], coords[1], coords[2]),
                restraint=(held[0], held[1], held[2], held[3], held[4], held[5])
                if end
                else (False,) * 6,
            )
        )
    elements = [
        ElasticBeamColumn(
            id=first_element_id + k,
            nodes=(first_node_id + k, first_node_id + k + 1),
            section_id=spec.section_id,
        )
        for k in range(spec.pieces)
    ]
    return CurvedMember(spec, nodes, elements)


def arc_through(
    start: tuple[float, float, float],
    end: tuple[float, float, float],
    through: tuple[float, float, float],
) -> list[tuple[float, float, float]]:
    """The joints of the circular arc from ``start`` to ``end`` that passes ``through``.

    The pieces are equal, each turning at most :data:`DRAWN_TURN`, at least
    :data:`DRAWN_PIECES` of them.

    Raises:
        CurvedMemberError: if the three points are in line, or nearly.
    """
    a, b, c = (np.asarray(p, dtype=float) for p in (start, end, through))
    ab, ac = b - a, c - a
    normal = np.cross(ac, ab)
    size = float(np.linalg.norm(normal))
    longest = max(float(np.linalg.norm(v)) for v in (ab, ac, b - c))
    if size <= 1e-9 * longest**2 or min(float(np.linalg.norm(v)) for v in (ab, ac, b - c)) == 0.0:
        raise CurvedMemberError("The three points are in line: they make no arc.")
    # Circumcentre of the triangle, from ``start``.
    centre = a + (float(ab @ ab) * np.cross(ac, normal) - float(ac @ ac) * np.cross(ab, normal)) * (
        -1.0 / (2.0 * size**2)
    )
    e1 = a - centre
    radius = float(np.linalg.norm(e1))
    e1 = e1 / radius
    # The arc turns about ``normal``, from start through ``through`` to end.
    e2 = np.cross(normal / size, e1)
    angle = math.atan2(float((b - centre) @ e2), float((b - centre) @ e1)) % (2.0 * math.pi)
    pieces = max(DRAWN_PIECES, math.ceil(angle / DRAWN_TURN - 1e-9))
    if angle / pieces <= MIN_TURN:
        raise CurvedMemberError("The arc is almost straight: click farther from the chord.")
    joints = [start]
    for k in range(1, pieces):
        t = angle * k / pieces
        p = centre + radius * (math.cos(t) * e1 + math.sin(t) * e2)
        joints.append((float(p[0]), float(p[1]), float(p[2])))
    return [*joints, end]


__all__ = [
    "CurvedMember",
    "CurvedMemberError",
    "CurvedMemberSpec",
    "arc_through",
    "build_curved_member",
    "span_rise",
]
