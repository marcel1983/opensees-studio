"""AISC 360-22 Chapter I columns against the Design Examples v16 and closed forms."""

from __future__ import annotations

import math

import numpy as np
import pytest

from opensees_studio.core.design.aisc360 import Steel
from opensees_studio.core.design.composite_column import (
    ColumnDemand,
    ColumnSection,
    check_column,
    column_section,
    demand_ratios,
    interaction_coefficients,
    member_strengths,
    plate_box,
    requirements,
)
from opensees_studio.core.design.composite_column_model import (
    CompositeColumn,
    CompositeColumnSettings,
    Encasement,
    SteelBox,
)
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.units import UnitSystem
from opensees_studio.services.steel_design import shape_in_units

STEEL = Steel(Fy=50.0, E=29000.0, G=11200.0)
FT = 12.0


def _hss(name: str = "HSS10X6X3/8", fc: float = 5.0) -> ColumnSection:
    shape = shape_in_units(name, UnitSystem.US_IN_KIP)
    return column_section("CC1", shape, STEEL, fc=fc, wc_pcf=145.0)


def _box(t: float) -> ColumnSection:
    return column_section("BOX", plate_box("BOX", 30.0, 30.0, t), STEEL, fc=7.0, wc_pcf=145.0)


def _encased(anchors: bool = True, **changes: float) -> ColumnSection:
    values: dict[str, float] = dict(
        h=24.0, b=24.0, bar_diameter=1.0, bar_centre=2.5, fyr=60.0, tie_diameter=0.375,
        tie_spacing=12.0,
    )  # fmt: skip
    enc = Encasement(**{**values, **changes}, anchors=anchors)  # type: ignore[arg-type]
    shape = shape_in_units("W10X45", UnitSystem.US_IN_KIP)
    return column_section("SRC", shape, STEEL, fc=5.0, wc_pcf=145.0, encasement=enc)


def test_filled_hss_of_examples_i4_and_i6() -> None:
    section = _hss()
    assert section.Ac == pytest.approx(49.2, rel=0.002)
    assert section.major.inertia(section.major.concrete) == pytest.approx(353.0, rel=0.003)
    assert section.minor.inertia(section.minor.concrete) == pytest.approx(115.0, rel=0.003)
    assert section.rigidity(False) == pytest.approx(2_200_000.0, rel=0.01)
    lrfd = member_strengths(section, "LRFD", length_x=14 * FT, length_y=14 * FT)
    asd = member_strengths(section, "ASD", length_x=14 * FT, length_y=14 * FT)
    assert lrfd.compression.available == pytest.approx(368.0, rel=0.005)
    assert asd.compression.available == pytest.approx(245.0, rel=0.005)
    assert lrfd.major.available == pytest.approx(140.0 * FT, rel=0.01)
    assert lrfd.shear_major.nominal == pytest.approx(195.0, rel=0.01)
    for strengths, axial, moment, ratio in ((lrfd, 129.0, 120.0, 0.948), (asd, 98.2, 54.0, 0.739)):
        found = check_column(strengths, ColumnDemand(-axial, moment * FT, 0.0))
        assert found.ratios["Interaction"] == pytest.approx(ratio, rel=0.01)
        assert found.checks[-1].equation == "C-I5-1b"
    h1 = member_strengths(section, "LRFD", length_x=168.0, length_y=168.0, interaction="h1")
    found = check_column(h1, ColumnDemand(-129.0, 120.0 * FT, 0.0))
    assert found.ratios["Interaction"] == pytest.approx(1.11, rel=0.005)


@pytest.mark.parametrize(
    ("t", "kind", "pn", "mn", "ratio"),
    [(0.5, "noncompact", 7140.0, 3230.0, 0.413), (0.25, "slender", 4400.0, 1350.0, 0.799)],
)
def test_filled_box_of_example_i7(t: float, kind: str, pn: float, mn: float, ratio: float) -> None:
    section = _box(t)
    assert section.axial_class == kind
    s = member_strengths(section, "LRFD", length_x=360.0, length_y=360.0, interaction="h1")
    assert s.compression.nominal == pytest.approx(pn, rel=0.005)
    assert s.major.nominal == pytest.approx(mn * FT, rel=0.005)
    found = check_column(s, ColumnDemand(-1310.0, 552.0 * FT, 0.0))
    assert found.ratios["Interaction"] == pytest.approx(ratio, rel=0.006)
    # Table I5.1 is less demanding than H1.1 at these forces.
    exact = member_strengths(section, "LRFD", length_x=360.0, length_y=360.0)
    assert exact.coefficients is not None
    assert check_column(exact, ColumnDemand(-1310.0, 552.0 * FT, 0.0)).ratio < ratio


def test_encased_shape_of_examples_i9_and_i11() -> None:
    section = _encased()
    assert section.rigidity(False) == pytest.approx(51.3e6, rel=0.005)
    s = member_strengths(section, "LRFD", length_x=168.0, length_y=168.0)
    assert s.compression.nominal == pytest.approx(3150.0, rel=0.005)
    assert s.major.available == pytest.approx(673.0 * FT, rel=0.006)
    assert s.shear_major.available == pytest.approx(106.0, rel=0.005)
    found = check_column(s, ColumnDemand(-1170.0, 670.0 * FT, 0.0))
    assert found.ratios["Interaction"] == pytest.approx(0.996, rel=0.006)
    assert all(r.met for r in requirements(section))


