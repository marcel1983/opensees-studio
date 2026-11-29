"""The masonry walls on the canvas: panels, confining columns and bond beams.

A wall is a design object, not an element, so it is drawn on its own: its
panels (``core.masonry.geometry.wall_panels``) as one translucent surface, the
confining columns (castillos) as red lines and the bond beams (dalas) as blue
ones, where the masonry code of the project puts them. Nothing is pickable;
Define → Masonry Walls is where a wall is edited. Nothing is drawn for a
project without walls.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
import pyvista as pv

from opensees_studio.core.masonry import project_confinement
from opensees_studio.core.masonry.geometry import panel_corners, wall_panels

if TYPE_CHECKING:
    from opensees_studio.core import Project

PANEL_COLOR = (0.85, 0.80, 0.72)
CASTILLO_COLOR = (0.84, 0.15, 0.16)
DALA_COLOR = (0.12, 0.47, 0.71)


def _lines(segments: Sequence[tuple[Sequence[float], Sequence[float]]]) -> pv.PolyData:
    points = np.array([p for segment in segments for p in segment], dtype=float)
    cells = np.hstack([[2, 2 * i, 2 * i + 1] for i in range(len(segments))])
    return pv.PolyData(points, lines=cells)


def masonry_meshes(project: Project) -> dict[str, pv.PolyData]:
    """The meshes to draw, by name: ``walls``, ``castillos``, ``dalas`` (when any)."""
    if not project.masonry_walls:
        return {}
    layout = project_confinement(project)
    points: list[tuple[float, float, float]] = []
    faces: list[int] = []
    for wall in project.masonry_walls:
        for s0, s1, z0, z1 in wall_panels(wall, layout):
            faces.extend([4, *range(len(points), len(points) + 4)])
            points.extend(panel_corners(wall, s0, s1, z0, z1))
    meshes: dict[str, pv.PolyData] = {}
    if points:
        meshes["walls"] = pv.PolyData(np.array(points, dtype=float), faces=np.array(faces))
    castillos = [((*c.point, c.z0), (*c.point, c.z1)) for c in layout.castillos]
    if castillos:
        meshes["castillos"] = _lines(castillos)
    by_id = {w.id: w for w in project.masonry_walls}
    dalas = [
        ((*by_id[d.wall_id].point_at(d.s0), d.z), (*by_id[d.wall_id].point_at(d.s1), d.z))
        for d in layout.dalas
    ]
    if dalas:
        meshes["dalas"] = _lines(dalas)
    return meshes


def add_masonry_actors(plotter: Any, project: Project) -> list[Any]:
    """Add the walls to ``plotter``; the actors, for the renderer to remove later."""
    actors: list[Any] = []
    for name, mesh in masonry_meshes(project).items():
        if name == "walls":
            actor = plotter.add_mesh(
                mesh,
                color=PANEL_COLOR,
                opacity=0.45,
                show_edges=True,
                edge_color=(0.55, 0.51, 0.45),
                pickable=False,
                name="masonry_walls",
            )
        else:
            actor = plotter.add_mesh(
                mesh,
                color=CASTILLO_COLOR if name == "castillos" else DALA_COLOR,
                line_width=5,
                pickable=False,
                name=f"masonry_{name}",
            )
        actors.append(actor)
    return actors


__all__ = ["add_masonry_actors", "masonry_meshes"]
