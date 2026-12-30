"""AISC 360-22 Chapter I composite beams, against the Manual's Design Examples.

Golden values from the AISC Companion to the Manual (v16), Design Examples I.1
(W21x50 beam, deck perpendicular) and I.2 (W24x76 girder, deck parallel). The
examples round their intermediate values, so each value is held within 1 %.
"""

from __future__ import annotations

import math

import pytest

from opensees_studio.core import UnitSystem
from opensees_studio.core.design.aisc360 import IShape, Steel
from opensees_studio.core.design.composite_beam import (
    CompositeBeamInput,
    Slab,
    SlabBars,
    Studs,
    SupportDemand,
    check_composite_beam,
    concrete_modulus,
    cracked_inertia,
    effective_width,
    equivalent_inertia,
    gravity_cb,
    lower_bound_inertia,
    negative_lp,
    negative_plastic_moment,
    plastic_moment,
    stud_strength,
    transformed_section,
)
from opensees_studio.core.design.composite_model import (
    CompositeBeam,
    CompositeDeck,
    CompositeSettings,
    deck_rib_width,
    with_deck,
)
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.services.steel_design import shape_in_units

STEEL = Steel(Fy=50.0, E=29000.0, G=11200.0, Fu=65.0)
EC = concrete_modulus(145.0, 4.0)


def _shape(name: str) -> IShape:
    shape = shape_in_units(name, UnitSystem.US_IN_KIP)
    assert isinstance(shape, IShape)
    return shape


def _close(value: float, expected: float, rel: float = 0.01) -> None:
    assert value == pytest.approx(expected, rel=rel)


def test_concrete_modulus_is_wc_to_the_1_5_times_root_fc() -> None:
    _close(EC, 145.0**1.5 * 2.0, rel=1e-12)


def test_example_i1_stud_strength_weak_position() -> None:
    slab = Slab(tc=4.5, fc=4.0, Ec=EC, orientation="perpendicular", hr=3.0, wr=6.0, pitch=12.0)
    one, _ = stud_strength(slab, Studs(diameter=0.75, Fu=65.0, height=4.5, per_rib=1, strong=False))
    two, _ = stud_strength(slab, Studs(diameter=0.75, Fu=65.0, height=4.5, per_rib=2, strong=False))
    _close(one, 17.2)
    _close(two, 14.6)


def test_example_i1_flexural_strength_and_lower_bound_inertia() -> None:
    shape = _shape("W21X50")
    slab = Slab(tc=4.5, fc=4.0, Ec=EC, orientation="perpendicular", hr=3.0, wr=6.0, pitch=12.0)
    plastic = plastic_moment(shape, 50.0, slab, 120.0, 386.0)
    _close(0.9 * plastic.Mn / 12.0, 769.0)
    ilb, _ = lower_bound_inertia(shape, 50.0, slab, 120.0, 386.0)
    _close(ilb, 2520.0)


def test_example_i2_parallel_deck_girder() -> None:
    shape = _shape("W24X76")
    slab = Slab(tc=4.5, fc=4.0, Ec=EC, orientation="parallel", hr=3.0, wr=6.0, pitch=12.0)
    plastic = plastic_moment(shape, 50.0, slab, 90.0, 560.0)
    _close(plastic.a, 1.83)
    _close(plastic.Mn / 12.0, 1420.0)
    qn, _ = stud_strength(slab, Studs(diameter=0.75, Fu=65.0, height=4.5))
    _close(qn, 21.5)
    trans = transformed_section(shape, slab, 90.0, 29000.0)
    _close(trans.Itr, 6790.0)
    ilb, _ = lower_bound_inertia(shape, 50.0, slab, 90.0, 581.0)
    _close(ilb, 4730.0)
    cf = min(shape.A * 50.0, 0.85 * 4.0 * (90.0 * 4.5 + 90.0 * 0.5 * 3.0))
    _close(equivalent_inertia(shape.Ix, trans.Itr, 581.0 / cf), 5480.0)


def test_effective_width_is_an_eighth_of_the_span_or_half_the_spacing() -> None:
    b, _ = effective_width(540.0, (120.0, 120.0))
    assert b == pytest.approx(120.0)
    b, _ = effective_width(360.0, (120.0, 120.0))
    assert b == pytest.approx(90.0)
    b, _ = effective_width(540.0, (120.0, None), (None, 6.0))
    assert b == pytest.approx(66.0)


