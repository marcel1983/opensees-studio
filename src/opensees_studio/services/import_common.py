"""What the model importers share: nodes by position, AISC names, material defaults.

Used by the IFC import and the Revit link. No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

import numpy as np

from opensees_studio.core.sections import (
    AngleShape,
    ChannelShape,
    PipeShape,
    RectShape,
    SectionShape,
    TeeShape,
    TubeShape,
    WideFlangeShape,
)

Vec = np.ndarray

#: Standard gravity, m/s² — turns a mass density into a unit weight.
G_SI = 9.80665

#: Defaults for a material the file says nothing about, SI (Pa, kg/m³).
STEEL_DEFAULTS = {"E": 200e9, "nu": 0.3, "density": 7850.0, "fy": 345e6}
CONCRETE_DEFAULTS = {"E": 24.9e9, "nu": 0.2, "density": 2400.0, "fc": 28e6}


class NodePool:
    """Nodes by position: points within ``tolerance`` of each other are one node."""

    def __init__(self, tolerance: float) -> None:
        self.tolerance = max(tolerance, 1e-12)
        self.coords: dict[int, Vec] = {}
        self.restraint: dict[int, list[bool]] = {}
        self.spring: dict[int, list[float]] = {}
        self._cells: dict[tuple[int, int, int], list[int]] = defaultdict(list)
        self._next = 1

    def _key(self, p: Vec) -> tuple[int, int, int]:
        t = self.tolerance
        return (math.floor(p[0] / t), math.floor(p[1] / t), math.floor(p[2] / t))

    def find(self, p: Vec, radius: float | None = None) -> int | None:
        r = self.tolerance if radius is None else radius
        if r <= self.tolerance:
            cx, cy, cz = self._key(p)
            best, best_d = None, r
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for nid in self._cells.get((cx + dx, cy + dy, cz + dz), ()):
                            d = float(np.linalg.norm(self.coords[nid] - p))
                            if d <= best_d:
                                best, best_d = nid, d
            return best
        best, best_d = None, r
        for nid, q in self.coords.items():
            d = float(np.linalg.norm(q - p))
            if d <= best_d:
                best, best_d = nid, d
        return best

    def put(self, nid: int, p: Vec) -> None:
        """A joint that exists already, kept apart even from one at the same place."""
        self.coords[nid] = np.asarray(p, dtype=float)
        self.restraint[nid] = [False] * 6
        self.spring[nid] = [0.0] * 6
        self._cells[self._key(self.coords[nid])].append(nid)

    def add(self, p: Vec, wanted_id: int | None = None) -> int:
        found = self.find(p)
        if found is not None:
            return found
        nid = wanted_id if wanted_id is not None and wanted_id not in self.coords else None
        if nid is None:
            while self._next in self.coords:
                self._next += 1
            nid = self._next
        self.put(nid, p)
        return nid


def aisc_candidates(names: Iterable[str | None]) -> list[str]:
    out: list[str] = []
    for raw in names:
        if not raw:
            continue
        for piece in (raw, raw.split(":")[-1]):
            text = piece.strip().upper().replace(" ", "").replace("×", "X")
            if text and text not in out:
                out.append(text)
    return out


def aisc_shape(names: Iterable[str | None]) -> Any:
    from opensees_studio.core.aisc import get_shape

    for name in aisc_candidates(names):
        try:
            return get_shape(name)
        except KeyError:
            continue
    return None


def thin_wall_torsion(shape: SectionShape) -> float:
    """Saint-Venant torsion constant of a hint, thin-walled (closed-form)."""
    if isinstance(shape, PipeShape):
        ro, ri = shape.od / 2, max(shape.od / 2 - shape.t, 0.0)
        return math.pi / 2 * (ro**4 - ri**4)
    if isinstance(shape, RectShape):
        long, short = max(shape.d, shape.b), min(shape.d, shape.b)
        return long * short**3 * (1 / 3 - 0.21 * short / long * (1 - short**4 / (12 * long**4)))
    if isinstance(shape, TubeShape):
        dm, bm = shape.d - shape.t, shape.b - shape.t
        return 2 * shape.t * dm**2 * bm**2 / (dm + bm)
    if isinstance(shape, (WideFlangeShape, ChannelShape)):
        return (2 * shape.bf * shape.tf**3 + (shape.d - 2 * shape.tf) * shape.tw**3) / 3
    if isinstance(shape, TeeShape):
        return (shape.bf * shape.tf**3 + (shape.d - shape.tf) * shape.tw**3) / 3
    if isinstance(shape, AngleShape):
        return (shape.d + shape.b - shape.t) * shape.t**3 / 3
    return 0.0
