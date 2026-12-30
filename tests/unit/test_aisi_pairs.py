"""Two cold-formed channels as one member: box and back to back (AISI S100-16)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from opensees_studio.core.design.aisc360 import Steel
from opensees_studio.core.design.aisi_s100 import (
    cold_formed_member,
    compression,
    flexure_major,
    flexure_minor,
    shear_major,
    shear_minor,
)
from opensees_studio.core.sections.cold_formed import ColdFormedShape
from opensees_studio.services.design_i18n import translate_design

E = 29500.0
STEEL = Steel(Fy=55.0, E=E, G=11300.0, Fu=70.0)
ONE = ColdFormedShape(profile="CS", d=8.0, bf=2.5, t=0.07, r=0.1875, lip=0.773)


def _pair(assembly: str, spacing: float = 0.0, shape: ColdFormedShape = ONE) -> ColdFormedShape:
    return shape.model_copy(update={"assembly": assembly, "connector_spacing": spacing})


@pytest.mark.parametrize("assembly", ["box", "back_to_back"])
def test_a_braced_pair_is_twice_its_channel(assembly: str) -> None:
    one, two = cold_formed_member(ONE, E), cold_formed_member(_pair(assembly), E)
    assert two.paired and not one.paired
    a = compression(one, STEEL, "LRFD", length_x=0.0, length_y=0.0).nominal
    b = compression(two, STEEL, "LRFD", length_x=0.0, length_y=0.0).nominal
    assert b == pytest.approx(2.0 * a)
    c = flexure_major(one, STEEL, "LRFD", unbraced=0.0).nominal
    d = flexure_major(two, STEEL, "LRFD", unbraced=0.0).nominal
    assert d == pytest.approx(2.0 * c, rel=1e-6)
    for shear in (shear_major, shear_minor):
        assert shear(two, STEEL, "ASD").nominal == pytest.approx(
            2.0 * shear(one, STEEL, "ASD").nominal
        )


def test_the_fasteners_modify_the_slenderness_about_y() -> None:
    values = {}
    for spacing in (0.0, 12.0, 60.0):
        member = cold_formed_member(_pair("back_to_back", spacing), E)
        found = compression(member, STEEL, "LRFD", length_x=120.0, length_y=120.0)
        values[spacing] = found
        fcre = next(s.value for s in found.steps if s.label.startswith("E2 global buckling st"))
        ri = math.sqrt(cold_formed_member(ONE, E).Iy / cold_formed_member(ONE, E).A)
        slender = math.hypot(120.0 / member.ry, spacing / ri)
        assert fcre == pytest.approx(math.pi**2 * E / slender**2)
    assert values[60.0].nominal < values[12.0].nominal < values[0.0].nominal
    assert any("not given" in n for n in values[0.0].notes)
    assert any("exceeds half" in n for n in values[60.0].notes)
    assert not any("exceeds half" in n for n in values[12.0].notes)
    for found in values.values():
        for note in found.notes:
            assert translate_design(note, "es") != note


def test_a_box_hardly_buckles_laterally_and_a_back_to_back_pair_does() -> None:
    box, back = (cold_formed_member(_pair(a), E) for a in ("box", "back_to_back"))
    assert flexure_major(box, STEEL, "LRFD", unbraced=240.0).nominal == pytest.approx(
        flexure_major(box, STEEL, "LRFD", unbraced=0.0).nominal
    )
    long = flexure_major(back, STEEL, "LRFD", unbraced=240.0).nominal
    assert long < 0.6 * flexure_major(back, STEEL, "LRFD", unbraced=0.0).nominal


def test_the_minor_flexure_has_one_sense() -> None:
    member = cold_formed_member(_pair("box"), E)
    found = flexure_minor(member, STEEL, "LRFD", unbraced=120.0)
    assert not any("two senses" in note for note in found.notes)
    assert 0.0 < found.nominal <= STEEL.Fy * member.Sy


def test_a_box_wider_than_deep_can_be_checked() -> None:
    wide = ColdFormedShape(profile="CS", d=4.0, bf=3.5, t=0.07, r=0.1875, lip=0.773)
    member = cold_formed_member(_pair("box", 12.0, wide), E)
    assert member.Iy > member.Ix
    assert flexure_minor(member, STEEL, "LRFD", unbraced=120.0).nominal > 0.0
    assert flexure_major(member, STEEL, "LRFD", unbraced=1e6).nominal == pytest.approx(
        flexure_major(member, STEEL, "LRFD", unbraced=0.0).nominal
    )


def test_the_spacing_is_saved_only_when_given_and_only_for_a_pair() -> None:
    assert "connector_spacing" not in _pair("box").model_dump()
    assert _pair("box", 9.0).model_dump()["connector_spacing"] == 9.0
    assert _pair("box", 9.0).single == ONE
    with pytest.raises(ValidationError):
        ColdFormedShape(**{**ONE.model_dump(), "connector_spacing": 9.0})
