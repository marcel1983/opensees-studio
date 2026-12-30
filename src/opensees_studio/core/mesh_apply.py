"""Put a mesh plan into a project: replace the originals with the pieces.

The plan (:mod:`opensees_studio.core.mesh`) says what to add and what to remove.
What a plain add-and-delete would lose is carried over here: the distributed loads
follow the pieces (a bar cut in three carries the same ``q`` on each third), a point
load goes to the one piece it falls on, groups, springs and joint patterns follow.

``commands.mesh.MeshCommand`` wraps this in an undo step; a script calls it directly
(:meth:`opensees_studio.api.Model.analyze` does).
"""

from __future__ import annotations

from typing import Any

import numpy as np

from opensees_studio.core.duplicates import default_tolerance
from opensees_studio.core.joint_patterns import interpolate_new_nodes
from opensees_studio.core.loads import PlainLoadPattern, PointElementLoad, TrapezoidalElementLoad
from opensees_studio.core.mesh import MeshPlan
from opensees_studio.core.project import Project
from opensees_studio.core.support_springs import springs_follow_pieces


def apply_mesh_plan(project: Project, plan: MeshPlan) -> None:
    """Put ``plan`` into ``project``; what hung from a replaced element follows."""
    removed = set(plan.removed_element_ids)

    for pattern in project.load_patterns:
        if not isinstance(pattern, PlainLoadPattern):
            continue
        carried: list[Any] = []
        for load in pattern.element_loads:
            if load.element_id not in removed:
                carried.append(load)
                continue
            # The load of a replaced element is re-created on each piece.
            carried.extend(
                load.model_copy(update={"element_id": new_id})
                for new_id in plan.replacements.get(load.element_id, [])
            )
        pattern.element_loads[:] = carried
        pattern.point_loads[:] = [
            _carry_point_load(project, plan, load) if load.element_id in removed else load
            for load in pattern.point_loads
        ]
        distributed: list[Any] = []
        for dload in pattern.distributed_loads:
            if dload.element_id in removed:
                distributed.extend(_carry_distributed_load(project, plan, dload))
            else:
                distributed.append(dload)
        pattern.distributed_loads[:] = distributed
        # A temperature change is the same on every piece of a divided member.
        pattern.temperature_loads[:] = [
            piece
            for load in pattern.temperature_loads
            for piece in (
                [load]
                if load.element_id not in removed
                else [
                    load.model_copy(update={"element_id": new_id})
                    for new_id in plan.replacements.get(load.element_id, [])
                ]
            )
        ]
        # A pressure is the same on every piece of a meshed shell: a uniform one
        # as it is, one by a joint pattern through the values interpolated below.
        pattern.surface_loads[:] = [
            piece
            for load in pattern.surface_loads
            for piece in (
                [load]
                if load.element_id not in removed
                else [
                    load.model_copy(update={"element_id": new_id})
                    for new_id in plan.replacements.get(load.element_id, [])
                ]
            )
        ]

    parents = _shell_parents(project, plan, removed)
    coords = {node.id: np.asarray(node.coords, dtype=float) for node in project.nodes}
    corners = {
        element.id: np.array([coords[n] for n in element.nodes])
        for element in project.elements
        if element.id in removed and len(element.nodes) == 4
    }
    # A divided member stays in its groups through its pieces.
    for index, group in enumerate(project.groups):
        if not removed & set(group.element_ids):
            continue
        members: list[int] = []
        for element_id in group.element_ids:
            if element_id in removed:
                members.extend(plan.replacements.get(element_id, []))
            else:
                members.append(element_id)
        project.groups[index] = group.model_copy(update={"element_ids": sorted(set(members))})
    project.elements[:] = [element for element in project.elements if element.id not in removed]
    project.nodes.extend(plan.new_nodes)
    if project.revit is not None:
        project.revit.follow_pieces({k: v for k, v in plan.replacements.items() if k in removed})
    project.elements.extend(plan.new_elements)
    if project.area_springs or project.line_springs or project.edge_springs:
        springs_follow_pieces(
            project,
            {k: v for k, v in plan.replacements.items() if k in removed},
            corners,
            default_tolerance(project),
        )
    if parents and project.joint_patterns:
        # A pressure that varies by a joint pattern needs a value at every new
        # corner: the one the parent shell's bilinear field has there.
        interpolate_new_nodes(
            project,
            parents,
            {n.id: np.asarray(n.coords, dtype=float) for n in plan.new_nodes},
        )


