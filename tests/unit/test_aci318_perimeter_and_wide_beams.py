"""Stirrups of perimeter beams (9.7.7.1) and beams wider than their column (18.6.2.1(c))."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from opensees_studio.core.design.aci318_ch18 import projection_factor, width_past_column
from opensees_studio.core.design.aci318_perimeter import end_spacing, perimeter_checks
from opensees_studio.core.design.rc_shapes import RectGeometry
from opensees_studio.services.concrete_autosize import grown
from opensees_studio.services.rc_frame_geometry import Joint, RcFrame, RcMember


@pytest.mark.parametrize(
    ("d", "bar", "stirrup", "expected"),
    [
        (440.0, 20.0, 10.0, 110.0),  # d/4
        (900.0, 16.0, 10.0, 128.0),  # 8 db
        (1400.0, 36.0, 10.0, 240.0),  # 24 ds
        (1400.0, 40.0, 16.0, 300.0),
    ],
)
def test_the_four_limits_of_the_ends(d: float, bar: float, stirrup: float, expected: float) -> None:
    assert end_spacing(d, bar, stirrup, 1.0) == pytest.approx(expected)


def test_away_from_the_supports_only_half_the_depth_counts() -> None:
    given: dict[str, Any] = {
        "spacing": 200.0,
        "d": 440.0,
        "smallest_bar": 20.0,
        "stirrup": 10.0,
        "mm": 1.0,
    }
    (along,) = perimeter_checks(spacing_end=None, **given)
    assert along.ratio == pytest.approx(200.0 / 220.0)
    ends = perimeter_checks(spacing_end=125.0, **given)[1]
    assert ends.ratio == pytest.approx(125.0 / 110.0) and ends.clause == "9.7.7.1(c)"


def _member(
    element_id: int, nodes: tuple[int, int], kind: str, axis: Any, b: float, h: float
) -> RcMember:
    y = np.array([0.0, 0.0, 1.0]) if kind == "beam" else np.array([1.0, 0.0, 0.0])
    return RcMember(
        SimpleNamespace(id=element_id, nodes=nodes),
        kind,
        6000.0,
        np.array(axis, dtype=float),
        y,
        np.cross(np.array(axis, dtype=float), y),
        RectGeometry(b=b, h=h, yc=0.0, zc=0.0, cover=50.0),
        None,  # type: ignore[arg-type]
        "",
        "X",
    )


def _frame(b: float) -> RcFrame:
    """A beam along X on a column of 600 mm along X and 400 across, and one of 500 x 500."""
    members = {
        1: _member(1, (1, 2), "beam", (1, 0, 0), b, 500.0),
        2: _member(2, (3, 1), "column", (0, 0, 1), 400.0, 600.0),
        3: _member(3, (4, 2), "column", (0, 0, 1), 500.0, 500.0),
    }
    return RcFrame(members, {1: Joint(1, below=[2]), 2: Joint(2, below=[3])})


@pytest.mark.parametrize(("latest", "allowed"), [(False, 375.0), (True, 350.0)])
def test_a_wide_beam_is_held_to_the_column_that_allows_the_least(
    latest: bool, allowed: float
) -> None:
    column = _frame(1300.0).beam_width_limit(1, projection_factor(latest))
    # 400 + 2 min(400, 0.7 · 600) = 1200 and 500 + 2 · 0.7 · 500 = 1200, or 1250 with 0.75.
    assert column is not None
    assert column[0] + 2.0 * column[1] == pytest.approx(1200.0)
    square = RcFrame(_frame(1300.0).members, {2: Joint(2, below=[3])})
    column = square.beam_width_limit(1, projection_factor(latest))
    assert column == pytest.approx((500.0, allowed))
    check = width_past_column(1300.0, column)
    assert check is not None and check.ratio == pytest.approx(400.0 / allowed)


def test_a_beam_no_wider_than_its_column_has_nothing_to_check() -> None:
    column = _frame(400.0).beam_width_limit(1, 0.75)
    assert width_past_column(400.0, column) is None
    assert width_past_column(900.0, None) is None


def test_a_beam_grows_no_wider_than_its_columns_allow() -> None:
    slim = RectGeometry(b=300.0, h=750.0, yc=0.0, zc=0.0, cover=50.0)
    assert grown(slim, "beam", 50.0) == replace(slim, b=350.0)
    assert grown(slim, "beam", 50.0, max_width=350.0) == replace(slim, b=350.0)
    assert grown(slim, "beam", 50.0, max_width=340.0) == replace(slim, h=800.0)
    assert grown(slim, "beam", 50.0, max_depth=750.0, max_width=340.0) == slim