def test_equivalent_inertia_has_no_reduction_and_caps_the_ratio() -> None:
    assert equivalent_inertia(1000.0, 3000.0, 1.0) == pytest.approx(3000.0)
    assert equivalent_inertia(1000.0, 3000.0, 2.0) == pytest.approx(3000.0)
    assert equivalent_inertia(1000.0, 3000.0, 0.25) == pytest.approx(2000.0)


def _beam_input(**changes: object) -> CompositeBeamInput:
    shape = _shape("W21X50")
    slab = Slab(tc=4.5, fc=4.0, Ec=EC, orientation="perpendicular", hr=3.0, wr=6.0, pitch=12.0)
    values: dict[str, object] = {
        "name": "B1",
        "shape": shape,
        "steel": STEEL,
        "slab": slab,
        "studs": Studs(diameter=0.75, Fu=65.0, height=4.5, strong=False),
        "span": 540.0,
        "b": 120.0,
        "mu": 678.0 * 12.0,
        "vu": 60.3,
        "mu_construction": 344.0 * 12.0,
        "live_deflection": 1.0,
    }
    values.update(changes)
    return CompositeBeamInput(**values)  # type: ignore[arg-type]


def test_check_designs_the_studs_and_passes_example_i1_loads() -> None:
    result = check_composite_beam(_beam_input())
    assert result.ok
    assert result.studs_per_half > 0
    assert 0.25 <= result.composite <= 1.0
    # Over 30 ft one of the Commentary's ductility conditions holds: at least half
    # composite action, or 16 kip/ft of stud strength along the shear span.
    per_foot = result.studs_per_half * result.qn / (540.0 / 2.0 / 12.0)
    assert result.composite >= 0.5 - 1e-9 or per_foot >= 16.0
    assert result.phi_mn >= 678.0 * 12.0
    assert math.isclose(result.camber % 0.25, 0.0, abs_tol=1e-12)
    assert all(met for _name, met, _text in result.details)


def test_check_reports_too_few_studs_given_by_the_user() -> None:
    result = check_composite_beam(_beam_input(studs_per_half=6))
    assert not result.ok
    assert any(check.ratio > 1.0 for check in result.checks)


def test_settings_save_nothing_by_default_and_round_trip() -> None:
    assert "composite" not in DesignSettings().model_dump(mode="json")
    deck = CompositeDeck(name="D1", hr=3.0, wr=6.0, pitch=12.0, tc=4.5, fc=4.0, wc=145.0 / 1728e3)
    settings = DesignSettings(
        composite=CompositeSettings(decks=[deck], beams=[CompositeBeam(element_id=5, deck="D1")])
    )
    dumped = settings.model_dump(mode="json")
    beam = dumped["composite"]["beams"][0]
    assert beam == {"element_id": 5, "deck": "D1"}
    assert DesignSettings.model_validate(dumped) == settings


def test_with_deck_replaces_a_deck_of_the_same_name() -> None:
    first = CompositeDeck(name="D1", hr=3.0, wr=6.0, pitch=12.0, tc=4.5, fc=4.0, wc=1.0)
    second = first.model_copy(update={"tc": 3.5})
    settings = with_deck(with_deck(None, first), second)
    assert [d.tc for d in settings.decks] == [3.5]


def test_deck_rib_width_is_the_average_but_not_over_the_top_opening() -> None:
    assert deck_rib_width(6.0, 7.0) == pytest.approx(6.5)
    assert deck_rib_width(8.0, 7.0) == pytest.approx(7.0)


# ── negative flexure over a support (I3.2b) ──
def _fibre_moment(shape: IShape, slab: Slab, bars: SlabBars, fy: float) -> float:
    """Mn by slicing the section: bars and upper steel in tension, the rest in compression.

    Shares nothing with the check: a neutral axis found by bisection over 20,000 slices.
    """
    tw = (shape.A - 2.0 * shape.bf * shape.tf) / (shape.d - 2.0 * shape.tf)
    n = 20000
    h = shape.d / n
    rows = [
        ((k + 0.5) * h, (shape.bf if min(k, n - 1 - k) * h < shape.tf else tw) * h * fy)
        for k in range(n)
    ]
    pull = bars.area * bars.Fy
    low, high = 0.0, shape.d
    for _ in range(60):
        axis = 0.5 * (low + high)
        net = pull + sum(f if y < axis else -f for y, f in rows)
        low, high = (axis, high) if net < 0.0 else (low, axis)
    arm = slab.depth - bars.depth
    return pull * (arm + axis) + sum(f * abs(y - axis) for y, f in rows)


