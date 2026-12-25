"""Which beams are along the outside of a floor."""

from __future__ import annotations

from typing import Any

from opensees_studio.core import Node, Project
from opensees_studio.core.geometry.elements import ElasticBeamColumn, ShellMITC4Element
from opensees_studio.core.perimeter_beams import perimeter_beams


def _floor(
    points: dict[int, tuple[float, float]], beams: list[tuple[int, int]], z: float = 3.0
) -> Project:
    project = Project(ndm=3, ndf=6)
    for node_id, (x, y) in points.items():
        project.nodes.append(Node(id=node_id, coords=(x, y, z)))
    for k, pair in enumerate(beams, start=1):
        project.elements.append(_beam(k, pair))
    return project


def _beam(element_id: int, pair: tuple[int, int]) -> Any:
    return ElasticBeamColumn(id=element_id, nodes=pair, section_id=1)


def _grid(nx: int, ny: int) -> tuple[dict[int, tuple[float, float]], list[tuple[int, int]]]:
    points = {1 + i + nx * j: (6.0 * i, 5.0 * j) for j in range(ny) for i in range(nx)}
    beams = [(1 + i + nx * j, 2 + i + nx * j) for j in range(ny) for i in range(nx - 1)]
    beams += [(1 + i + nx * j, 1 + i + nx * (j + 1)) for j in range(ny - 1) for i in range(nx)]
    return points, beams


def _pairs(project: Project) -> set[tuple[int, ...]]:
    ids = perimeter_beams(project)
    return {tuple(sorted(e.nodes)) for e in project.elements if e.id in ids}


def test_a_grid_keeps_its_four_sides() -> None:
    project = _floor(*_grid(3, 3))
    assert _pairs(project) == {(1, 2), (2, 3), (3, 6), (6, 9), (8, 9), (7, 8), (4, 7), (1, 4)}


def test_the_inner_corner_of_an_l_is_on_the_perimeter() -> None:
    points, beams = _grid(3, 3)
    del points[9]
    project = _floor(points, [b for b in beams if 9 not in b])
    assert (5, 6) in _pairs(project) and (5, 8) in _pairs(project)
    assert (4, 5) not in _pairs(project) and (2, 5) not in _pairs(project)


def test_an_opening_and_a_cantilever_do_not_count() -> None:
    points, beams = _grid(4, 4)
    inner = {(6, 7), (10, 11), (6, 10), (7, 11)}  # the bay in the middle left open
    points[99] = (6.0, -2.0)
    project = _floor(points, [*beams, (2, 99)])
    found = _pairs(project)
    assert len(found) == 12
    assert not found & inner and (2, 99) not in found


def test_a_wall_closes_the_perimeter() -> None:
    points, beams = _grid(2, 2)
    project = _floor(points, [b for b in beams if b != (1, 2)])
    assert not _pairs(project)
    project.nodes += [Node(id=11, coords=(0.0, 0.0, 0.0)), Node(id=12, coords=(6.0, 0.0, 0.0))]
    project.elements.append(ShellMITC4Element(id=50, nodes=(11, 12, 2, 1), section_id=2))
    assert _pairs(project) == {(3, 4), (1, 3), (2, 4)}


def test_every_floor_has_its_own() -> None:
    points, beams = _grid(3, 3)
    project = _floor(points, beams)
    below = _floor({k + 20: xy for k, xy in points.items()}, [(i + 20, j + 20) for i, j in beams])
    project.nodes += [n.model_copy(update={"coords": (*n.coords[:2], 0.5)}) for n in below.nodes]
    project.elements += [e.model_copy(update={"id": e.id + 100}) for e in below.elements]
    project.elements.append(_beam(300, (1, 21)))  # a column
    assert len(perimeter_beams(project)) == 16


def test_a_plane_frame_has_none() -> None:
    project = Project(ndm=2, ndf=3)
    project.nodes += [Node(id=1, coords=(0.0, 0.0, 3.0)), Node(id=2, coords=(6.0, 0.0, 3.0))]
    project.elements.append(_beam(1, (1, 2)))
    assert perimeter_beams(project) == set()
