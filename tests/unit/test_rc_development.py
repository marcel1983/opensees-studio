"""Development lengths of ACI 318: hand formulas in mm and MPa."""

from __future__ import annotations

import math

import pytest

from opensees_studio.core.design import rc_development as rd
from opensees_studio.services.drawings.rc_members import development

FC, FY = 28.0, 420.0


def test_straight_bars() -> None:
    root = math.sqrt(FC)
    assert rd.straight_length(20.0, FC, FY) == pytest.approx(420.0 / (2.1 * root) * 20.0)
    assert rd.straight_length(25.0, FC, FY, top=True) == pytest.approx(
        1.3 * 420.0 / (1.7 * root) * 25.0
    )
    assert rd.straight_length(10.0, FC, FY) == pytest.approx(420.0 / (2.1 * root) * 10.0)
    assert rd.straight_length(8.0, 60.0, FY) == 300.0
    # The confinement term is held to 2.5.
    assert rd.straight_length(25.0, FC, FY, confinement=4.0) == pytest.approx(
        420.0 / (1.1 * root * 2.5) * 25.0
    )
    assert rd.straight_length(25.0, FC, 550.0) == pytest.approx(1.15 * 550 / (1.7 * root) * 25)


def test_hooks_and_what_shortens_them() -> None:
    base = FY * (FC / 105.0 + 0.6) / (23.0 * math.sqrt(FC)) * 25.0**1.5
    assert rd.hook_length(25.0, FC, FY) == pytest.approx(1.6 * 1.25 * base)
    assert rd.hook_length(25.0, FC, FY, side_cover=65.0) == pytest.approx(1.6 * base)
    assert rd.hook_length(25.0, FC, FY, side_cover=65.0, spacing=150.0) == pytest.approx(base)
    new = FY / (4.15 * math.sqrt(FC)) * 25.0
    assert rd.hook_length(25.0, FC, FY, code="ACI 318-25") == pytest.approx(new)
    assert rd.hook_length(
        25.0, FC, FY, code="ACI 318-25", side_cover=70.0, tail_cover=50.0
    ) == pytest.approx(0.7 * new)
    assert rd.hook_length(25.0, FC, FY, special=True) == pytest.approx(
        FY * 25.0 / (5.4 * math.sqrt(FC))
    )
    assert rd.hook_length(10.0, 60.0, 280.0, special=True) == 150.0


@pytest.mark.parametrize("db", [16.0, 20.0, 25.0, 32.0])
@pytest.mark.parametrize("special", [False, True])
def test_the_drawings_round_up_the_same_lengths(db: float, special: bool) -> None:
    drawn = development("bar", db, FC, FY, special)
    assert 0.0 <= drawn.ld_bottom - rd.straight_length(db, FC, FY) < 50.0
    assert 0.0 <= drawn.ld_top - rd.straight_length(db, FC, FY, top=True) < 50.0
    hook = rd.hook_length(db, FC, FY, special=special, side_cover=65.0)
    assert 0.0 <= drawn.ldh - hook < 50.0


def test_bond_along_a_special_column() -> None:
    assert rd.bond_splitting_ratio(800.0, 2500.0, 25.0, 0.0) == pytest.approx(0.8)
    # Enough ties make up for a short column.
    assert rd.bond_splitting_ratio(1200.0, 2500.0, 25.0, 40.0) == pytest.approx(0.75)
    assert rd.inflection_room(200e6, 100e3, 540.0, 25.0) == pytest.approx(2540.0)
    assert rd.inflection_room(200e6, 0.0, 540.0, 25.0) == math.inf
