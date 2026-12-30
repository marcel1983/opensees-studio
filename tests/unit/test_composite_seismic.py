"""AISC 341-22 for composite members, against the numbers of the provisions by hand."""

from __future__ import annotations

import math

import pytest

from opensees_studio.core.design.composite_column import ColumnSection, member_strengths
from opensees_studio.core.design.composite_column_model import ColumnSeismic, CompositeColumn
from opensees_studio.core.design.composite_seismic import (
    SeismicDemand,
    reduced_moment,
    seismic_requirements,
)
from tests.unit.test_composite_column import _box, _encased, _hss


def _run(
    section: ColumnSection, spec: ColumnSeismic, pressed: float = 0.0, slender: float = 0.0
) -> dict[str, tuple[bool, str]]:
    strengths = member_strengths(section, "LRFD", length_x=168.0, length_y=168.0)
    found = seismic_requirements(
        strengths, spec, SeismicDemand(pressed, slender), ry=1.1, method="LRFD"
    )
    return {q.name: (q.met, q.text) for q in found}


def _limit(found: dict[str, tuple[bool, str]], start: str) -> float:
    text = next(t for name, (_met, t) in found.items() if name.startswith(start))
    return float(text.replace("≤", "≥").split("≥")[1])


ENDS = dict(clear_height=168.0, end_spacing=4.0, end_length=28.0, legs_h=3, legs_b=3)


def test_moderately_ductile_ties() -> None:
    found = _run(_encased(), ColumnSeismic(ductility="moderate", **ENDS))
    assert set(found) == {
        "D1.4b.1(a) tie spacing at the ends",
        "D1.4b.1(c) tie spacing between the ends",
        "D1.4b.1(b) length of the end regions",
    }
    # min(24/2, 8 bars of 1, 24 ties of 3/8, 12) = 8, twice between; max(168/6, 24, 18) = 28.
    assert [_limit(found, f"D1.4b.1({k})") for k in "acb"] == [8.0, 16.0, 28.0]
    assert all(met for met, _ in found.values())


def test_close_ties_over_the_full_height_by_the_axial_force() -> None:
    section = _encased(tie_diameter=0.5, tie_spacing=6.0)
    braced = ColumnSeismic(frame="braced", **ENDS)
    pn = member_strengths(section, "LRFD", length_x=168.0, length_y=168.0).compression.nominal
    low, high = _run(section, braced, 0.19 * pn), _run(section, braced, 0.21 * pn)
    between = "tie spacing between the ends"
    assert low[f"D1.4b.2(b)(2) {between}"] == (True, "6 ≤ 6")
    assert high[f"D1.4b.2(b)(3) {between}"] == (False, "6 ≤ 4")
    # The core is 20.5 in. and three legs leave 10.25 in. between them.
    assert high["D1.4b.2(b)(3) distance between the legs along h"] == (True, "10.25 ≤ 14")
    below = braced.model_copy(update={"discontinued": True})
    assert f"D1.4b.2(b)(3) {between}" in _run(section, below, 0.11 * pn)
    waived = braced.model_copy(update={"steel_carries_gravity": True})
    found = _run(section, waived, 0.5 * pn)
    assert f"D1.4b.2(b)(2) {between}" in found
    assert not any(name.startswith("D1-8") for name in found)


def test_filled_walls_and_braces() -> None:
    column = _run(_box(0.25), ColumnSeismic())
    assert _limit(column, "Table D1.1b case 17") == pytest.approx(
        1.40 * math.sqrt(29000.0 / 55.0), rel=1e-3
    )
    pipe = _hss("HSS10.000X0.250")
    assert _limit(_run(pipe, ColumnSeismic(ductility="moderate")), "Table D1.1b case 18") == (
        pytest.approx(0.15 * 29000.0 / 55.0, rel=1e-3)
    )
    brace = _run(_hss(), ColumnSeismic(role="brace"), slender=210.0)
    assert brace["F2.5b(a) Lc/r of the steel section"] == (False, "210 ≤ 200")
    assert any(name.startswith("Table D1.1a case 5") for name in brace)


@pytest.mark.parametrize("section", [_hss(), _box(0.25), _encased(), _encased(anchors=False)])
def test_reduced_moment_falls_to_zero_at_the_axial_strength(section: ColumnSection) -> None:
    strengths = member_strengths(section, "LRFD", length_x=0.01, length_y=0.01)
    nominal = strengths.major.nominal
    pn = strengths.compression.nominal
    values = [reduced_moment(strengths, k * pn, major=True, method="LRFD") for k in (0, 0.6, 1.0)]
    assert values[0] == pytest.approx(nominal)
    assert nominal * 1.2 > values[1] > 0.0
    assert values[2] == pytest.approx(0.0, abs=1e-6 * nominal)


def test_the_model_refuses_what_has_no_rule() -> None:
    data = CompositeColumn(
        name="A", steel="HSS10X6X3/8", fy=50.0, fc=5.0, wc=1e-4, seismic=ColumnSeismic()
    ).model_dump()
    assert CompositeColumn(**data).seismic == ColumnSeismic()
    enc = _encased().encasement
    base = dict(name="B", steel="W10X45", fy=50.0, fc=5.0, wc=1e-4, encasement=enc)
    assert "seismic" not in CompositeColumn(**base).model_dump()  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="filled, not encased"):
        CompositeColumn(**base, seismic=ColumnSeismic(role="brace", **ENDS))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="clear height"):
        CompositeColumn(**base, seismic=ColumnSeismic())  # type: ignore[arg-type]