def _shell_parents(
    project: Project, plan: MeshPlan, removed: set[int]
) -> dict[int, tuple[np.ndarray, tuple[int, int, int, int]]]:
    """New node id -> (corners, corner ids) of the removed shell it was created on."""
    new_ids = {node.id for node in plan.new_nodes}
    if not new_ids:
        return {}
    coords = {node.id: np.asarray(node.coords, dtype=float) for node in project.nodes}
    pieces = {element.id: element for element in plan.new_elements}
    parents: dict[int, tuple[np.ndarray, tuple[int, int, int, int]]] = {}
    for element in project.elements:
        if element.id not in removed or len(element.nodes) != 4:
            continue
        i, j, k, m = element.nodes
        corners = np.array([coords[n] for n in (i, j, k, m)])
        for piece_id in plan.replacements.get(element.id, []):
            piece = pieces.get(piece_id)
            for node_id in getattr(piece, "nodes", ()):
                if node_id in new_ids and node_id not in parents:
                    parents[node_id] = (corners, (i, j, k, m))
    return parents


def _carry_distributed_load(
    project: Project, plan: MeshPlan, load: TrapezoidalElementLoad
) -> list[TrapezoidalElementLoad]:
    """The part of the load on each piece of its element, re-measured along that piece."""
    points = {node.id: np.asarray(node.coords, dtype=float) for node in project.nodes}
    points.update({node.id: np.asarray(node.coords, dtype=float) for node in plan.new_nodes})
    elements = {element.id: element for element in project.elements}
    elements.update({element.id: element for element in plan.new_elements})
    start, end = (points[node_id] for node_id in elements[load.element_id].nodes)
    axis = end - start
    length_sq = float(axis @ axis)
    if length_sq == 0.0:
        return [load]
    names = ("wx", "wy", "wz")
    w0, w1 = np.asarray(load.start()), np.asarray(load.end())

    def value_at(t: float) -> np.ndarray:
        return np.asarray(
            w0 + (t - load.x_start) / (load.x_end - load.x_start) * (w1 - w0), dtype=float
        )

    carried: list[TrapezoidalElementLoad] = []
    for piece_id in plan.replacements.get(load.element_id, []):
        i, j = (points[node_id] for node_id in elements[piece_id].nodes)
        t0 = float((i - start) @ axis) / length_sq
        t1 = float((j - start) @ axis) / length_sq
        lo, hi = max(t0, load.x_start), min(t1, load.x_end)
        if hi - lo <= 1e-12 or t1 - t0 <= 1e-12:
            continue
        a, b = value_at(lo), value_at(hi)
        fields: dict[str, Any] = {
            "element_id": piece_id,
            "x_start": min(max((lo - t0) / (t1 - t0), 0.0), 1.0),
            "x_end": min(max((hi - t0) / (t1 - t0), 0.0), 1.0),
        }
        for k, name in enumerate(names):
            fields[f"{name}_start"] = float(a[k])
            fields[f"{name}_end"] = float(b[k])
        carried.append(TrapezoidalElementLoad(**fields))
    return carried


def _carry_point_load(project: Project, plan: MeshPlan, load: PointElementLoad) -> PointElementLoad:
    """The load re-created on the piece of its element that it falls on."""
    points = {node.id: np.asarray(node.coords, dtype=float) for node in project.nodes}
    points.update({node.id: np.asarray(node.coords, dtype=float) for node in plan.new_nodes})
    elements = {element.id: element for element in project.elements}
    elements.update({element.id: element for element in plan.new_elements})
    start, end = (points[node_id] for node_id in elements[load.element_id].nodes)
    target = start + load.x * (end - start)

    best: tuple[float, int, float] | None = None  # (distance, piece id, x on piece)
    for piece_id in plan.replacements.get(load.element_id, []):
        i, j = (points[node_id] for node_id in elements[piece_id].nodes)
        axis = j - i
        length_sq = float(axis @ axis)
        if length_sq == 0.0:
            continue
        x = min(max(float((target - i) @ axis) / length_sq, 0.0), 1.0)
        distance = float(np.linalg.norm(i + x * axis - target))
        if best is None or distance < best[0]:
            best = (distance, piece_id, x)
    if best is None:
        return load
    return load.model_copy(update={"element_id": best[1], "x": best[2]})
