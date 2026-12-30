"""AISC 360-22 I6 and I8.3 against the Design Examples v16 (I.3, I.8, I.12) and closed forms."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from opensees_studio.core.design.aisc360 import Steel
from opensees_studio.core.design.composite_column import ColumnSection, column_section, plate_box
from opensees_studio.core.design.composite_column_model import (
    BearingPlates,
    ColumnStuds,
    CompositeColumn,
    Encasement,
    LoadTransfer,
)
from opensees_studio.core.design.load_transfer import (
    _panel_moment,
    allocation,
    bond_strength,
    check_transfer,
    plate_thickness,
    side_breakout,
    stud_interaction,
    stud_shear,
    stud_tension,
)
from opensees_studio.core.units import UnitSystem
from opensees_studio.services.steel_design import shape_in_units

STEEL = Steel(Fy=50.0, E=29000.0, G=11200.0)
RING = BearingPlates(thickness=0.625, fy=50.0, projection=1.0)
PANELS = BearingPlates(thickness=0.625, fy=50.0, clip=0.75, sets=2)
STUDS = ColumnStuds(diameter=0.75, length=4.0, fu=65.0, gage=4.0, rows=5, spacing=10.0)
ENCASEMENT = Encasement(
    h=24.0, b=24.0, bar_diameter=1.0, bar_centre=2.5, fyr=60.0, tie_diameter=0.375,
    tie_spacing=12.0,
)  # fmt: skip


def _hss(name: str = "HSS10X6X3/8") -> ColumnSection:
    shape = shape_in_units(name, UnitSystem.US_IN_KIP)
    return column_section("CC1", shape, STEEL, fc=5.0, wc_pcf=145.0)


def _encased() -> ColumnSection:
    shape = shape_in_units("W10X45", UnitSystem.US_IN_KIP)
    return column_section("SRC", shape, STEEL, fc=5.0, wc_pcf=145.0, encasement=ENCASEMENT)


def _box(t: float) -> ColumnSection:
    return column_section("BOX", plate_box("BOX", 30.0, 30.0, t), STEEL, fc=7.0, wc_pcf=145.0)


@pytest.mark.parametrize(
    ("section", "part", "fraction", "equation"),
    [
        (_hss(), "steel", 0.287, "I6-1"),
        (_hss(), "concrete", 0.713, "I6-2a"),
        (_hss(), "both", 0.102, "I6.2c"),
        (_encased(), "steel", 0.805, "I6-1"),
        (_encased(), "concrete", 0.195, "I6-2a"),
        (_encased(), "both", 0.0540, "I6.2c"),
    ],
)
def test_force_allocation(
    section: ColumnSection, part: str, fraction: float, equation: str
) -> None:
    found = allocation(section, part, tension=False)  # type: ignore[arg-type]
    assert found.fraction == pytest.approx(fraction, abs=0.0012)
    assert found.equation == equation


def test_bearing_plate_of_example_i3() -> None:
    how = LoadTransfer(mechanism="bearing", plates=RING)
    for method, force, need, rn, tp in (
        ("LRFD", 173.0, 49.7, 138.0, 0.512),
        ("ASD", 116.0, 33.3, 92.2, 0.515),
    ):
        found = check_transfer(_hss(), how, method, force=force)  # type: ignore[arg-type]
        assert found.force == pytest.approx(need, rel=0.005)
        assert found.checks[0].capacity == pytest.approx(rn, rel=0.006)
        assert found.thickness_needed == pytest.approx(tp, rel=0.005)
        assert found.ratio < 1.0 and found.met


def test_bond_of_example_i3() -> None:
    found = check_transfer(_hss(), LoadTransfer(), "LRFD", force=173.0)
    assert found.length == pytest.approx(12.0)
    assert found.checks[0].capacity == pytest.approx(7.19, rel=0.003)
    assert found.ratio > 1.0
    assert bond_strength(_hss(), 12.0, "ASD").available == pytest.approx(4.79, rel=0.003)


def test_plates_and_studs_of_example_i8() -> None:
    section = _encased()
    plates = LoadTransfer(applied_to="concrete", mechanism="bearing", plates=PANELS)
    found = check_transfer(section, plates, "LRFD", force=1560.0)
    assert found.force == pytest.approx(304.0, rel=0.003)
    assert found.length == pytest.approx(48.0)
    assert found.checks[0].capacity == pytest.approx(741.0, rel=0.005)
    assert found.thickness_needed == pytest.approx(0.622, rel=0.003)
    studs = LoadTransfer(applied_to="concrete", mechanism="anchors", studs=STUDS)
    found = check_transfer(section, studs, "LRFD", force=1560.0)
    assert found.studs_needed == 20
    assert STUDS.count == 20
    assert found.checks[0].capacity == pytest.approx(20 * 18.7, rel=0.003)
    assert found.met, [r for r in found.requirements if not r.met]
    # The example prints 334 kip with Vb = 21.2 kip of ACI 318-19 Eq. (17.7.2.2.2); that
    # clause also caps Vb at Eq. (17.7.2.2.1b), 9 sqrt(5000) 10^1.5 = 20.1 kip.
    breakout = side_breakout(section, STUDS, "LRFD")
    cap = 9.0 * math.sqrt(5000.0) * 10.0**1.5 / 1000.0
    assert cap == pytest.approx(20.1, rel=0.002)
    assert breakout.available == pytest.approx(334.0 * cap / 21.2, rel=0.005)


def test_stud_of_example_i12() -> None:
    for method, shear, tension, v, t, ratio in (
        ("LRFD", 10.4, 15.6, 18.7, 21.5, 0.962),
        ("ASD", 7.0, 10.5, 12.4, 14.4, 0.976),
    ):
        qv = stud_shear(0.75, 65.0, method).available  # type: ignore[arg-type]
        qt = stud_tension(0.75, 65.0, method).available  # type: ignore[arg-type]
        assert (qv, qt) == pytest.approx((v, t), rel=0.004)
        assert stud_interaction(shear / qv, tension / qt) == pytest.approx(ratio, rel=0.004)


def test_studs_in_tension_ask_for_more_length_and_room() -> None:
    pulled = STUDS.model_copy(update={"tension": 5.0})
    how = LoadTransfer(mechanism="anchors", studs=pulled)
    found = check_transfer(_encased(), how, "LRFD", force=100.0)
    missed = {r.name for r in found.requirements if not r.met}
    assert "I8.3 stud length over its diameter" in missed
    assert "I8.3b stud spacing in tension" in missed
    assert [c.equation for c in found.checks][1:3] == ["I8-4", "I8-5"]


def test_the_two_plate_patterns_meet() -> None:
    for fixed in (False, True):
        wide = _panel_moment(1.0, 2.0, fixed)
        assert _panel_moment(1.0, 2.0 - 1e-9, fixed) == pytest.approx(wide)


def test_ring_in_a_pipe_against_the_plastic_circular_plate() -> None:
    """With almost no opening, m = w R²/6: the simply supported circular plate."""
    section = _hss("HSS10.000X0.375")
    radius = section.shape.D / 2.0 - section.shape.t  # type: ignore[union-attr]
    ring = BearingPlates(thickness=1.0, fy=50.0, projection=radius * (1 - 1e-6))
    force = 100.0
    pressure = force / section.Ac
    exact = math.sqrt(4.0 * pressure * radius**2 / 6.0 / (0.9 * 50.0))
    assert plate_thickness(section, ring, force, "LRFD") == pytest.approx(exact, rel=1e-3)


def test_slender_walls_and_tension() -> None:
    slender = _box(0.25)
    assert not check_transfer(slender, LoadTransfer(), "LRFD", force=100.0).met
    on_concrete = allocation(slender, "concrete", tension=False)
    assert on_concrete.equation == "I6-2b"
    assert 0.0 < on_concrete.fraction < allocation(_box(0.5), "concrete", tension=False).fraction
    assert allocation(_hss(), "steel", tension=True).fraction == 0.0
    assert allocation(_hss(), "concrete", tension=True).fraction == 1.0
    how = LoadTransfer(applied_to="concrete")
    assert not check_transfer(_hss(), how, "LRFD", force=10.0, tension=True).met


def test_a_joint_the_column_passes_through() -> None:
    how = LoadTransfer(connection_depth=9.0)
    assert check_transfer(_hss(), how, "LRFD", force=1.0, through=True).length == 33.0
    poured = LoadTransfer(applied_to="concrete", connection_depth=9.0)
    assert check_transfer(_hss(), poured, "LRFD", force=1.0, through=True).length == 21.0


def test_what_the_model_refuses() -> None:
    with pytest.raises(ValidationError, match="plates"):
        LoadTransfer(mechanism="bearing")
    with pytest.raises(ValidationError, match="studs"):
        LoadTransfer(mechanism="anchors")
    with pytest.raises(ValidationError, match="bond"):
        CompositeColumn(
            name="A", steel="W10X45", fy=50.0, fc=5.0, wc=1e-4, encasement=ENCASEMENT,
            transfer=LoadTransfer(),
        )  # fmt: skip
    plain = CompositeColumn(name="A", steel="HSS6X6X3/8", fy=50.0, fc=5.0, wc=1e-4)
    assert "transfer" not in plain.model_dump()
    with pytest.raises(ValueError, match="opening"):
        check_transfer(
            _hss(),
            LoadTransfer(
                mechanism="bearing", plates=BearingPlates(thickness=1, fy=50, projection=4)
            ),
            "LRFD",
            force=1.0,
        )