def test_encased_shape_without_anchors_bends_as_the_steel_alone() -> None:
    section = _encased(anchors=False)
    s = member_strengths(section, "LRFD", length_x=168.0, length_y=168.0)
    assert s.major.nominal == pytest.approx(50.0 * section.shape.Zx)
    assert s.interaction == "h1"


def test_round_section_against_the_circular_segment() -> None:
    """Mp of a filled pipe: the plastic axis of two circles, solved in closed form."""
    section = _hss("HSS10.000X0.375")
    d, t = section.shape.D, section.shape.t  # type: ignore[union-attr]
    ro, ri, fy, fc = d / 2, d / 2 - t, 50.0, 0.95 * 5.0

    def segment(r: float, c: float) -> tuple[float, float]:
        """Area above the height ``c`` of a circle and its first moment about the centre."""
        theta = math.acos(c / r)
        return r * r * (theta - math.sin(theta) * math.cos(theta)), 2 / 3 * (r * r - c * c) ** 1.5

    low, high = 0.0, ri - 1e-9
    for _ in range(100):
        c = 0.5 * (low + high)
        steel = segment(ro, c)[0] - segment(ri, c)[0]
        total = math.pi * (ro**2 - ri**2)
        low, high = (c, high) if fy * (2 * steel - total) + fc * segment(ri, c)[0] > 0 else (low, c)
    exact = 2 * fy * (segment(ro, c)[1] - segment(ri, c)[1]) + fc * segment(ri, c)[1]
    found = member_strengths(section, "LRFD", length_x=0.0, length_y=0.0).major.nominal
    assert found == pytest.approx(exact, rel=0.003)


def test_table_i5_1() -> None:
    section = _box(0.25)
    csr = section.As * 50.0 / (section.Ac * 7.0)
    assert csr < 0.5
    cp, cm = interaction_coefficients(section)
    assert cp == pytest.approx(0.17 / csr**0.4)
    assert cm == pytest.approx(0.90 / csr**0.36)


def test_bare_steel_is_a_floor() -> None:
    """A long wall-heavy member with weak concrete is never less than its Chapter E strength."""
    section = _hss("HSS6X6X5/8", fc=3.0)
    for length in (60.0, 180.0, 360.0, 720.0):
        s = member_strengths(section, "LRFD", length_x=length, length_y=length)
        bare = section.shape.compression(STEEL, "LRFD", length_x=length, length_y=length)
        assert s.compression.available >= bare.available * (1 - 1e-12)


@pytest.mark.parametrize("p_delta", [False, True])
@pytest.mark.parametrize("section", [_hss(), _box(0.5), _box(0.25), _encased(), _encased(False)])
def test_arrays_follow_the_scalar_check(section: ColumnSection, p_delta: bool) -> None:
    rng = np.random.default_rng(3)
    for method in ("LRFD", "ASD"):
        s = member_strengths(section, method, length_x=200.0, length_y=150.0)  # type: ignore[arg-type]
        n = rng.uniform(-0.9, 0.5, 60) * s.compression.available
        rows = [rng.uniform(-1.0, 1.0, 60) * scale for scale in (900.0, 700.0, 40.0, 30.0)]
        arrays = demand_ratios(s, n, *rows, p_delta=p_delta)
        for k in range(60):
            demand = ColumnDemand(n[k], *(r[k] for r in rows))
            assert arrays[k] == pytest.approx(check_column(s, demand, p_delta=p_delta).ratio)


def test_requirements_that_fail() -> None:
    failing = {
        r.name for r in requirements(_encased(tie_spacing=14.0, bar_diameter=0.5)) if not r.met
    }
    assert failing == {
        "I2.1a(b) tie spacing",
        "I2.1a(c) bar area over the gross area",
    }
    assert any(not r.met for r in requirements(_box(0.18)))


def test_saved_settings() -> None:
    assert "composite_columns" not in DesignSettings().model_dump()
    column = CompositeColumn(name="CC1", steel="HSS10X6X3/8", fy=50.0, fc=5.0, wc=8.4e-5)
    settings = DesignSettings(composite_columns=CompositeColumnSettings(columns=[column]))
    text = settings.model_dump_json()
    assert "encasement" not in text
    assert DesignSettings.model_validate_json(text) == settings
    with pytest.raises(ValueError, match="twice"):
        CompositeColumnSettings(columns=[column, column.model_copy(update={"name": "cc1"})])
    with pytest.raises(ValueError, match="one of them"):
        CompositeColumn(name="X", fy=50.0, fc=5.0, wc=8.4e-5)
    with pytest.raises(ValueError, match="no room"):
        SteelBox(h=10.0, b=1.0, t=0.5)


def test_the_same_in_every_unit_system() -> None:
    from opensees_studio.services.composite_columns import default_column, section_of

    for kind in ("filled", "box", "encased"):
        shares = []
        for units in UnitSystem:
            section = section_of(default_column("CC1", kind, units), units)
            length = 14 * FT * section.inch
            s = member_strengths(section, "LRFD", length_x=length, length_y=length)
            kip, inch = section.ksi * section.inch**2, section.inch
            shares.append(
                (
                    s.compression.available / kip,
                    s.major.available / (kip * inch),
                    s.shear_major.available / kip,
                )
            )
            assert all(r.met for r in requirements(section)), (kind, units)
        for found in shares:
            assert found == pytest.approx(shares[0], rel=1e-6)
