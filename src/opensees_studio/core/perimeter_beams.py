"""Which beams run along the perimeter of a floor.

The beams of a floor and the tops of its walls make a network in plan. Its perimeter is the
walk around the outside of each connected piece, so an L-shaped floor keeps its inner
corner and the beams around an opening do not count. A beam the walk passes on both sides (a
cantilever, a tie between two floors, a line of frames that nothing closes) has no inside,
and is not along a perimeter either. No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES, SHELL_ELEMENT_CLASSES

#: Rise over length up to which a member is a beam (10 degrees), as in the concrete checks.
_BEAM_RISE = math.sin(math.radians(10.0))

Edge = tuple[int, int]


def _edges(project: Any) -> tuple[dict[Edge, list[int]], dict[int, tuple[float, float]]]:
    """The horizontal edges, each with the beams on it, and the plan position of the joints."""
    coords = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
    edges: dict[Edge, list[int]] = {}
    for element in project.elements:
        nodes = [int(n) for n in element.nodes]
        if isinstance(element, FRAME_ELEMENT_CLASSES):
            pairs, beam = [(nodes[0], nodes[1])], True
        elif isinstance(element, SHELL_ELEMENT_CLASSES):
            z = [float(coords[n][2]) for n in nodes]
            if max(z) - min(z) <= 1e-6 * (1.0 + abs(max(z))):
                continue  # a slab: its edge may hang past the beams
            pairs, beam = list(zip(nodes, nodes[1:] + nodes[:1], strict=True)), False
        else:
            continue
        for i, j in pairs:
            step = coords[j] - coords[i]
            plan = float(np.hypot(step[0], step[1]))
            if plan <= 0.0 or abs(float(step[2])) > _BEAM_RISE * float(np.linalg.norm(step)):
                continue
            found = edges.setdefault((min(i, j), max(i, j)), [])
            if beam:
                found.append(int(element.id))
    used = {n for edge in edges for n in edge}
    return edges, {n: (float(coords[n][0]), float(coords[n][1])) for n in used}


def perimeter_beams(project: Any) -> set[int]:
    """The ids of the horizontal frame elements along the outside of a floor of a 3D model."""
    if project.ndm != 3:
        return set()
    edges, plan = _edges(project)
    around: dict[int, list[int]] = {}
    for i, j in edges:
        around.setdefault(i, []).append(j)
        around.setdefault(j, []).append(i)

    def angle(a: int, b: int) -> float:
        return math.atan2(plan[b][1] - plan[a][1], plan[b][0] - plan[a][0])

    for node, others in around.items():
        others.sort(key=lambda other: (angle(node, other), other))

    out: set[int] = set()
    seen: set[int] = set()
    for first in around:
        if first in seen:
            continue
        piece, stack = {first}, [first]
        while stack:
            for other in around[stack.pop()]:
                if other not in piece:
                    piece.add(other)
                    stack.append(other)
        seen |= piece
        # From the lowest of the leftmost joints everything lies to the right, so the first
        # edge counterclockwise from straight down is on the outside.
        start = min(piece, key=lambda n: plan[n])
        walk: set[Edge] = set()
        here, there = start, around[start][0]
        while (here, there) not in walk:
            walk.add((here, there))
            # On to the next edge counterclockwise from the one just walked: the outside
            # stays on the right.
            exits = around[there]
            here, there = there, exits[(exits.index(here) + 1) % len(exits)]
        for i, j in walk:
            if (j, i) not in walk:
                out.update(edges[(min(i, j), max(i, j))])
    return out


__all__ = ["perimeter_beams"]
