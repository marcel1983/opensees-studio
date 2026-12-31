"""The geometry of Define → Create Curved Member (core.curved_frames)."""

from __future__ import annotations

import itertools
import math

import pytest

from opensees_studio.core import ElasticSection, Project
from opensees_studio.core.curved_frames import (
    CurvedMemberError,
    CurvedMemberSpec,
    arc_through,
    build_curved_member,
    span_rise,
)
from opensees_studio.core.design.members import design_members


def test_every_joint_of_an_arc_is_on_the_circle() -> None:
    spec = CurvedMemberSpec(span=12.0, rise=3.0, section_id=1, pieces=12, origin=(1.0, 2.0, 3.0))
    member = build_curved_member(spec, ndm=3, ndf=6)
    assert spec.radius == pytest.approx(7.5)
    for node in member.nodes:
        x, y, z = node.coords
        assert y == 2.0
        assert math.hypot(x - 7.0, z - (3.0 + 3.0 - 7.5)) == pytest.approx(7.5)
    assert member.nodes[0].coords == (1.0, 2.0, 3.0)
    assert member.nodes[-1].coords == (13.0, 2.0, 3.0)
    assert member.nodes[6].coords == pytest.approx((7.0, 2.0, 6.0))


def test_radius_and_angle_give_the_same_arc_past_a_semicircle_too() -> None:
    for degrees in (30.0, 90.0, 180.0, 250.0):
        span, rise = span_rise(5.0, math.radians(degrees))
        spec = CurvedMemberSpec(span=span, rise=rise, section_id=1, pieces=20)
        assert spec.radius == pytest.approx(5.0)
        assert spec.angle == pytest.approx(math.radians(degrees))
        assert spec.length() == pytest.approx(5.0 * math.radians(degrees), rel=3e-3)


def test_a_parabola_passes_through_its_ends_and_crown() -> None:
    points = CurvedMemberSpec(span=24.0, rise=6.0, section_id=1, form="parabolic").points()
    assert (points[0], points[8], points[-1]) == ((0.0, 0.0), (12.0, 6.0), (24.0, 0.0))


@pytest.mark.parametrize("plane", ["XZ", "YZ", "XY"])
@pytest.mark.parametrize("form", ["circular", "parabolic"])
def test_the_steel_check_takes_it_as_one_member(plane: str, form: str) -> None:
    spec = CurvedMemberSpec(span=10.0, rise=4.0, section_id=1, plane=plane, form=form)  # type: ignore[arg-type]
    built = build_curved_member(spec, ndm=3, ndf=6)
    project = Project(
        nodes=built.nodes,
        elements=built.elements,
        sections=[ElasticSection(id=1, E=2e11, A=0.01, Iz=1e-4, Iy=1e-5, G=8e10, J=1e-6)],
    )
    (member,) = design_members(project, curves=True)
    assert len(member.element_ids) == spec.pieces
    assert member.curve is not None and member.curve.in_plan == (plane == "XY")


@pytest.mark.parametrize(
    ("ndm", "ndf", "support", "expected"),
    [
        (3, 6, "pinned", (True, True, True, True, False, True)),
        (3, 6, "fixed", (True,) * 6),
        (3, 6, "free", (False,) * 6),
        (2, 3, "pinned", (True, False, True, False, False, False)),
        (2, 3, "fixed", (True, False, True, False, True, False)),
    ],
)
def test_the_supports_of_both_ends(ndm: int, ndf: int, support: str, expected: object) -> None:
    spec = CurvedMemberSpec(span=10.0, rise=2.0, section_id=1, support=support)  # type: ignore[arg-type]
    nodes = build_curved_member(spec, ndm=ndm, ndf=ndf).nodes
    assert nodes[0].restraint == nodes[-1].restraint == expected
    assert not any(any(n.restraint) for n in nodes[1:-1])


@pytest.mark.parametrize(
    "bad",
    [
        {"span": 0.0},
        {"rise": -1.0},
        {"pieces": 2},
        {"rise": 5.0, "pieces": 4},  # a semicircle in 4 pieces turns 45 degrees
        {"rise": 0.1, "pieces": 50},  # flatter than the steel check can tell
        {"span": math.nan},
    ],
)
def test_numbers_that_make_no_curved_member_are_refused(bad: dict[str, float]) -> None:
    with pytest.raises(CurvedMemberError):
        CurvedMemberSpec(**{"span": 10.0, "rise": 3.0, "section_id": 1, **bad})  # type: ignore[arg-type]


def test_a_model_that_cannot_hold_it_is_refused() -> None:
    spec = CurvedMemberSpec(span=10.0, rise=3.0, section_id=1, plane="XY")
    with pytest.raises(CurvedMemberError, match="XZ plane"):
        build_curved_member(spec, ndm=2, ndf=3)
    with pytest.raises(CurvedMemberError, match="frame model"):
        build_curved_member(spec, ndm=3, ndf=3)


@pytest.mark.parametrize("through", [(4.0, 0.0, 3.0), (0.0, 0.0, 8.0), (4.0, 2.0, 1.0)])
def test_an_arc_through_three_points(through: tuple[float, float, float]) -> None:
    start, end = (0.0, 0.0, 0.0), (8.0, 0.0, 0.0)
    points = arc_through(start, end, through)
    assert points[0] == start and points[-1] == end
    # Circumradius from the sides and the area of the triangle: R = abc / 4K.
    a, b, c = math.dist(end, through), math.dist(start, through), 8.0
    s = (a + b + c) / 2.0
    radius = a * b * c / (4.0 * math.sqrt(s * (s - a) * (s - b) * (s - c)))
    sides = [math.dist(p, q) for p, q in itertools.pairwise(points)]
    assert max(sides) == pytest.approx(min(sides))
    turn = 2.0 * math.asin(sides[0] / (2.0 * radius))
    assert turn <= math.radians(11.25) * (1 + 1e-9)
    # It passes on the side of the third point, through it: the polyline comes within a sagitta.
    sagitta = radius * (1.0 - math.cos(turn / 2.0))
    nearest = min(math.dist(p, through) for p in points)
    assert nearest <= math.hypot(sides[0] / 2.0, sagitta) * (1 + 1e-9)


@pytest.mark.parametrize(
    "through", [(4.0, 0.0, 0.0), (12.0, 0.0, 0.0), (0.0, 0.0, 0.0), (4.0, 0.0, 0.1)]
)
def test_three_points_in_line_or_nearly_make_no_arc(through: tuple[float, float, float]) -> None:
    with pytest.raises(CurvedMemberError):
        arc_through((0.0, 0.0, 0.0), (8.0, 0.0, 0.0), through)
