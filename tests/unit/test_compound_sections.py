"""Boxes of plates, cover-plated shapes and pairs of rolled shapes (AISC 360)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from opensees_studio.core import UnitSystem
from opensees_studio.core.design.aisc341 import member_limits
from opensees_studio.core.design.aisc360 import Steel
from opensees_studio.core.design.compound import BoxShape, CoveredShape, PairShape
from opensees_studio.core.design.compound_model import CoverPlatedShape, DoubleSection, PlateBox
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.services.compound_sections import (
    analysis_section,
    default_section,
    shape_choices,
)
from opensees_studio.services.design_i18n import translate_design
from opensees_studio.services.steel_design import compound_shape, shape_family, shape_in_units

STEEL = Steel(Fy=50.0, E=29000.0, G=11200.0)
IN = UnitSystem.US_IN_KIP


def _pair(**changes: object) -> PairShape:
    data: dict[str, object] = {"name": "P", "shape": "C10X20", "connector_spacing": 24.0}
    shape = compound_shape(DoubleSection(**(data | changes)), IN)  # type: ignore[arg-type]
    assert isinstance(shape, PairShape)
    return shape


def test_the_box_is_symmetric_in_its_two_axes() -> None:
    box = BoxShape("B", d=20.0, b=14.0, tf=0.75, tw=0.5)
    turned = BoxShape("T", d=14.0, b=20.0, tf=0.5, tw=0.75)
    assert pytest.approx(turned.A + 0.0, rel=0.03) == box.A
    assert pytest.approx(turned.J) == box.J
    square = BoxShape("S", d=16.0, b=16.0, tf=0.75, tw=0.75)
    assert square.Ix == pytest.approx(square.Iy) and square.Zx == pytest.approx(square.Zy)


def test_a_box_goes_from_its_plastic_moment_to_an_effective_section() -> None:
    values = [
        BoxShape("B", d=24.0, b=24.0, tf=t, tw=0.75).flexure_major(STEEL, "LRFD", unbraced=0.0)
        for t in (1.0, 0.75, 0.4)
    ]
    assert [v.equation.split()[0] for v in values] == ["F7-1", "F7-2", "F7-3"]
    slender = BoxShape("B", d=60.0, b=20.0, tf=1.0, tw=0.375)
    found = slender.flexure_major(STEEL, "LRFD", unbraced=0.0)
    assert found.equation.startswith("F7-7")
    assert found.nominal < STEEL.Fy * 2.0 * slender.Ix / slender.d


def test_the_effective_flange_is_the_section_without_the_lost_strip() -> None:
    box = BoxShape("B", d=24.0, b=24.0, tf=0.4, tw=0.75)
    root = math.sqrt(29000.0 / 50.0)
    lam = 22.5 / 0.4
    lost = (22.5 - 1.92 * 0.4 * root * (1.0 - 0.34 / lam * root)) * 0.4
    # Plate by plate: what is left of the top flange, the bottom flange and the webs.
    plates = [(9.6 - lost, 23.8, 0.4), (9.6, 0.2, 0.4), (2 * 23.2 * 0.75, 12.0, 23.2)]
    area = sum(a for a, _, _ in plates)
    centre = sum(a * z for a, z, _ in plates) / area
    inertia = sum(a * (t**2 / 12.0 + (z - centre) ** 2) for a, z, t in plates)
    found = box.flexure_major(STEEL, "LRFD", unbraced=0.0)
    assert found.nominal == pytest.approx(50.0 * inertia / (24.0 - centre), rel=1e-9)


def test_a_box_too_slender_for_f7_says_so() -> None:
    box = BoxShape("B", d=60.0, b=40.0, tf=0.5, tw=0.3)
    found = box.flexure_major(STEEL, "LRFD", unbraced=0.0)
    assert any("outside F7" in note for note in found.notes)


def test_cover_plates_add_to_the_rolled_shape() -> None:
    spec = CoverPlatedShape(name="C", shape="W14X90", plate_width=12.0, plate_thickness=1e-9)
    bare = shape_in_units("W14X90", IN)
    thin = compound_shape(spec, IN)
    assert isinstance(thin, CoveredShape)
    assert thin.Ix == pytest.approx(bare.Ix, rel=1e-6) and thin.Zx == pytest.approx(bare.Zx)
    thick = compound_shape(spec.model_copy(update={"plate_thickness": 1.0}), IN)
    a = thick.flexure_major(STEEL, "LRFD", unbraced=240.0).nominal
    assert a > bare.flexure_major(STEEL, "LRFD", unbraced=240.0).nominal
    wide = compound_shape(spec.model_copy(update={"plate_width": 14.0, "plate_thickness": 0.2}), IN)
    assert "cover plate" in wide.flexure_major(STEEL, "LRFD", unbraced=0.0).equation


def test_the_modified_slenderness_follows_the_connectors() -> None:
    assert _pair().modified_slenderness(80.0) == (80.0, "E6-2a")
    far = _pair(connector_spacing=40.0)
    ratio = 40.0 / far.ri
    assert far.modified_slenderness(80.0)[0] == pytest.approx(math.hypot(80.0, 0.75 * ratio))
    toes = _pair(connector_spacing=40.0, facing="toes")
    assert toes.modified_slenderness(80.0)[0] == pytest.approx(math.hypot(80.0, 0.86 * ratio))
    snug = _pair(connectors="snug")
    assert snug.modified_slenderness(80.0)[1] == "E6-1"


def test_two_channels_toe_to_toe_are_stiffer_about_y_than_back_to_back() -> None:
    backs, toes = _pair(gap=2.0), _pair(gap=2.0, facing="toes")
    assert toes.Iy > backs.Iy
    # The shear centre of a channel is behind its web: outside the pair toe to toe.
    assert toes.shear_centre > toes.e and backs.shear_centre < backs.e


def test_the_pair_of_hss_and_of_w_shapes() -> None:
    hss = _pair(shape="HSS8X4X1/4", connector_spacing=12.0)
    assert hss.e == pytest.approx(2.0) and hss.half_width == pytest.approx(4.0)
    assert shape_family(hss) == "HSS"
    assert shape_family(_pair(shape="W12X50", connector_spacing=60.0)) == "W"
    with pytest.raises(ValueError, match="takes channels"):
        _pair(shape="L4X4X1/4")


def test_battens_carry_the_panel_shear() -> None:
    weak = _pair(facing="toes", gap=8.0, batten_length=1.5, batten_thickness=0.1)
    found = weak.shear_minor(STEEL, "LRFD", length=240.0)
    assert found.equation.startswith("batten")
    # V a / (2e) over two plates, bent at the lines of welds 8 in. apart; 2 % of Pc taken off.
    mp = 50.0 * 0.1 * 1.5**2 / 4.0
    shear = 0.9 * 2.0 * mp / 8.0 * 4.0 * weak.e / 24.0 - 0.02 * 0.9 * 50.0 * weak.A
    assert found.available == pytest.approx(max(shear, 0.0))
    assert any("shorter" in note for note in found.notes)
    assert any("thinner" in note for note in found.notes)
    bare = _pair(facing="toes", gap=8.0).shear_minor(STEEL, "LRFD", length=240.0)
    assert any("not given" in note for note in bare.notes)


def test_far_connectors_are_reported_and_weaken_the_pair() -> None:
    near, far = _pair(gap=6.0, facing="toes"), _pair(gap=6.0, facing="toes", connector_spacing=90)
    a = near.compression(STEEL, "LRFD", length_x=200.0, length_y=200.0)
    b = far.compression(STEEL, "LRFD", length_x=200.0, length_y=200.0)
    assert b.nominal < a.nominal
    assert any("exceeds 3/4" in note for note in b.notes)
    assert (
        far.flexure_minor(STEEL, "LRFD", unbraced=0.0).nominal
        < near.flexure_minor(STEEL, "LRFD", unbraced=0.0).nominal
    )


@pytest.mark.parametrize("kind", ["box", "cover_plated", "double"])
@pytest.mark.parametrize("ndm", [2, 3])
def test_the_analysis_section_has_the_properties_of_the_check(kind: str, ndm: int) -> None:
    spec = default_section(kind, "X", UnitSystem.SI_M_KN)
    shape = compound_shape(spec, UnitSystem.SI_M_KN)
    section = analysis_section(spec, UnitSystem.SI_M_KN, section_id=3, ndm=ndm)
    assert pytest.approx(shape.A) == section.A
    assert (section.Iz if ndm == 2 else section.Iy) == pytest.approx(shape.Ix)
    # The same section in inches: an area in in² is 0.0254² m².
    inches = compound_shape(default_section(kind, "X", IN), IN)
    assert pytest.approx(inches.A * 0.0254**2) == shape.A


def test_every_choice_of_the_dialog_can_be_used() -> None:
    for kind in ("cover_plated", "double"):
        for name in shape_choices(kind)[::7]:
            spec = default_section(kind, "X", IN).model_copy(update={"shape": name})
            shape = compound_shape(spec, IN)
            assert shape.compression(STEEL, "ASD", length_x=100.0, length_y=100.0).available > 0.0


@pytest.mark.parametrize(
    "bad",
    [
        lambda: PlateBox(name="B", d=1.0, b=10.0, tf=0.5, tw=0.1),
        lambda: DoubleSection(name="P", shape="C10X20", connector_spacing=9.0, batten_length=3.0),
        lambda: DoubleSection(
            name="P",
            shape="C10X20",
            connector_spacing=9.0,
            batten_length=3.0,
            batten_thickness=0.3,
        ),
    ],
)
def test_impossible_sections_are_refused(bad) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValidationError):
        bad()


def test_the_settings_keep_every_kind_and_stay_out_of_old_files() -> None:
    assert "compound_sections" not in DesignSettings().model_dump()
    specs = [default_section(k, k, IN) for k in ("box", "cover_plated", "double")]
    settings = DesignSettings(compound_sections=specs)
    again = DesignSettings.model_validate_json(settings.model_dump_json())
    assert again == settings
    assert set(again.built_up_by_name()) == {"BOX", "COVER_PLATED", "DOUBLE"}


def test_the_seismic_limits_see_the_plates() -> None:
    names = [
        [
            item.element
            for item in member_limits(
                compound_shape(default_section(k, "X", IN), IN),
                role="column",
                system="SMF",
                e=29000.0,
                ry=1.1,
                fy=50.0,
                ca_value=0.1,
            )
        ]
        for k in ("box", "cover_plated", "double")
    ]
    assert names == [["Flange plate", "Web plate"], ["Flange", "Web"], ["Flange", "Web"]]


def test_the_notes_and_equations_have_their_spanish() -> None:
    pair = _pair(
        facing="toes", gap=8.0, connector_spacing=60.0, batten_length=1.5, batten_thickness=0.1
    )
    texts = {
        *pair.compression(STEEL, "LRFD", length_x=99.0, length_y=99.0).notes,
        *pair.shear_minor(STEEL, "LRFD", length=99.0).notes,
        *pair.flexure_minor(STEEL, "LRFD", unbraced=0.0).notes,
    }
    assert len(texts) >= 5
    for text in texts:
        assert translate_design(text, "es") != text
        assert " the " not in translate_design(text, "es")
