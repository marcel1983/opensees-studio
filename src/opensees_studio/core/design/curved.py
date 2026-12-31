"""Curved members modelled as straight pieces: which chains of elements are one curve.

An arch or a beam curved in plan is modelled as a run of straight frame elements
(AISC Design Guide 33, Section 6.6). Each piece meets the next at a small angle, so
the rule that makes collinear elements one physical member leaves every piece
alone, and its buckling length would be the length of the piece. This module finds
the runs that follow a curve, so the check can measure the lengths along the arc
(the developed length ``Ld`` and ``Ldb`` of Sections 6.3 and 6.4).

A run is a curve when:

* it has at least three pieces, so at least two bends (a gable or a cranked
  beam has one bend and stays two members);
* each bend is of more than 1 and at most 30 degrees;
* it stays in one plane and always bends to the same side;
* its curvature changes gradually: at two bends in a row it differs by no more
  than a factor of :data:`CURVATURE_RATIO`, which leaves out a straight member
  with cranked ends.

No Qt, no OpenSees.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

MIN_PIECES = 3
MAX_TURN_COS = math.cos(math.radians(30.0 + 1e-6))
"""Two pieces bend into each other at no more than 30 degrees."""

PLANE_COS = math.cos(math.radians(3.0))
"""The planes of two bends in a row are within 3 degrees."""

CURVATURE_RATIO = 2.5


@dataclass(frozen=True)
class StraightPiece:
    """A straight run of elements between two bends, by the ends it could bend on from."""

    key: Any
    """What the pieces of one member share: their section."""
    nodes: tuple[int, int]
    start: np.ndarray
    end: np.ndarray
    axes: tuple[np.ndarray, np.ndarray]
    """Local y and z, whichever way the piece is walked."""

    @property
    def length(self) -> float:
        return float(np.linalg.norm(self.end - self.start))

    def leaving(self, node: int) -> np.ndarray:
        """Unit direction away from ``node``, one of its ends."""
        along: np.ndarray = (self.end - self.start) / self.length
        return along if node == self.nodes[0] else -along


@dataclass(frozen=True)
class Curve:
    """The shape of a curved member."""

    pieces: int
    """Straight pieces between bends."""
    angle: float
    """Total change of direction between the first and the last piece, radians."""
    span: float
    """Straight distance between the two ends (0 for a closed ring)."""
    rise: float
    """Largest distance from a joint to the line between the ends."""
    in_plan: bool
    """Curved in a horizontal plane: loads across that plane twist it."""


def bend_axis(before: np.ndarray, after: np.ndarray) -> np.ndarray | None:
    """Unit normal of the bend between two unit directions, None if it is no bend of a curve."""
    normal: np.ndarray = np.cross(before, after)
    sine = float(np.linalg.norm(normal))
    if float(before @ after) < MAX_TURN_COS or sine <= math.sin(math.radians(1.0)):
        return None
    return normal / sine


def _turn(before: np.ndarray, after: np.ndarray) -> float:
    return math.atan2(float(np.linalg.norm(np.cross(before, after))), float(before @ after))


def split_runs(directions: Sequence[np.ndarray], lengths: Sequence[float]) -> list[range]:
    """The runs of consecutive pieces that follow one curve, each of at least three.

    ``directions`` and ``lengths`` are of straight pieces met in order, every bend
    already accepted by :func:`bend_axis`.
    """
    turns = [_turn(a, b) for a, b in itertools.pairwise(directions)]
    normals = [np.cross(a, b) for a, b in itertools.pairwise(directions)]
    curvatures = [
        turn / (0.5 * (a + b))
        for turn, (a, b) in zip(turns, itertools.pairwise(lengths), strict=True)
    ]
    runs: list[range] = []
    start = 0
    for k in range(1, len(turns) + 1):
        if k < len(turns):
            sizes = float(np.linalg.norm(normals[k - 1])) * float(np.linalg.norm(normals[k]))
            same_plane = float(normals[k - 1] @ normals[k]) >= PLANE_COS * sizes
            low, high = sorted((curvatures[k - 1], curvatures[k]))
            if same_plane and high <= CURVATURE_RATIO * low:
                continue
        # Bends start .. k-1 belong together: pieces start .. k.
        if k - start + 1 >= MIN_PIECES:
            runs.append(range(start, k + 1))
            start = k + 1  # a piece belongs to one curve: the next one starts after it
        else:
            start = k
    return runs


def curve_of(points: Sequence[np.ndarray], directions: Sequence[np.ndarray]) -> Curve:
    """The :class:`Curve` through ``points`` whose pieces have ``directions``."""
    chord = points[-1] - points[0]
    span = float(np.linalg.norm(chord))
    normal = np.cross(directions[0], directions[1])
    normal = normal / float(np.linalg.norm(normal))
    if span > 0.0:
        unit = chord / span
        rise = max(float(np.linalg.norm(np.cross(p - points[0], unit))) for p in points)
    else:
        rise = max(float(np.linalg.norm(p - points[0])) for p in points)
    return Curve(
        pieces=len(directions),
        angle=sum(_turn(a, b) for a, b in itertools.pairwise(directions)),
        span=span,
        rise=rise,
        in_plan=abs(float(normal[2])) >= math.cos(math.radians(45.0)),
    )


def _same_axes(a: StraightPiece, b: StraightPiece) -> bool:
    """One local axis stays across the bend, so both pieces bend about the same one."""
    return max(abs(float(p @ q)) for p, q in zip(a.axes, b.axes, strict=True)) >= PLANE_COS


def find_curves(
    pieces: Sequence[StraightPiece], held: Collection[int] = ()
) -> list[list[tuple[int, bool]]]:
    """The curves among ``pieces``: per curve its pieces in order, ``(index, reversed)``.

    A piece goes on into another where that is the only one of its key ending at
    the joint that it could bend into, and the same the other way round. A closed
    ring starts at a joint of ``held`` when it has one.
    """
    ending: dict[int, list[int]] = {}
    for k, piece in enumerate(pieces):
        if piece.length > 0.0 and piece.nodes[0] != piece.nodes[1]:
            for node in piece.nodes:
                ending.setdefault(node, []).append(k)

    def next_piece(k: int, node: int) -> int | None:
        piece = pieces[k]
        found = [
            m
            for m in ending.get(node, ())
            if m != k
            and pieces[m].key == piece.key
            and _same_axes(piece, pieces[m])
            and bend_axis(-piece.leaving(node), pieces[m].leaving(node)) is not None
        ]
        return found[0] if len(found) == 1 else None

    def far(k: int, node: int) -> int:
        a, b = pieces[k].nodes
        return b if node == a else a

    def step(k: int, node: int) -> int | None:
        """The piece after ``k`` beyond ``node``, when each is the other's only one."""
        found = next_piece(k, node)
        return found if found is not None and next_piece(found, node) == k else None

    curves: list[list[tuple[int, bool]]] = []
    seen: set[int] = set()
    for first in range(len(pieces)):
        if first in seen or pieces[first].length == 0.0:
            continue
        k, node = first, pieces[first].nodes[0]
        closed = False
        while (before := step(k, node)) is not None:
            k, node = before, far(before, node)
            if k == first:
                closed = True
                break
        order: list[tuple[int, int]] = []  # (piece, the joint it is entered by)
        following: int | None = k
        while following is not None and following not in {m for m, _ in order}:
            order.append((following, node))
            node = far(following, node)
            following = step(following, node)
        seen.update(m for m, _ in order)
        if closed:
            at = next((i for i, (_, enter) in enumerate(order) if enter in held), 0)
            order = order[at:] + order[:at]
        if len(order) < MIN_PIECES:
            continue
        for run in split_runs(
            [pieces[m].leaving(enter) for m, enter in order], [pieces[m].length for m, _ in order]
        ):
            curves.append(
                [(m, enter != pieces[m].nodes[0]) for m, enter in order[run.start : run.stop]]
            )
    return curves
