"""Panels in space are meshed together: what meets shares its joints."""

from __future__ import annotations

import numpy as np
import pytest

from opensees_studio.core.panel_mesh import Panel, mesh_panels, panel_contains, panel_normal


def _rect(*corners: tuple[float, float, float]) -> list[np.ndarray]:
    return [np.array(c, dtype=float) for c in corners]


FLOOR = Panel(_rect((0, 0, 3), (6, 0, 3), (6, 4, 3), (0, 4, 3)))


def _joints(cells: list[tuple[np.ndarray, ...]]) -> set[tuple[float, ...]]:
    return {tuple(np.round(p, 6) + 0.0) for cell in cells for p in cell}


def test_a_wall_that_crosses_a_floor_in_its_middle_is_connected_to_it() -> None:
    wall = Panel(_rect((2.3, 0, 0), (2.3, 4, 0), (2.3, 4, 6), (2.3, 0, 6)))
    floor, crossing = mesh_panels([FLOOR, wall], size=1.0, tolerance=1e-6)
    on_floor = {p for p in _joints(floor.cells) if p[0] == 2.3}
    on_wall = {p for p in _joints(crossing.cells) if p[2] == 3.0}
    assert len(on_floor) >= 5
    assert on_floor == on_wall


def test_two_floors_with_edges_that_overlap_in_part_agree_on_the_joints() -> None:
    other = Panel(_rect((1.5, 4, 3), (4.2, 4, 3), (4.2, 7, 3), (1.5, 7, 3)))
    first, second = mesh_panels([FLOOR, other], size=1.0, tolerance=1e-6)
    shared = {p for p in _joints(second.cells) if p[1] == 4.0}
    assert {(1.5, 4.0, 3.0), (4.2, 4.0, 3.0)} <= shared
    assert shared == {p for p in _joints(first.cells) if p[1] == 4.0 and 1.5 <= p[0] <= 4.2}


def test_a_beam_and_a_point_on_a_panel_get_joints() -> None:
    beam = (np.array([0.0, 1.3, 3.0]), np.array([6.0, 1.3, 3.0]))
    spot = np.array([2.71, 3.14, 3.0])
    (floor,) = mesh_panels([FLOOR], size=1.0, tolerance=1e-6, lines=[beam], points=[spot])
    joints = _joints(floor.cells)
    assert (2.71, 3.14, 3.0) in joints
    assert sum(1 for p in joints if p[1] == 1.3) >= 7


def test_an_inclined_roof_keeps_its_area_and_its_plane() -> None:
    roof = Panel(_rect((0, 0, 3), (4, 0, 6), (4, 5, 6), (0, 5, 3)))
    (mesh,) = mesh_panels([roof], size=1.0, tolerance=1e-6)
    area = 0.0
    for cell in mesh.cells:
        for k in range(1, len(cell) - 1):
            area += np.linalg.norm(np.cross(cell[k] - cell[0], cell[k + 1] - cell[0])) / 2
        assert all(p[2] == pytest.approx(3 + 0.75 * p[0]) for p in cell)
    assert area == pytest.approx(25.0)


def test_a_panel_that_is_not_flat_says_so_and_the_others_go_on() -> None:
    bent = Panel(_rect((0, 0, 0), (1, 0, 0), (1, 1, 0.5), (0, 1, 0)))
    line = Panel(_rect((0, 0, 0), (1, 0, 0), (2, 0, 0)))
    first, second, third = mesh_panels([bent, line, FLOOR], size=1.0, tolerance=1e-6)
    assert "flat" in first.problem and not first.cells
    assert "area" in second.problem and not second.cells
    assert third.cells and not third.problem


def test_contains_and_normal() -> None:
    assert panel_contains(FLOOR, np.array([3.0, 2.0, 3.0]), 1e-6)
    assert panel_contains(FLOOR, np.array([0.0, 2.0, 3.0]), 1e-6)  # its edge
    assert not panel_contains(FLOOR, np.array([3.0, 2.0, 3.1]), 1e-6)
    assert panel_normal(FLOOR.contour) == pytest.approx([0, 0, 1])