def _negative_input(**changes: object) -> CompositeBeamInput:
    values: dict[str, object] = {
        "mu": 200.0 * 12.0,
        "supports": (SupportDemand("start", 400.0 * 12.0, 1.0, 36.0, 100.0, "U1"),),
        "bars": SlabBars(area=3.0, Fy=60.0, depth=2.0),
        "positive_length": 200.0,
    }
    values.update(changes)
    return _beam_input(**values)


@pytest.mark.parametrize("name", ["W21X50", "W18X35", "W24X76"])
def test_negative_plastic_moment_is_the_one_of_the_sliced_section(name: str) -> None:
    shape = _shape(name)
    slab = _beam_input().slab
    bars = SlabBars(area=3.0, Fy=60.0, depth=2.0)
    found = negative_plastic_moment(shape, 50.0, slab, bars, 180.0)
    assert found.Mn == pytest.approx(_fibre_moment(shape, slab, bars, 50.0), rel=2e-3)


def test_without_bars_the_steel_alone_resists_the_support_moment() -> None:
    result = check_composite_beam(_negative_input(bars=None))
    check = next(c for c in result.checks if c.name == "Negative flexure at the supports")
    assert check.capacity == pytest.approx(0.9 * 50.0 * _shape("W21X50").Zx)
    assert "steel alone" in check.equation
    assert result.support_studs == 0


def test_slab_bars_count_only_when_the_bottom_flange_is_braced_within_lp() -> None:
    shape = _shape("W21X50")
    bars = SlabBars(area=3.0, Fy=60.0, depth=2.0)
    lp = negative_lp(shape, STEEL, bars)
    # The cover plate moves the neutral axis up, so F4-7 gives less than F2-5.
    assert 36.0 < lp < 1.76 * shape.ry * math.sqrt(29000.0 / 50.0)
    braced = check_composite_beam(_negative_input())
    loose = check_composite_beam(
        _negative_input(supports=(SupportDemand("start", 4800.0, 1.0, 1.01 * lp, 100.0),))
    )
    assert braced.phi_mn_negative > 1.2 * loose.phi_mn_negative
    assert braced.support_studs == math.ceil(180.0 / braced.qn)
    alone = next(c for c in loose.checks if c.name == "Negative flexure at the supports")
    assert "steel alone" in alone.equation
    assert any("not counted" in str(s) for s in alone.steps)


def test_few_studs_over_the_support_limit_the_force_of_the_bars() -> None:
    full = check_composite_beam(_negative_input())
    few = check_composite_beam(_negative_input(support_studs=3))
    assert few.phi_mn_negative < full.phi_mn_negative


def test_deflections_of_a_continuous_beam_take_the_weighted_inertia() -> None:
    simple = check_composite_beam(_negative_input(supports=(), bars=None))
    alone = check_composite_beam(_negative_input(bars=None))
    ix = _shape("W21X50").Ix
    assert alone.inertia == pytest.approx(0.6 * simple.inertia + 0.4 * ix)
    bars = SlabBars(area=3.0, Fy=60.0, depth=2.0)
    shape, slab = _shape("W21X50"), _beam_input().slab
    area, arm = shape.A + 3.0, shape.d / 2.0 + 5.5
    centre = 3.0 * arm / area
    expected = ix + shape.A * centre**2 + 3.0 * (arm - centre) ** 2
    assert cracked_inertia(shape, slab, bars) == pytest.approx(expected)


def test_gravity_cb_is_the_one_of_the_commentary_example() -> None:
    """Figure C-F1.4: -100, +50 and +200 kip-ft give Cb = 5.67."""
    assert gravity_cb(-100.0, 50.0, 200.0) == pytest.approx(5.67, abs=0.005)
    assert gravity_cb(200.0, 50.0, -100.0) == pytest.approx(5.67, abs=0.005)
    # Both ends fixed under a uniform load: 3 - 2/3 + 8/3 x 0.5 / 2.
    assert gravity_cb(-1.0, 0.5, -1.0) == pytest.approx(3.0)
    assert gravity_cb(-1.0, -0.2, -1.0) == 1.0
