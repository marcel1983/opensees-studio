"""Geometry of the walls for the screen and the draw tool.

* :func:`wall_panels` — the panels of a wall between its columns, beams and
  openings, as rectangles in the wall's coordinates; the openings are left out.
* :func:`panel_corners` — a rectangle of a wall in global coordinates.
* :func:`default_wall_height` and :func:`default_wall_thickness` — what a wall
  drawn with Draw Wall gets when nothing else says.

Lengths are the project's. No Qt, no OpenSees.
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

from opensees_studio.core.masonry.layout import TOLERANCE_M, ConfinementLayout
from opensees_studio.core.masonry.walls import MasonryWall
from opensees_studio.core.units import metres_per_unit

if TYPE_CHECKING:
    from opensees_studio.core.project import Project

#: A wall drawn with no storey above it: 2.70 m.
DEFAULT_HEIGHT_M = 2.7
#: The first wall drawn in a project: a 15 cm block.
DEFAULT_THICKNESS_M = 0.15


def _cuts(values: set[float], low: float, high: float, tol: float) -> list[float]:
    kept: list[float] = []
    for v in sorted(v for v in values if low - tol <= v <= high + tol):
        if not kept or v - kept[-1] > tol:
            kept.append(min(max(v, low), high))
    return kept


def wall_panels(
    wall: MasonryWall, layout: ConfinementLayout | None = None, tol: float = 1e-9
) -> list[tuple[float, float, float, float]]:
    """``(s0, s1, z0, z1)`` of every panel of ``wall``, heights over its base.

    The panels are cut at the wall's ends, its columns and the edges of its
    openings along the wall, and at its beams and the sills and tops of its
    openings up the wall. A rectangle inside an opening is not a panel.
    """
    s_cuts = {0.0, wall.length}
    z_cuts = {0.0, wall.height}
    for opening in wall.openings:
        s_cuts |= {opening.x, opening.end}
        z_cuts |= {opening.sill, opening.top}
    if layout is not None:
        s_cuts |= {c.s for c in layout.castillos_of(wall.id)}
        z_cuts |= {d.z - wall.base for d in layout.dalas_of(wall.id)}
    ss = _cuts(s_cuts, 0.0, wall.length, tol)
    zs = _cuts(z_cuts, 0.0, wall.height, tol)
    panels: list[tuple[float, float, float, float]] = []
    for (s0, s1), (z0, z1) in itertools.product(itertools.pairwise(ss), itertools.pairwise(zs)):
        sm, zm = (s0 + s1) / 2, (z0 + z1) / 2
        if any(o.x < sm < o.end and o.sill < zm < o.top for o in wall.openings):
            continue
        panels.append((s0, s1, z0, z1))
    return panels


def panel_corners(
    wall: MasonryWall, s0: float, s1: float, z0: float, z1: float
) -> list[tuple[float, float, float]]:
    """The four corners, counter-clockwise seen from the wall's left, in global X, Y, Z."""
    a, b = wall.point_at(s0), wall.point_at(s1)
    return [
        (a[0], a[1], wall.base + z0),
        (b[0], b[1], wall.base + z0),
        (b[0], b[1], wall.base + z1),
        (a[0], a[1], wall.base + z1),
    ]


def default_wall_height(project: Project, base: float) -> float:
    """From ``base`` to the next storey above it, or 2.70 m without one."""
    tol = TOLERANCE_M / metres_per_unit(project.meta.units)
    above = sorted(float(s.elevation) for s in project.storeys if s.elevation > base + tol)
    if above:
        return above[0] - base
    return DEFAULT_HEIGHT_M / metres_per_unit(project.meta.units)


def default_wall_thickness(project: Project) -> float:
    """The thickness of the last wall drawn, or 15 cm in the first one."""
    if project.masonry_walls:
        return project.masonry_walls[-1].thickness
    return DEFAULT_THICKNESS_M / metres_per_unit(project.meta.units)


__all__ = [
    "DEFAULT_HEIGHT_M",
    "DEFAULT_THICKNESS_M",
    "default_wall_height",
    "default_wall_thickness",
    "panel_corners",
    "wall_panels",
]
