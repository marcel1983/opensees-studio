"""Deflection and crack control of ACI 318-19 24.2 and 24.3 against published examples.

The beams are the deflection examples of the ACI Reinforced Concrete Design Handbook
(MNL-17(21), Vol. 2): the book reads its factors from charts, hence the 1 to 3 %.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from opensees_studio.core.design import aci318_serviceability as service
from opensees_studio.core.design.aci318_serviceability import ServiceSection
from opensees_studio.services.concrete_serviceability import service_role

FT_KIP = 12e3
ES = 29e6


def _section(h, b, bars, n, fc=4000.0, **flange):  # type: ignore[no-untyped-def]
    return ServiceSection(h, b, bars, ES / n, ES, 7.5 * math.sqrt(fc), **flange)


def _simple(span: float, moment: float) -> tuple[np.ndarray, np.ndarray]:
    x = np.linspace(0.0, span, 49)
    return x, 4.0 * moment * (x / span) * (1.0 - x / span)


def test_effective_inertia_of_a_singly_reinforced_rectangle() -> None:
    beam = _section(24.0, 14.0, ((21.4, 6.24),), 8.0)
    assert beam.gross == (pytest.approx(16128.0), pytest.approx(12.0))
    assert beam.cracking_moment / FT_KIP == pytest.approx(53.1, abs=0.05)
    assert beam.cracked()[1] == pytest.approx(11000.0, rel=0.01)
    assert beam.effective_inertia(177.0 * FT_KIP) == pytest.approx(11100.0, rel=0.015)
    assert beam.effective_inertia(30.0 * FT_KIP) == pytest.approx(16128.0)


def test_deflection_of_a_simple_span() -> None:
    beam = _section(24.0, 14.0, ((21.4, 6.24),), 8.0)
    found = []
    for moment in (120.0 * FT_KIP, 177.0 * FT_KIP):
        x, m = _simple(480.0, moment)
        shape = service.deflected_shape(x, m / (beam.ec * beam.effective_inertia(moment)))
        found.append(float(shape.max()))
    assert found[0] == pytest.approx(0.84, abs=0.01)
    assert found[1] == pytest.approx(1.24, abs=0.02)


def test_cracked_inertia_of_a_tee_and_of_a_doubly_reinforced_beam() -> None:
    tee = _section(38.0, 24.0, ((35.1, 28.08),), 9.0, bf=45.0, hf=6.5)
    assert tee.cracked()[1] == pytest.approx(147000.0, rel=0.01)
    double = _section(40.0, 18.0, ((2.6, 6.54), (35.4, 13.62)), 9.0)
    assert double.cracked()[1] == pytest.approx(79100.0, rel=0.005)
    assert double.compression_ratio == pytest.approx(6.54 / (18.0 * 35.4))


def test_flange_in_tension_only_raises_the_cracking_moment() -> None:
    web = _section(38.0, 24.0, ((35.1, 28.08),), 9.0)
    tee = _section(38.0, 24.0, ((35.1, 28.08),), 9.0, bf=45.0, hf=6.5, flange_compressed=False)
    assert tee.cracked() == pytest.approx(web.cracked())
    assert tee.cracking_moment > 1.3 * web.cracking_moment


def test_curvature_integration_matches_the_closed_forms() -> None:
    x, m = _simple(6.0, 1.0)
    assert service.deflected_shape(x, m).max() == pytest.approx(5.0 / 48.0 * 36.0, rel=1e-3)
    t = x / 6.0
    uniform = -((1.0 - t) ** 2) / 2.0  # w = 1/L², fixed at the start
    assert service.deflected_shape(x, uniform, "i")[-1] == pytest.approx(36.0 / 8.0, rel=1e-3)
    assert service.deflected_shape(x, uniform[::-1], "j")[0] == pytest.approx(4.5, rel=1e-3)


def test_long_term_factor_and_its_ages() -> None:
    assert [service.time_factor(m) for m in (0, 3, 6, 12, 60, 120)] == [0, 1.0, 1.2, 1.4, 2.0, 2.0]
    assert service.long_term_factor(2.0, 0.01) == pytest.approx(2.0 / 1.5)


def test_crack_spacing_limit() -> None:
    # Two thirds of 420 MPa and 50 mm to the bars: 255 mm; close cover, the second limit.
    assert service.crack_spacing_limit(280.0, 50.0) == pytest.approx(255.0)
    assert service.crack_spacing_limit(280.0, 20.0) == pytest.approx(300.0)
    assert service.crack_spacing_limit(0.0, 50.0) == math.inf


def test_steel_stress_is_near_m_over_as_jd() -> None:
    beam = _section(24.0, 14.0, ((21.4, 6.24),), 8.0)
    c, _ = beam.cracked()
    moment = 177.0 * FT_KIP
    assert beam.steel_stress(moment) == pytest.approx(moment / (6.24 * (21.4 - c / 3.0)))


@pytest.mark.parametrize(
    ("name", "role"),
    [
        ("DEAD", "D"),
        ("CM", "D"),
        ("LIVE", "L"),
        ("ROOF LIVE", "L"),
        ("CV", "L"),
        ("CVR", None),
        ("EQ X", None),
        ("Comb: D + WATER", None),
        ("1.2D+1.6L", None),
    ],
)
def test_service_role_of_a_case_name(name: str, role: str | None) -> None:
    assert service_role(name) == role
