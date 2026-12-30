"""Shells of several flat panels in space that meet along shared joints.

:mod:`core.plan_mesh` meshes one outline in its plane. A building has floors
and walls that meet at edges, and two shells that do not share the joints of
their common edge are not connected. So every line of the model is divided
**first**, once, and each panel is then meshed with those divisions kept:

1. The lines are the edges of every panel and opening, plus the given ones (the
   members' axes, a line load). Each is cut where another line meets or crosses
   it and at every given point on it, and each piece into equal parts no longer
   than the cell size.
2. Each panel is meshed in its own plane; the parts lying on it are followed by
   cell edges and get no point between their ends.

Where two panels cross without either having an edge there, the line where their
planes meet is added, so the crossing is connected too.

No Qt, no OpenSees.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np

from opensees_studio.core.plan_mesh import (
    PlanMeshError,
    Point2,
    contains,
    mesh_plan,
    point_segment,
)

Vec = np.ndarray
Line = tuple[Vec, Vec]


@dataclass(frozen=True)
class Panel:
    """A flat polygon in space and its openings."""

    contour: Sequence[Vec]
    openings: Sequence[Sequence[Vec]] = ()

    @property
    def rings(self) -> list[Sequence[Vec]]:
        return [self.contour, *self.openings]


@dataclass
class PanelCells:
    """The cells of one panel, or why it has none."""

    cells: list[tuple[Vec, ...]] = field(default_factory=list)
    problem: str = ""


class _Plane:
    """A panel's own two coordinates."""

    def __init__(self, panel: Panel) -> None:
        points = np.asarray(panel.contour, dtype=float)
        self.origin = points[0]
        rel = points - self.origin
        normal = np.zeros(3)
        for a, b in zip(rel, np.roll(rel, -1, axis=0), strict=True):
            normal += np.cross(a, b)  # Newell: right for a concave outline too
        size = float(np.linalg.norm(normal))
        if size <= 1e-12:
            raise PlanMeshError("The panel has no area.")
        self.normal = normal / size
        u = max(rel, key=lambda r: float(np.linalg.norm(r)))
        self.u = u / float(np.linalg.norm(u))
        self.v = np.cross(self.normal, self.u)
        self.rings = [[self.flat(p) for p in ring] for ring in panel.rings]
        self.off_plane = max(
            abs(float((np.asarray(p) - self.origin) @ self.normal))
            for ring in panel.rings
            for p in ring
        )

    def flat(self, p: Vec) -> Point2:
        rel = np.asarray(p, dtype=float) - self.origin
        return float(rel @ self.u), float(rel @ self.v)

    def space(self, p: Point2) -> Vec:
        point: Vec = self.origin + p[0] * self.u + p[1] * self.v
        return point

    def on_plane(self, p: Vec, tol: float) -> bool:
        return abs(float((p - self.origin) @ self.normal)) <= tol

    def covers(self, p: Point2, tol: float) -> bool:
        edges = [(ring[k - 1], ring[k]) for ring in self.rings for k in range(len(ring))]
        if any(point_segment(p, *edge)[0] <= tol for edge in edges):
            return True
        return contains(self.rings[0], p) and not any(contains(r, p) for r in self.rings[1:])


def panel_contains(panel: Panel, point: Vec, tolerance: float) -> bool:
    """Whether ``point`` lies on ``panel``, its edges included."""
    try:
        plane = _Plane(panel)
    except PlanMeshError:
        return False
    return plane.on_plane(point, tolerance) and plane.covers(plane.flat(point), tolerance)


def panel_normal(contour: Sequence[Vec]) -> Vec:
    """The unit normal of a contour, by the right hand along its points."""
    return _Plane(Panel(contour)).normal


def _box(line: Line, tol: float) -> tuple[Vec, Vec]:
    return np.minimum(*line) - tol, np.maximum(*line) + tol


def _stations_between(first: Line, second: Line, tol: float) -> tuple[list[float], list[float]]:
    """Where each line has to be cut because of the other, as fractions of its length."""
    (a, b), (c, d) = first, second
    u, v = b - a, d - c
    lu, lv = float(np.linalg.norm(u)), float(np.linalg.norm(v))
    on_first: list[float] = []
    on_second: list[float] = []
    for p in (c, d):
        t = float((p - a) @ u) / lu**2
        if 0.0 < t < 1.0 and float(np.linalg.norm(a + t * u - p)) <= tol:
            on_first.append(t)
    for p in (a, b):
        t = float((p - c) @ v) / lv**2
        if 0.0 < t < 1.0 and float(np.linalg.norm(c + t * v - p)) <= tol:
            on_second.append(t)
    cross = np.cross(u, v)
    den = float(cross @ cross)
    if den > (1e-9 * lu * lv) ** 2:
        t = float(np.cross(c - a, v) @ cross) / den
        s = float(np.cross(c - a, u) @ cross) / den
        inside = -tol / lu <= t <= 1.0 + tol / lu and -tol / lv <= s <= 1.0 + tol / lv
        if inside and float(np.linalg.norm(a + t * u - c - s * v)) <= tol:
            on_first.append(t)
            on_second.append(s)
    return on_first, on_second


