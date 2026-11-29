"""Masonry → Simplified Check: the NTC-M 2023 simplified method (12.3.2.4)."""

from __future__ import annotations

import pytest

from opensees_studio.core.masonry import MasonryWall
from opensees_studio.core.masonry.simplified import (
    SimplifiedCheckError,
    SimplifiedCheckSettings,
    fae,
    simplified_check,
)
from opensees_studio.core.masonry.simplified_report import simplified_report
from opensees_studio.core.units import UnitSystem

KN = 1000.0  # newtons


def _box(width: float = 8.0, depth: float = 6.0, height: float = 2.5) -> list[MasonryWall]:
    """Four 15 cm walls around a ``width`` × ``depth`` m plan (SI m, N)."""
    corners = [(0.0, 0.0), (width, 0.0), (width, depth), (0.0, depth)]
    return [
        MasonryWall(
            id=i + 1,
            start=corners[i],
            end=corners[(i + 1) % 4],
            height=height,
            thickness=0.15,
        )
        for i in range(4)
    ]


def test_fae_follows_the_aspect_of_the_wall() -> None:
    assert fae(3.0, 2.5) == 1.0
    assert fae(1.0, 2.5) == pytest.approx((1.33 / 2.5) ** 2)
    assert fae(1.0, 0.0) == 1.0


def test_a_box_by_hand() -> None:
    settings = SimplifiedCheckSettings(coefficient=0.3)
    result = simplified_check(_box(), settings)
    (storey,) = result.storeys
    # W: slab 4.7 kPa × 48 m², plus half of 28 m × 0.15 m × 2.5 m × 18 kN/m³.
    walls = 18.0 * 0.15 * 28.0 * 2.5
    weight = (4.7 * 48.0 + 0.5 * walls) * KN
    assert result.total_weight == pytest.approx(weight)
    assert result.base_shear == pytest.approx(0.3 * weight)
    shear = 1.1 * 0.3 * weight
    assert storey.shear == pytest.approx(shear)
    x = storey.in_direction(0)
    assert sorted(w.wall_id for w in x) == [1, 3]
    wall = x[0]
    at = 0.15 * 8.0
    assert (wall.at, wall.fae, wall.ae) == pytest.approx((at, 1.0, at))
    # Mid-height load: the whole floor weight shared by length.
    p = weight * 8.0 / 28.0
    assert wall.p == pytest.approx(p)
    vmr = min(0.7 * (0.5 * 0.2e6 * at + 0.3 * p), 1.5 * 0.7 * 0.2e6 * at)
    assert wall.capacity == pytest.approx(vmr)
    assert wall.demand == pytest.approx(shear / 2)
    assert storey.ratio(0) == pytest.approx(shear / (2 * vmr))
    assert result.passes and result.method_applies


def test_the_units_of_the_project_do_not_change_the_ratios() -> None:
    settings = SimplifiedCheckSettings(coefficient=0.3)
    si = simplified_check(_box(), settings)
    mm = [
        w.model_copy(
            update={
                "start": (w.start[0] * 1000, w.start[1] * 1000),
                "end": (w.end[0] * 1000, w.end[1] * 1000),
                "height": w.height * 1000,
                "thickness": w.thickness * 1000,
            }
        )
        for w in _box()
    ]
    other = simplified_check(mm, settings, UnitSystem.SI_MM_N)
    assert other.storeys[0].ratio(0) == pytest.approx(si.storeys[0].ratio(0))
    assert other.total_weight == pytest.approx(si.total_weight)


def test_the_seismic_code_gives_the_coefficient() -> None:
    result = simplified_check(_box(), SimplifiedCheckSettings())
    assert result.coefficient > 0.0
    assert result.base_shear == pytest.approx(sum(s.force for s in result.storeys))


def test_conditions_of_the_method() -> None:
    result = simplified_check(_box(30.0, 10.0), SimplifiedCheckSettings(coefficient=0.3))
    status = {c.key: c.status for c in result.conditions}
    assert status["area"] == "fails"  # 300 m² > 250 m²
    assert status["plan_ratio"] == "fails"  # 3 > 2
    assert status["rooms"] == "confirm"
    assert not result.method_applies
    flexible = simplified_check(
        _box(), SimplifiedCheckSettings(coefficient=0.3, rigid_floors=False)
    )
    assert "flexible" in {c.key for c in flexible.conditions}
    assert not flexible.method_applies


def test_a_wall_along_one_direction_only_fails() -> None:
    walls = [w for w in _box() if w.id in (1, 3)]
    result = simplified_check(walls, SimplifiedCheckSettings(coefficient=0.3))
    assert any(c.key == "walls" and c.status == "fails" for c in result.conditions)


def test_no_walls_is_an_error() -> None:
    with pytest.raises(SimplifiedCheckError):
        simplified_check([], SimplifiedCheckSettings())


def test_settings_save_nothing_when_default() -> None:
    assert SimplifiedCheckSettings().model_dump() == {}
    assert SimplifiedCheckSettings(vm_mpa=0.3).model_dump() == {"vm_mpa": 0.3}


@pytest.mark.parametrize(("language", "title"), [("en", "Quick check"), ("es", "Revisión rápida")])
def test_the_report_in_both_languages(language: str, title: str) -> None:
    settings = SimplifiedCheckSettings(coefficient=0.3)
    text = simplified_report(simplified_check(_box(), settings), settings, language=language)
    assert text.startswith(f"# {title}")
    assert "12.4.3.2.1" in text
    assert "Wall 1" in text
    if language == "es":
        assert "Cumple" in text and "Met" not in text
