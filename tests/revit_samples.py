"""A small building as the Revit add-in writes it: SI, global axes, Z up.

One bay of 6 × 4 m and 3 m high: four W10X33 columns, four beams (the two along
X are W12X26), a secondary beam on the middle of those two, a 150 mm concrete
floor with a 1 × 1 m opening, a 200 mm wall under the edge x = 0, and dead, live
and wind loads.
"""

from __future__ import annotations

import copy
from typing import Any

LX, LY, H = 6.0, 4.0, 3.0

_UP = [0.0, 0.0, 1.0]


def _member(
    ident: str, role: str, start: list[float], end: list[float], section: str, **more: Any
) -> dict[str, Any]:
    return {
        "id": ident,
        "mark": ident,
        "role": role,
        "axis": [start, end],
        "section": section,
        "material": "steel",
        "depth_direction": [1.0, 0.0, 0.0] if role == "column" else _UP,
        **more,
    }


def _rect(x0: float, y0: float, x1: float, y1: float, z: float) -> list[list[float]]:
    return [[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]]


_CORNERS = [(0.0, 0.0), (LX, 0.0), (LX, LY), (0.0, LY)]

BUILDING: dict[str, Any] = {
    "format": "opensees-studio-revit",
    "version": 1,
    "source": {"application": "Autodesk Revit 2026", "document": "sample.rvt"},
    "levels": [
        {"id": "l0", "name": "Level 1", "elevation": 0.0},
        {"id": "l1", "name": "Level 2", "elevation": H},
        {"id": "l2", "name": "Parapet", "elevation": H + 1.0},
    ],
    "materials": [
        {
            "id": "steel",
            "name": "A992",
            "kind": "steel",
            "E": 199.948e9,
            "nu": 0.3,
            "density": 7850.0,
            "fy": 344.7e6,
            "fu": 448.2e6,
        },
        {
            "id": "concrete",
            "name": "Concrete 28 MPa",
            "kind": "concrete",
            "E": 24.9e9,
            "nu": 0.2,
            "density": 2400.0,
            "fc": 28e6,
        },
    ],
    "sections": [
        {"id": "col", "name": "W10X33", "family": "W Shapes-Column"},
        {"id": "girder", "name": "W12X26", "family": "W Shapes"},
        {
            "id": "beam",
            "name": "IPE 200",
            "family": "IPE",
            "shape": {"kind": "I", "d": 0.2, "b": 0.1, "tw": 0.0056, "tf": 0.0085},
            "A": 28.5e-4,
            "I_strong": 1943e-8,
            "I_weak": 142e-8,
        },
    ],
    "members": [
        *(
            _member(f"C{k}", "column", [x, y, 0.0], [x, y, H], "col")
            for k, (x, y) in enumerate(_CORNERS, start=1)
        ),
        _member("G1", "beam", [0.0, 0.0, H], [LX, 0.0, H], "girder"),
        _member("G2", "beam", [0.0, LY, H], [LX, LY, H], "girder"),
        _member("B1", "beam", [0.0, 0.0, H], [0.0, LY, H], "beam"),
        _member("B2", "beam", [LX, 0.0, H], [LX, LY, H], "beam"),
        _member(
            "B3",
            "beam",
            [3.0, 0.0, H],
            [3.0, LY, H],
            "beam",
            releases={"start": ["strong", "weak"], "end": ["strong", "weak"]},
        ),
    ],
    "panels": [
        {
            "id": "floor",
            "mark": "F1",
            "role": "floor",
            "contour": _rect(0.0, 0.0, LX, LY, H),
            "openings": [_rect(4.0, 1.0, 5.0, 2.0, H)],
            "thickness": 0.15,
            "material": "concrete",
        },
        {
            "id": "wall",
            "mark": "W1",
            "role": "wall",
            "contour": [[0.0, 0.0, 0.0], [0.0, LY, 0.0], [0.0, LY, H], [0.0, 0.0, H]],
            "thickness": 0.2,
            "material": "concrete",
        },
    ],
    "supports": [
        *(
            {"id": f"S{k}", "points": [[x, y, 0.0]], "fixity": ["fixed"] * 6}
            for k, (x, y) in enumerate(_CORNERS, start=1)
        ),
        {
            "id": "SW",
            "points": [[0.0, 0.0, 0.0], [0.0, LY, 0.0]],
            "fixity": ["fixed", "fixed", "fixed", "free", "free", "free"],
        },
    ],
    "load_cases": [
        {"id": "dl", "name": "DL1", "nature": "dead"},
        {"id": "ll", "name": "LL1", "nature": "live"},
        {"id": "wind", "name": "WIND1", "nature": "wind"},
    ],
    "area_loads": [
        {"id": "a1", "case": "dl", "host": "floor", "force": [0.0, 0.0, -1500.0]},
        {
            "id": "a2",
            "case": "ll",
            "contour": _rect(0.0, 0.0, 3.0, LY, H),
            "force": [0.0, 0.0, -2000.0],
        },
    ],
    "line_loads": [
        {
            "id": "q1",
            "case": "dl",
            "host": "G1",
            "start": [0.0, 0.0, H],
            "end": [LX, 0.0, H],
            "force_start": [0.0, 0.0, -5000.0],
            "force_end": [0.0, 0.0, -5000.0],
        },
        {
            "id": "q2",
            "case": "ll",
            "start": [1.0, 2.0, H],
            "end": [3.0, 2.0, H],
            "force_start": [0.0, 0.0, -1000.0],
            "force_end": [0.0, 0.0, -3000.0],
        },
    ],
    "point_loads": [
        {
            "id": "p1",
            "case": "wind",
            "host": "C2",
            "point": [LX, 0.0, 1.5],
            "force": [8000.0, 0.0, 0.0],
        },
        {"id": "p2", "case": "wind", "point": [LX, LY, H], "force": [10000.0, 0.0, 0.0]},
    ],
    "combinations": [
        {
            "id": "c1",
            "name": "1.2D+1.6L",
            "terms": [{"ref": "dl", "factor": 1.2}, {"ref": "ll", "factor": 1.6}],
        },
        {
            "id": "c2",
            "name": "Envelope",
            "envelope": True,
            "terms": [{"ref": "c1", "factor": 1.0}, {"ref": "wind", "factor": 1.0}],
        },
    ],
}


def building() -> dict[str, Any]:
    """A copy to change freely."""
    return copy.deepcopy(BUILDING)


#: What the loads of each case add up to, in newtons (without the self weight).
TOTALS = {
    "DL1": (0.0, 0.0, -1500.0 * (LX * LY - 1.0) - 5000.0 * LX),
    "LL1": (0.0, 0.0, -2000.0 * 3.0 * LY - 2000.0 * 2.0),
    "WIND1": (18000.0, 0.0, 0.0),
}