def _crossings(planes: Sequence[_Plane], tol: float) -> list[Line]:
    """The segments along which two panels cross."""
    found: list[Line] = []
    for one, two in itertools.combinations(planes, 2):
        direction = np.cross(one.normal, two.normal)
        length = float(np.linalg.norm(direction))
        if length < 1e-6:
            continue
        direction = direction / length
        rows = np.array([one.normal, two.normal, direction])
        base = np.linalg.solve(
            rows, [float(one.normal @ one.origin), float(two.normal @ two.origin), 0.0]
        )
        cuts: list[float] = []
        for plane, other in ((one, two), (two, one)):
            for ring in plane.rings:
                corners = [plane.space(p) for p in ring]
                for k in range(len(corners)):
                    a, b = corners[k - 1], corners[k]
                    ha = float((a - other.origin) @ other.normal)
                    hb = float((b - other.origin) @ other.normal)
                    for p, h in ((a, ha), (b, hb)):
                        if abs(h) <= tol:
                            cuts.append(float((p - base) @ direction))
                    if ha * hb < 0.0 and min(abs(ha), abs(hb)) > tol:
                        p = a + ha / (ha - hb) * (b - a)
                        cuts.append(float((p - base) @ direction))
        for s, t in itertools.pairwise(sorted(cuts)):
            if t - s <= tol:
                continue
            middle = base + 0.5 * (s + t) * direction
            if all(p.covers(p.flat(middle), tol) for p in (one, two)):
                found.append((base + s * direction, base + t * direction))
    return found


def mesh_panels(
    panels: Sequence[Panel],
    *,
    size: float,
    tolerance: float,
    lines: Iterable[Line] = (),
    points: Iterable[Vec] = (),
) -> list[PanelCells]:
    """Mesh ``panels`` into cells of three or four corners no larger than about ``size``.

    The cells of panels that meet share the joints of the line where they meet.
    ``lines`` lying on a panel are followed by cell edges and divided with it, so
    a member there can be connected to its joints; ``points`` get a joint. A
    panel that cannot be meshed says why and does not stop the others.
    """
    out = [PanelCells() for _ in panels]
    planes: dict[int, _Plane] = {}
    for k, panel in enumerate(panels):
        try:
            plane = _Plane(panel)
        except PlanMeshError as exc:
            out[k].problem = str(exc)
            continue
        if plane.off_plane > tolerance:
            out[k].problem = "The panel is not flat."
            continue
        planes[k] = plane

    given = [(np.asarray(a, dtype=float), np.asarray(b, dtype=float)) for a, b in lines]
    edges: list[Line] = [
        (plane.space(ring[i - 1]), plane.space(ring[i]))
        for plane in planes.values()
        for ring in plane.rings
        for i in range(len(ring))
    ]
    every = [
        line
        for line in (*edges, *_crossings(list(planes.values()), tolerance), *given)
        if float(np.linalg.norm(line[1] - line[0])) > tolerance
    ]
    spots = [np.asarray(p, dtype=float) for p in points]
    pieces = _divide(every, spots, size, tolerance)

    for k, plane in planes.items():
        whole = [
            (plane.flat(a), plane.flat(b))
            for a, b in pieces
            if plane.on_plane(a, tolerance) and plane.on_plane(b, tolerance)
        ]
        fixed = [plane.flat(p) for p in spots if plane.on_plane(p, tolerance)]
        try:
            mesh = mesh_plan(
                plane.rings[0],
                plane.rings[1:],
                size=size,
                fixed=fixed,
                whole_lines=whole,
                tolerance=tolerance,
            )
        except PlanMeshError as exc:
            out[k].problem = str(exc)
            continue
        corners = [plane.space(p) for p in mesh.points]
        out[k].cells = [tuple(corners[i] for i in cell) for cell in mesh.cells]
    return out


def _divide(lines: Sequence[Line], spots: Sequence[Vec], size: float, tol: float) -> list[Line]:
    """Every line in parts that end where another line or a point meets it."""
    if not lines:
        return []
    low = np.array([_box(line, tol)[0] for line in lines])
    high = np.array([_box(line, tol)[1] for line in lines])
    cuts: list[list[float]] = [[0.0, 1.0] for _ in lines]
    for i, line in enumerate(lines):
        near = np.flatnonzero(np.all((low[i + 1 :] <= high[i]) & (high[i + 1 :] >= low[i]), axis=1))
        for j in (int(n) + i + 1 for n in near):
            mine, theirs = _stations_between(line, lines[j], tol)
            cuts[i] += mine
            cuts[j] += theirs
    for p in spots:
        for i in map(int, np.flatnonzero(np.all((low <= p) & (high >= p), axis=1))):
            a, b = lines[i]
            u = b - a
            t = float((p - a) @ u) / float(u @ u)
            if 0.0 < t < 1.0 and float(np.linalg.norm(a + t * u - p)) <= tol:
                cuts[i].append(t)
    pieces: list[Line] = []
    for (a, b), stations in zip(lines, cuts, strict=True):
        length = float(np.linalg.norm(b - a))
        clean = [0.0]
        for t in sorted(stations):
            if (t - clean[-1]) * length > tol and (1.0 - t) * length > tol:
                clean.append(t)
        clean.append(1.0)
        for s, t in itertools.pairwise(clean):
            count = max(1, math.ceil((t - s) * length / size - 1e-9))
            stops = [a + (s + (t - s) * k / count) * (b - a) for k in range(count + 1)]
            pieces += list(itertools.pairwise(stops))
    return pieces


__all__ = ["Panel", "PanelCells", "mesh_panels", "panel_contains", "panel_normal"]
