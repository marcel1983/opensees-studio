"""Curved members made of straight pieces are one design member (core.design.curved)."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

import numpy as np
import pytest

from opensees_studio.core import ElasticBeamColumn, ElasticSection, Node, Project, UnitSystem
from opensees_studio.core.design.members import DesignMember, design_members
from opensees_studio.services.curved_members import curved_member_notes
from opensees_studio.services.design_i18n import translate_design

PIN = (True, True, True, True, False, True)


def _section(sid: int) -> ElasticSection:
    return ElasticSection(id=sid, E=29000.0, A=10.0, Iz=100.0, Iy=500.0, G=11200.0, J=2.0)


def _project(
    points: Sequence[tuple[float, float, float]],
    links: Sequence[tuple[int, int]] | None = None,
    purlins: Sequence[int] = (),
    supports: Sequence[int] | None = None,
) -> Project:
    """Joints 1..n at ``points`` joined in order; a purlin along +Y at each of ``purlins``."""
    n = len(points)
    held = (1, n) if supports is None else supports
    nodes = [
        Node(id=k, coords=p, restraint=PIN if k in held else (False,) * 6)
        for k, p in enumerate(points, start=1)
    ]
    pairs = links or [(k, k + 1) for k in range(1, n)]
    elements = [ElasticBeamColumn(id=k, nodes=p, section_id=1) for k, p in enumerate(pairs, 1)]
    for m, k in enumerate(purlins, start=1):
        x, y, z = points[k - 1]
        nodes.append(Node(id=n + m, coords=(x, y + 5.0, z), restraint=PIN))
        elements.append(ElasticBeamColumn(id=100 + m, nodes=(k, n + m), section_id=2))
    return Project(
        ndm=3, ndf=6, nodes=nodes, sections=[_section(1), _section(2)], elements=elements
    )


def _arc(
    radius: float, start: float, end: float, pieces: int, in_plan: bool = False
) -> list[tuple[float, float, float]]:
    angles = [math.radians(start + (end - start) * k / pieces) for k in range(pieces + 1)]
    flat = [(radius * math.cos(a), radius * math.sin(a)) for a in angles]
    return [(x, y, 0.0) if in_plan else (x, 0.0, y) for x, y in flat]


def _parabola(span: float, rise: float, pieces: int) -> list[tuple[float, float, float]]:
    xs = [span * k / pieces for k in range(pieces + 1)]
    return [(x, 0.0, 4.0 * rise * x * (span - x) / span**2) for x in xs]


def _member(project: Project, element_id: int = 1) -> DesignMember:
    return next(m for m in design_members(project, curves=True) if element_id in m.element_ids)


@pytest.mark.parametrize("pieces", [6, 16, 48])
def test_an_arch_is_one_member_measured_along_the_arc(pieces: int) -> None:
    member = _member(_project(_parabola(24.0, 6.0, pieces)))
    assert member.element_ids == tuple(range(1, pieces + 1))
    # Closed form of the arc length of a parabola, H/L = 1/4 (slope 1 at the supports).
    exact = 0.5 * 24.0 * (math.sqrt(2.0) + math.asinh(1.0))
    assert member.length == pytest.approx(exact, rel=0.01)
    for axis in ("y", "z"):
        assert member.unbraced_length(pieces // 2, axis) == pytest.approx(member.length)  # type: ignore[arg-type]
    assert member.curve is not None
    assert (member.curve.span, member.curve.rise) == (pytest.approx(24.0), pytest.approx(6.0))
    assert not member.curve.in_plan
    assert member.uniform_cb(1, "z")


def test_without_asking_for_curves_every_piece_stays_alone() -> None:
    members = design_members(_project(_parabola(24.0, 6.0, 8)))
    assert [m.element_ids for m in members] == [(k,) for k in range(1, 9)]


def test_a_purlin_braces_the_arch_out_of_its_plane_only() -> None:
    project = _project(_arc(10.0, 150.0, 30.0, 12), purlins=(5, 9))
    member = _member(project)
    assert len(member.element_ids) == 12
    chord = 2.0 * 10.0 * math.sin(math.radians(5.0))
    # Local z is in the plane of a member of an X-Z arch.
    out_of_plane, in_plane = member.unbraced_length(6, "y"), member.unbraced_length(6, "z")
    assert out_of_plane == pytest.approx(4 * chord)
    assert in_plane == pytest.approx(12 * chord)


def test_a_beam_curved_in_plan_and_pieces_out_of_order_or_reversed() -> None:
    points = _arc(5.0, 0.0, 90.0, 6, in_plan=True)
    links = [(3, 4), (2, 1), (2, 3), (7, 6), (4, 5), (6, 5)]
    member = _member(_project(points, links))
    assert member.node_ids in ((1, 2, 3, 4, 5, 6, 7), (7, 6, 5, 4, 3, 2, 1))
    assert member.curve is not None and member.curve.in_plan
    assert member.curve.angle == pytest.approx(math.radians(75.0))  # five bends of 15 degrees


def test_pieces_divided_by_the_mesh_are_still_one_curve() -> None:
    corners = _arc(10.0, 150.0, 30.0, 6)
    points = [corners[0]]
    for a, b in itertools.pairwise(corners):
        middle = tuple(0.5 * (p + q) for p, q in zip(a, b, strict=True))
        points += [middle, b]  # type: ignore[list-item]
    member = _member(_project(points))
    assert len(member.element_ids) == 12
    assert member.curve is not None and member.curve.pieces == 6


def test_a_closed_ring_starts_at_a_support() -> None:
    points = _arc(5.0, 0.0, 330.0, 11, in_plan=True)
    links = [(k, k % 12 + 1) for k in range(1, 13)]
    member = _member(_project(points, links, supports=(4,)))
    assert len(member.element_ids) == 12
    assert member.node_ids[0] == member.node_ids[-1] == 4


@pytest.mark.parametrize(
    "points",
    [
        [(0.0, 0.0, 0.0), (5.0, 0.0, 1.0), (10.0, 0.0, 2.0), (15.0, 0.0, 1.0), (20.0, 0.0, 0.0)],
        [(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (8.0, 0.0, 2.0), (12.0, 0.0, 2.0)],
        [(0.0, 0.0, 0.0), (0.0, 0.0, 5.0), (5.0, 0.0, 6.0), (10.0, 0.0, 5.0), (10.0, 0.0, 0.0)],
        [(0.0, 0.0, 0.0), (5.0, 0.0, 1.0), (10.0, 0.0, 0.0), (15.0, 0.0, 1.0)],
    ],
    ids=["gable", "stair stringer", "portal", "zigzag"],
)
def test_bent_members_that_are_not_curves_are_left_alone(
    points: list[tuple[float, float, float]],
) -> None:
    project = _project(points)
    assert [m.element_ids for m in design_members(project, curves=True)] == [
        m.element_ids for m in design_members(project)
    ]


def test_an_s_curve_is_two_members() -> None:
    first = _arc(10.0, 120.0, 60.0, 6)
    x0, _, z0 = first[-1]
    second = [(2 * x0 - x, 0.0, 2 * z0 - z) for x, _, z in reversed(first[:-1])]
    members = design_members(_project(first + second), curves=True)
    assert sorted(len(m.element_ids) for m in members) == [5, 7]
    # The two chords at the inflection are collinear: one piece, which goes to one arc.


def test_the_notes_say_what_is_left_out_and_have_spanish() -> None:
    arch = _member(_project(_parabola(24.0, 6.0, 8)))
    plan = _member(_project(_arc(5.0, 0.0, 90.0, 6, in_plan=True)))
    shape = object()
    notes = curved_member_notes(arch, shape, UnitSystem.SI_M_N)
    assert "8 straight pieces" in notes[0] and any("Table 6-2" in n for n in notes)
    twisted = curved_member_notes(plan, shape, UnitSystem.SI_M_N)
    assert any("torsion and warping" in n for n in twisted)
    for note in (*notes, *twisted):
        spanish = translate_design(note, "es")
        assert spanish != note and spanish.startswith("Barra curva")
    straight = design_members(_project([(0.0, 0.0, 0.0), (5.0, 0.0, 0.0)]), curves=True)[0]
    assert curved_member_notes(straight, shape, UnitSystem.SI_M_N) == []
    assert np.isfinite(arch.length)
