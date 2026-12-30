"""Composite steel and concrete: AISC 360 Chapter I beams, columns and walls, vibration and joists."""

from __future__ import annotations

import math
from typing import Any

from opensees_studio.services.verification.base import Case, Check
from opensees_studio.services.verification.sources import (
    AISC_341_22,
    AISC_360_22,
    AISC_DG11,
    AISC_EXAMPLES_16,
    FEMA_P2192_V1,
    READ,
    VULCRAFT,
    Citation,
)

_FT = 12.0  # in
_ROUNDED = 1e-2
"""The publications round their intermediate values to three figures."""


def _shape(name: str) -> Any:
    from opensees_studio.core.units import UnitSystem
    from opensees_studio.services.steel_design import shape_in_units

    return shape_in_units(name, UnitSystem.US_IN_KIP)


def _slab(orientation: str) -> Any:
    from opensees_studio.core.design.composite_beam import Slab, concrete_modulus

    return Slab(
        tc=4.5,
        fc=4.0,
        Ec=concrete_modulus(145.0, 4.0),
        orientation=orientation,  # type: ignore[arg-type]
        hr=3.0,
        wr=6.0,
        pitch=12.0,
    )


def _composite_beam() -> list[Check]:
    from opensees_studio.core.design.composite_beam import (
        Studs,
        lower_bound_inertia,
        plastic_moment,
        stud_strength,
    )

    shape, slab = _shape("W21X50"), _slab("perpendicular")
    one, two = (
        stud_strength(slab, Studs(diameter=0.75, Fu=65.0, height=4.5, per_rib=count, strong=False))[
            0
        ]
        for count in (1, 2)
    )
    plastic = plastic_moment(shape, 50.0, slab, 120.0, 386.0)
    inertia, _ = lower_bound_inertia(shape, 50.0, slab, 120.0, 386.0)
    return [
        Check("Stud strength Qn, one per rib", "kip", one, 17.2, _ROUNDED),
        Check("Stud strength Qn, two per rib", "kip", two, 14.6, _ROUNDED),
        Check("Compression block a", "in", plastic.a, 0.946, _ROUNDED),
        Check("φMn with ΣQn = 386 kip", "kip·ft", 0.9 * plastic.Mn / _FT, 769.0, _ROUNDED),
        Check("Lower bound inertia ILB", "in4", inertia, 2520.0, _ROUNDED),
    ]


def _composite_girder() -> list[Check]:
    from opensees_studio.core.design.composite_beam import (
        Studs,
        equivalent_inertia,
        lower_bound_inertia,
        plastic_moment,
        stud_strength,
        transformed_section,
    )

    shape, slab = _shape("W24X76"), _slab("parallel")
    plastic = plastic_moment(shape, 50.0, slab, 90.0, 560.0)
    stud, _ = stud_strength(slab, Studs(diameter=0.75, Fu=65.0, height=4.5))
    transformed = transformed_section(shape, slab, 90.0, 29000.0)
    lower, _ = lower_bound_inertia(shape, 50.0, slab, 90.0, 581.0)
    equivalent = equivalent_inertia(shape.Ix, transformed.Itr, 581.0 / (50.0 * shape.A))
    return [
        Check("Stud strength Qn", "kip", stud, 21.5, _ROUNDED),
        Check("Compression block a", "in", plastic.a, 1.83, _ROUNDED),
        Check("Mn at 50 % composite action", "kip·ft", plastic.Mn / _FT, 1420.0, _ROUNDED),
        Check("Transformed inertia Itr", "in4", transformed.Itr, 6790.0, _ROUNDED),
        Check("Lower bound inertia ILB", "in4", lower, 4730.0, _ROUNDED),
        Check("Equivalent inertia", "in4", equivalent, 5480.0, _ROUNDED),
    ]


def _vibration_checks(result: Any, printed: dict[str, float]) -> list[Check]:
    found = {
        "Beam inertia Ij": ("in4", result.beam.inertia),
        "Beam deflection": ("in", result.beam.deflection),
        "Beam frequency": ("Hz", result.beam.frequency),
        "Beam panel width": ("ft", result.beam.width / _FT),
        "Beam panel weight": ("lb", result.beam.weight),
        "Girder inertia Ig": ("in4", result.girder.inertia),
        "Girder deflection": ("in", result.girder.deflection),
        "Girder frequency": ("Hz", result.girder.frequency),
        "Girder panel width": ("ft", result.girder.width / _FT),
        "Girder panel weight": ("lb", result.girder.weight),
        "Floor frequency fn": ("Hz", result.fn),
        "Equivalent weight W": ("lb", result.weight),
        "Peak acceleration ap/g": ("-", result.acceleration),
    }
    return [
        Check(name, unit, value, printed[name], _ROUNDED) for name, (unit, value) in found.items()
    ]


def _office_bay() -> list[Check]:
    from opensees_studio.core.design.composite_beam import concrete_modulus
    from opensees_studio.core.design.floor_vibration import (
        FloorInput,
        FloorMember,
        FloorSlab,
        floor_vibration,
    )

    floor = FloorInput(
        FloorSlab(tc=3.25, hr=2.0, Ec=concrete_modulus(110.0, 4.0) * 1000.0, weight=41.0 / 144),
        FloorMember(
            span=35 * _FT,
            spacing=10 * _FT,
            area=10.3,
            inertia=510.0,
            depth=17.7,
            weight=35 / _FT,
            factor=1.5,
        ),
        FloorMember(
            span=30 * _FT, spacing=35 * _FT, area=14.7, inertia=984.0, depth=20.8, weight=50 / _FT
        ),
        es=29e6,
        live=11 / 144,
        superimposed=4 / 144,
        damping=0.03,
        floor_width=150 * _FT,
        floor_length=105 * _FT,
        g=386.0,
        po=65.0,
    )
    return _vibration_checks(
        floor_vibration(floor),
        {
            "Beam inertia Ij": 1840.0,
            "Beam deflection": 0.376,
            "Beam frequency": 5.77,
            "Beam panel width": 32.2,
            "Beam panel weight": 101_000.0,
            "Girder inertia Ig": 3280.0,
            "Girder deflection": 0.408,
            "Girder frequency": 5.54,
            "Girder panel width": 63.8,
            "Girder panel weight": 116_000.0,
            "Floor frequency fn": 3.99,
            "Equivalent weight W": 109_000.0,
            "Peak acceleration ap/g": 0.0049,
        },
    )


def _joist_bay() -> list[Check]:
    from opensees_studio.core.design.composite_beam import concrete_modulus
    from opensees_studio.core.design.floor_vibration import (
        FloorInput,
        FloorMember,
        FloorSlab,
        Joist,
        floor_vibration,
    )

    floor = FloorInput(
        FloorSlab(tc=3.5, hr=1.5, Ec=concrete_modulus(145.0, 3.0) * 1000.0, weight=53.4 / 144),
        FloorMember(
            span=30 * _FT,
            spacing=4 * _FT,
            area=1.91,
            inertia=0.0,
            depth=30.0,
            weight=17.6 / _FT,
            c_top=13.4,
            joist=Joist(i_chords=384.0, depth=30.0),
        ),
        FloorMember(
            span=20 * _FT,
            spacing=30 * _FT,
            area=16.2,
            inertia=1350.0,
            depth=23.6,
            weight=55 / _FT,
            seat=2.5,
        ),
        es=29e6,
        live=11 / 144,
        superimposed=4 / 144,
        damping=0.03,
        floor_width=60 * _FT,
        floor_length=90 * _FT,
        g=386.0,
        po=65.0,
        cg=1.6,
        girder_on_seats=True,
    )
    return _vibration_checks(
        floor_vibration(floor),
        {
            "Beam inertia Ij": 587.0,
            "Beam deflection": 0.312,
            "Beam frequency": 6.33,
            "Beam panel width": 31.2,
            "Beam panel weight": 68_100.0,
            "Girder inertia Ig": 2300.0,
            "Girder deflection": 0.121,
            "Girder frequency": 10.2,
            "Girder panel width": 37.7,
            "Girder panel weight": 56_300.0,
            "Floor frequency fn": 5.37,
            "Equivalent weight W": 65_700.0,
            "Peak acceleration ap/g": 0.00503,
        },
    )


def _joist_inertia() -> list[Check]:
    from opensees_studio.core.design.sji_joist import joist_inertia

    return [Check("Joist inertia IJ", "in4", joist_inertia(148.0, 40.0), 247.0, 5e-3)]


def _steel_50() -> Any:
    from opensees_studio.core.design.aisc360 import Steel

    return Steel(Fy=50.0, E=29000.0, G=11200.0)


def _filled_hss() -> list[Check]:
    from opensees_studio.core.design import composite_column as cc

    section = cc.column_section("CC1", _shape("HSS10X6X3/8"), _steel_50(), fc=5.0, wc_pcf=145.0)
    lc = 14.0 * _FT
    plastic = cc.member_strengths(section, "LRFD", length_x=lc, length_y=lc)
    h1 = cc.member_strengths(section, "LRFD", length_x=lc, length_y=lc, interaction="h1")
    demand = cc.ColumnDemand(-129.0, 120.0 * _FT, 0.0)
    return [
        Check("Area of concrete Ac", "in2", section.Ac, 49.2, _ROUNDED),
        Check("Zero-length strength Pno", "kip", cc.squash_strength(section)[0], 729.0, _ROUNDED),
        Check("Effective stiffness (EI)eff", "kip-in2", section.rigidity(False), 2.2e6, _ROUNDED),
        Check("φPn", "kip", plastic.compression.available, 368.0, _ROUNDED),
        Check("φMn", "kip-ft", plastic.major.available / _FT, 140.0, _ROUNDED),
        Check("Shear strength Vn", "kip", plastic.shear_major.nominal, 195.0, _ROUNDED),
        Check(
            "Interaction by the plastic curve",
            "-",
            cc.check_column(plastic, demand).ratios["Interaction"],
            0.948,
            _ROUNDED,
        ),
        Check(
            "Interaction by H1.1",
            "-",
            cc.check_column(h1, demand).ratios["Interaction"],
            1.11,
            _ROUNDED,
        ),
    ]


def _filled_box() -> list[Check]:
    from opensees_studio.core.design import composite_column as cc

    out: list[Check] = []
    lc = 30.0 * _FT
    for name, t, pno, pn, mn, ratio in (
        ("Noncompact wall", 0.5, 7910.0, 7140.0, 3230.0, 0.413),
        ("Slender wall", 0.25, 4820.0, 4400.0, 1350.0, 0.799),
    ):
        box = cc.plate_box("BOX", 30.0, 30.0, t)
        section = cc.column_section("BOX", box, _steel_50(), fc=7.0, wc_pcf=145.0)
        s = cc.member_strengths(section, "LRFD", length_x=lc, length_y=lc, interaction="h1")
        check = cc.check_column(s, cc.ColumnDemand(-1310.0, 552.0 * _FT, 0.0))
        out += [
            Check(f"{name}: Pno", "kip", cc.squash_strength(section)[0], pno, _ROUNDED),
            Check(f"{name}: Pn", "kip", s.compression.nominal, pn, _ROUNDED),
            Check(f"{name}: Mn", "kip-ft", s.major.nominal / _FT, mn, _ROUNDED),
            Check(
                f"{name}: Interaction by H1.1", "-", check.ratios["Interaction"], ratio, _ROUNDED
            ),
        ]
    return out


def _encased_shape() -> list[Check]:
    from opensees_studio.core.design import composite_column as cc
    from opensees_studio.core.design.composite_column_model import Encasement

    concrete = Encasement(
        h=24.0,
        b=24.0,
        bar_diameter=1.0,
        bar_centre=2.5,
        fyr=60.0,
        tie_diameter=0.375,
        tie_spacing=12.0,
        anchors=True,
    )
    section = cc.column_section(
        "SRC", _shape("W10X45"), _steel_50(), fc=5.0, wc_pcf=145.0, encasement=concrete
    )
    lc = 14.0 * _FT
    s = cc.member_strengths(section, "LRFD", length_x=lc, length_y=lc)
    check = cc.check_column(s, cc.ColumnDemand(-1170.0, 670.0 * _FT, 0.0))
    return [
        Check("Zero-length strength Pno", "kip", cc.squash_strength(section)[0], 3410.0, _ROUNDED),
        Check("Effective stiffness (EI)eff", "kip-in2", section.rigidity(False), 5.13e7, _ROUNDED),
        Check("φPn", "kip", s.compression.available, 2360.0, _ROUNDED),
        Check("φMn", "kip-ft", s.major.available / _FT, 673.0, _ROUNDED),
        Check("Shear strength Vn", "kip", s.shear_major.nominal, 106.0, _ROUNDED),
        Check(
            "Interaction by the plastic curve", "-", check.ratios["Interaction"], 0.996, _ROUNDED
        ),
    ]


def _transfer_filled() -> list[Check]:
    from opensees_studio.core.design import composite_column as cc
    from opensees_studio.core.design import load_transfer as lt
    from opensees_studio.core.design.composite_column_model import BearingPlates, LoadTransfer

    section = cc.column_section("CC1", _shape("HSS10X6X3/8"), _steel_50(), fc=5.0, wc_pcf=145.0)
    ring = BearingPlates(thickness=0.625, fy=50.0, projection=1.0)
    steel = LoadTransfer(mechanism="bearing", plates=ring)
    bearing = lt.check_transfer(section, steel, "LRFD", force=173.0)
    bond = lt.check_transfer(section, LoadTransfer(), "LRFD", force=173.0)
    concrete = lt.check_transfer(section, LoadTransfer(applied_to="concrete"), "LRFD", force=173.0)
    both = lt.allocation(section, "both", tension=False)
    return [
        Check("Transfer force, load on the steel", "kip", bearing.force, 49.7, _ROUNDED),
        Check("Transfer force, load on the concrete", "kip", concrete.force, 123.0, _ROUNDED),
        Check("Transfer share, load on both", "-", both.fraction, 0.102, _ROUNDED),
        Check("Bearing strength φRn", "kip", bearing.checks[0].capacity, 138.0, _ROUNDED),
        Check("Bearing plate thickness", "in", bearing.thickness_needed or 0.0, 0.512, _ROUNDED),
        Check("Bond strength φRn", "kip", bond.checks[0].capacity, 7.19, _ROUNDED),
    ]


def _transfer_encased() -> list[Check]:
    from opensees_studio.core.design import composite_column as cc
    from opensees_studio.core.design import load_transfer as lt
    from opensees_studio.core.design.composite_column_model import (
        BearingPlates,
        ColumnStuds,
        Encasement,
        LoadTransfer,
    )

    concrete = Encasement(
        h=24.0,
        b=24.0,
        bar_diameter=1.0,
        bar_centre=2.5,
        fyr=60.0,
        tie_diameter=0.375,
        tie_spacing=12.0,
    )
    section = cc.column_section(
        "SRC", _shape("W10X45"), _steel_50(), fc=5.0, wc_pcf=145.0, encasement=concrete
    )
    panels = BearingPlates(thickness=0.625, fy=50.0, clip=0.75, sets=2)
    studs = ColumnStuds(diameter=0.75, length=4.0, fu=65.0, gage=4.0, rows=5, spacing=10.0)
    plates = LoadTransfer(applied_to="concrete", mechanism="bearing", plates=panels)
    anchors = LoadTransfer(applied_to="concrete", mechanism="anchors", studs=studs)
    bearing = lt.check_transfer(section, plates, "LRFD", force=1560.0)
    shear = lt.check_transfer(section, anchors, "LRFD", force=1560.0)
    steel = lt.allocation(section, "steel", tension=False)
    return [
        Check("Transfer force, load on the steel", "kip", 1560.0 * steel.fraction, 1260.0, 5e-3),
        Check("Transfer force, load on the concrete", "kip", bearing.force, 304.0, _ROUNDED),
        Check("Bearing strength φRn", "kip", bearing.checks[0].capacity, 741.0, _ROUNDED),
        Check("Bearing plate thickness", "in", bearing.thickness_needed or 0.0, 0.622, _ROUNDED),
        Check("Studs needed", "-", float(shear.studs_needed or 0), 20.0, 1e-9),
    ]


def _transfer_stud() -> list[Check]:
    from opensees_studio.core.design import load_transfer as lt

    shear = lt.stud_shear(0.75, 65.0, "LRFD").available
    tension = lt.stud_tension(0.75, 65.0, "LRFD").available
    both = lt.stud_interaction(10.4 / shear, 15.6 / tension)
    return [
        Check("Stud shear strength φQnv", "kip", shear, 18.7, _ROUNDED),
        Check("Stud tensile strength φQnt", "kip", tension, 21.5, _ROUNDED),
        Check("Shear and tension interaction", "-", both, 0.962, _ROUNDED),
    ]


def _continuous_beam() -> list[Check]:
    from opensees_studio.core.design.composite_beam import (
        SlabBars,
        gravity_cb,
        negative_plastic_moment,
    )

    shape, slab = _shape("W21X50"), _slab("perpendicular")
    bars = SlabBars(area=3.0, Fy=60.0, depth=2.0)
    found = negative_plastic_moment(shape, 50.0, slab, bars, 180.0)
    # By hand: Pyc = 14.7 x 50 = 735; T = 180; steel in tension (735 - 180) / 2 = 277.5, the
    # flange 6.53 x 0.535 x 50 = 174.7 and 102.8 of a 0.391 in. web, 5.26 in.; d1 = 5.5,
    # d2 = (174.7 x 0.268 + 102.8 x 3.165) / 277.5 = 1.341, d3 = 10.4;
    # Mn = 180 x 6.841 + 735 x 9.059 = 7890 kip-in.
    return [
        Check("Steel in tension", "kip", 735.0 - found.steel_compression, 277.5, 2e-3),
        Check("Plastic neutral axis below the top of steel", "in", found.pna, 5.795, 2e-3),
        Check("Mn over the support", "kip·ft", found.Mn / _FT, 7890.0 / _FT, 2e-3),
        Check("Cb of the bottom flange", "-", gravity_cb(-100.0, 50.0, 200.0), 5.67, 2e-3),
    ]


def _seismic_encased() -> list[Check]:
    """The encased W10x45 of D-68 as a highly ductile column, against D1.4b by hand."""
    from opensees_studio.core.design import composite_column as cc
    from opensees_studio.core.design.composite_column_model import ColumnSeismic, Encasement
    from opensees_studio.core.design.composite_seismic import SeismicDemand, seismic_requirements

    concrete = Encasement(
        h=24.0, b=24.0, bar_diameter=1.0, bar_centre=2.5, fyr=60.0, tie_diameter=0.5,
        tie_spacing=6.0, anchors=True,
    )  # fmt: skip
    section = cc.column_section(
        "SRC", _shape("W10X45"), _steel_50(), fc=5.0, wc_pcf=145.0, encasement=concrete
    )
    lc = 14.0 * _FT
    s = cc.member_strengths(section, "LRFD", length_x=lc, length_y=lc)
    spec = ColumnSeismic(clear_height=lc, end_spacing=4.0, end_length=28.0, legs_h=3, legs_b=3)
    found = {
        q.name.split(" ")[0] + (" shear" if "shear" in q.name else ""): float(
            q.text.replace("≤", "≥").split("≥")[1]
        )
        for q in seismic_requirements(s, spec, SeismicDemand(1170.0), ry=1.1, method="LRFD")
        if "minor" not in q.name
    }
    # The core is 24 - 2 (2.5 - 0.5 - 0.25) = 20.5 in.; Pn is that of Example I.9, 2360 / 0.75.
    ash = 0.09 * 20.5 * 6.0 * (1.0 - 50.0 * 13.3 / (2360.0 / 0.75)) * 5.0 / 60.0
    # Hinges with 55, 6.5 and 75 ksi. The axis is in the concrete above the shape: all the
    # steel pulls, three bars push. 0.85 (6.5) (24 a - 3 (0.79)) = 731.5 + 2 (59.0).
    bar = 75.0 * math.pi / 4.0
    pull = 55.0 * 13.3
    a = ((pull + 2.0 * bar) / 5.525 + 3.0 * math.pi / 4.0) / 24.0
    push = 5.525 * (24.0 * a * (12.0 - a / 2.0) - 3.0 * math.pi / 4.0 * 9.5)
    moment = push + 6.0 * bar * 9.5
    return [
        Check("Hoop area Ash (D1-8)", "in²", found["D1-8"], ash, _ROUNDED),
        Check("Length of the end regions", "in", found["D1.4b.1(b)"], 28.0, _ROUNDED),
        Check("Largest hoop spacing", "in", found["D1.4b.2(b)(2)"], 6.0, _ROUNDED),
        Check(
            "Shear with hinges at both ends", "kip", found["D1.4b.2(e)(3) shear"],
            2.0 * moment / lc, _ROUNDED,
        ),
    ]  # fmt: skip


def _wall(**changes: Any) -> Any:
    """The L wall of FEMA P-2192-V1 chapter 5, or a variant of it, in kip and inches."""
    from opensees_studio.core.design.composite_wall import wall_section
    from opensees_studio.core.design.composite_wall_model import CompositeWall, WallTies

    ties = WallTies(
        diameter=0.75, fy=50.0, vertical=14.0, horizontal=14.0, base_vertical=12.0,
        base_horizontal=12.0,
    )  # fmt: skip
    values: dict[str, Any] = {
        "name": "W", "shape": "L", "length": 144.0, "thickness": 16.0, "plate": 0.5,
        "end_plate": 0.5, "flange": 144.0, "fy": 50.0, "fc": 6.0, "wc": 0.150 / 1728.0,
        "ties": ties, "system": "coupled",
    }  # fmt: skip
    return wall_section(CompositeWall(**{**values, **changes}), wc_pcf=150.0, inch=1.0, ksi=1.0)


def _coupled_walls() -> list[Check]:
    """The example has two L walls on each side, so its numbers are of a pair.

    Its expected strengths take Rc = 1.5 (AISC 341-16); the program takes the 1.3 of
    AISC 341-22 A3.2, so the case passes 1.5. Its compression strength is not compared:
    it takes the inertias of the strip about the other axis (144 and 2160 in.4 where
    b tsc³/12 gives 721 and 3375), which makes it 21 % lower than I2.3.
    """
    from opensees_studio.core.design.composite_wall import (
        CouplingHinge,
        beam_section,
        coupled_demand,
        cracked_rigidity,
        nominal_moment,
        shear_strength,
        tension,
        tie_alpha,
    )
    from opensees_studio.core.design.composite_wall_model import FilledCouplingBeam

    s = _wall()
    beam = beam_section(
        FilledCouplingBeam(
            name="B", h=24.0, b=16.0, tf=0.5, tw=0.375, fy=50.0, fc=6.0, wc=0.150 / 1728.0
        ),
        wc_pcf=150.0, inch=1.0, ksi=1.0,
    )  # fmt: skip
    hinges = [CouplingHinge(1583.0, 10.0, 835.0)] * 36
    pair = coupled_demand(
        hinges, overturning=217217.0, distance=27.0, share_tension=5.55 / (5.55 + 7.21)
    )
    pulled, pressed = 9219.0 / 2.0, -20644.0 / 2.0
    shear = shear_strength(304.0, 8100.0, s.steel, 4500.0, "LRFD").nominal
    return [
        Check("Steel area of the pair", "in²", 2.0 * s.As, 604.0, _ROUNDED),
        Check("(EI)eff of the pair", "kip·in²", 2.0 * s.rigidity(True), 6.17e10, _ROUNDED),
        Check("Tension strength Pn", "kip", 2.0 * tension(s, "LRFD").nominal, 30200.0, _ROUNDED),
        Check(
            "Mn of the walls in tension", "kip·in", 2.0 * nominal_moment(s, pulled), 1598236.0,
            _ROUNDED,
        ),
        Check(
            "Mn of the walls in compression", "kip·in",
            2.0 * nominal_moment(s, pressed, positive=False), 1761166.0, _ROUNDED,
        ),
        Check(
            "Cracked stiffness of the walls in tension", "kip·in²",
            2.0 * cracked_rigidity(s, pulled, positive=True), 5.55e10, 2e-2,
        ),
        Check(
            "Cracked stiffness of the walls in compression", "kip·in²",
            2.0 * cracked_rigidity(s, pressed, positive=False), 7.21e10, 2e-2,
        ),
        Check("Shear strength Vn of the walls", "kip", shear, 14787.0, _ROUNDED),
        Check("α of the ties", "—", tie_alpha(16.0, 0.5, 0.75), 10.07, _ROUNDED),
        Check("Mp of the coupling beam", "kip·ft", beam.plastic_moment() / _FT, 1407.0, _ROUNDED),
        Check(
            "Expected moment of the coupling beam", "kip·ft",
            beam.plastic_moment(ry=1.1, rc=1.5) / _FT, 1582.6, _ROUNDED,
        ),
        Check("Vn of the coupling beam", "kip", beam.shear_nominal(), 592.0, _ROUNDED),
        Check("Amplification of the overturning γ1", "—", pair.amplifier, 2.27, _ROUNDED),
        Check("Axial force of the mechanism Pw", "kip", pair.axial, 13673.0, _ROUNDED),
        Check("Moment left for the walls", "kip·ft", pair.moment, 125077.0, _ROUNDED),
    ]  # fmt: skip


def _straight_walls() -> list[Check]:
    """Straight walls 144 x 16 in. with 1/2 in. plates, by hand (no axial force)."""
    from opensees_studio.core.design.composite_wall import (
        compression,
        nominal_moment,
        shear_strength,
        tie_force,
    )

    fc, es, exact = 0.85 * 6.0, 29000.0, 1e-3
    s = _wall(shape="planar", flange=0.0, system="none")
    # Closure plates: 4 t c Fy + fc 15 (c - 1/2) = 2 t L Fy.
    c = (2 * 0.5 * 144 * 50 + fc * 15 * 0.5) / (4 * 0.5 * 50 + fc * 15)
    plates = 2 * 0.5 * 50 * (c * (72 - c / 2) + (144 - c) * (c / 2))
    ends = 2 * 15 * 0.5 * 50 * 71.75
    concrete = fc * 15 * (c - 0.5) * (72 - (c + 0.5) / 2)
    # Pressed between floors 204 in. apart, a strip one inch wide.
    ei = es * (16**3 - 15**3) / 12 + 0.35 * s.Ec * 15**3 / 12
    slender = (50.0 + fc * 15) / (math.pi**2 * ei / 204.0**2)
    pn = (50.0 * 159.0 + fc * 15 * 143) * 0.658**slender
    asw, ac = 144.0, 15.0 * 143.0
    ks, ec = 11200.0 * asw, s.Ec
    ksc = 0.7 * ec * ac * es * asw / (4 * es * asw + ec * ac)
    vn = (ks + ksc) / math.sqrt(3 * ks**2 + ksc**2) * asw * 50.0
    # Half-round ends (C-H7-2, with 0.85 f'c): the two halves are a ring of 16 in.
    r = _wall(shape="planar", flange=0.0, ends="half_round", system="uncoupled")
    b, ring, core = 128.0, math.pi * (8.0**2 - 7.5**2) / 2, math.pi * 7.5**2 / 2
    at_ring = 4 / (3 * math.pi) * (8.0**3 - 7.5**3) / (8.0**2 - 7.5**2)
    x = (2 * b * 0.5 * 50 - core * fc) / (4 * 0.5 * 50 + 15 * fc)
    half = 2 * ring * 50 * (b / 2 + at_ring) + core * fc * (b / 2 + 4 * 7.5 / (3 * math.pi))
    half += 2 * 0.5 * 50 * x * (b - x) + 15 * x * fc * (b - x) / 2
    treq = 2 * 0.25 * 50 + 0.5 * 50 * 16 / 4 * 6 / (18 * (16 / 12) ** 2 + 1)
    return [
        Check("Mn with closure plates", "kip·in", nominal_moment(s, 0.0), plates + ends + concrete,
              exact),
        Check("Pn between floors", "kip", compression(s, "LRFD", length=204.0).nominal, pn, exact),
        Check("Shear strength Vn", "kip", shear_strength(asw, ac, s.steel, ec, "LRFD").nominal, vn,
              exact),
        Check("Mn with half-round ends", "kip·in", nominal_moment(r, 0.0), half, exact),
        Check("Tension of a tie at the base", "kip", tie_force(r), treq, exact),
    ]  # fmt: skip


CASES: list[Case] = [
    Case(
        "D-29",
        "Composite beam with the deck across it",
        "Design, AISC 360-22",
        "Stud strength, flexural strength of the partially composite section and lower "
        "bound moment of inertia, as printed (three figures).",
        "W21x50, Fy = 50 ksi, 45 ft span at 10 ft; 4 1/2 in. of 4 ksi concrete over a 3 in. "
        "deck; 3/4 in. studs in the weak position.",
        _composite_beam,
        source=(Citation(AISC_EXAMPLES_16, item="Example I.1", page="I-10 to I-11", checked=READ),),
    ),
    Case(
        "D-30",
        "Composite girder with the deck along it",
        "Design, AISC 360-22",
        "The direct calculation of the example: Mn, Qn, Itr, ILB and the equivalent inertia.",
        "W24x76, Fy = 50 ksi, 30 ft span, effective width 90 in.; the slab of D-29; "
        "ΣQn = 560 kip for strength and 581 kip for deflection.",
        _composite_girder,
        source=(Citation(AISC_EXAMPLES_16, item="Example I.2", page="I-26 to I-34", checked=READ),),
    ),
    Case(
        "D-31",
        "Walking vibration of an office bay with hot-rolled beams",
        "Design, AISC Design Guide 11",
        "Every step the example prints, from the transformed inertias to ap/g.",
        "Exterior bay: W18x35 beams of 35 ft at 10 ft on a W21x50 girder of 30 ft, 5 1/4 in. "
        "of lightweight concrete, 3 % damping.",
        _office_bay,
        source=(Citation(AISC_DG11, item="Example 4.1", page="30 to 37", checked=READ),),
    ),
    Case(
        "D-32",
        "Walking vibration of an office bay with open web joists",
        "Design, AISC Design Guide 11",
        "Every step the example prints, with the joist shear reduction (3-9a) and the joist "
        "seats on the girder (3-11).",
        "Interior bay: 30K12 joists of 30 ft at 4 ft on a W24x55 girder of 20 ft, 5 in. of "
        "normal weight concrete, 3 % damping.",
        _joist_bay,
        source=(Citation(AISC_DG11, item="Example 4.2", page="37 to 45", checked=READ),),
    ),
    Case(
        "D-33",
        "Moment of inertia of a K-series joist",
        "Design, SJI",
        "IJ = 26.767 W (L - 0.33)³ 10⁻⁶ from the L/360 load of the load table.",
        "24K7 of 40 ft, with 148 lb/ft for L/360.",
        _joist_inertia,
        source=(
            Citation(
                VULCRAFT, item="Joist moment of inertia and deflection", page="21", checked=READ
            ),
        ),
    ),
    Case(
        "D-66",
        "Filled rectangular HSS under axial force and bending",
        "Design, AISC 360-22",
        "Strengths and interaction of the examples: the simplified plastic curve (Method 2) and "
        "the equations of H1.1 (Method 1).",
        "HSS10x6x3/8, Fy = 50 ksi, filled with 5 ksi concrete, Lc = 14 ft; Pu = 129 kip and "
        "Mu = 120 kip-ft about the major axis.",
        _filled_hss,
        source=(
            Citation(AISC_EXAMPLES_16, item="Example I.4", page="I-47 to I-51", checked=READ),
            Citation(AISC_EXAMPLES_16, item="Example I.6", page="I-54 to I-66", checked=READ),
        ),
    ),
    Case(
        "D-67",
        "Filled box columns with noncompact and slender walls",
        "Design, AISC 360-22",
        "The two boxes of the example, one with noncompact and one with slender walls, with "
        "the interaction of H1.1.",
        "30 x 30 in. boxes of 1/2 in. and 1/4 in. plates, Fy = 50 ksi, filled with 7 ksi "
        "concrete, Lc = 30 ft; Pu = 1310 kip and Mu = 552 kip-ft.",
        _filled_box,
        source=(Citation(AISC_EXAMPLES_16, item="Example I.7", page="I-67 to I-82", checked=READ),),
    ),
    Case(
        "D-68",
        "W-shape encased in reinforced concrete",
        "Design, AISC 360-22",
        "Strengths and interaction of the examples by the simplified plastic curve (Method 2).",
        "W10x45, Fy = 50 ksi, in 24 x 24 in. of 5 ksi concrete with 8 No. 8 bars of 60 ksi and "
        "No. 3 ties at 12 in., Lc = 14 ft; Pu = 1170 kip and Mu = 670 kip-ft.",
        _encased_shape,
        source=(
            Citation(AISC_EXAMPLES_16, item="Example I.9", page="I-97 to I-103", checked=READ),
            Citation(AISC_EXAMPLES_16, item="Example I.11", page="I-107 to I-122", checked=READ),
        ),
    ),
    Case(
        "D-69",
        "Load transfer in a filled HSS",
        "Design, AISC 360-22",
        "The force across the interface for a load on the steel, on the concrete or on both, "
        "and the bearing and bond mechanisms of the example.",
        "HSS10x6x3/8, Fy = 50 ksi, filled with 5 ksi concrete, Pu = 173 kip; a ring plate of "
        "50 ksi that projects 1 in. from the walls.",
        _transfer_filled,
        source=(Citation(AISC_EXAMPLES_16, item="Example I.3", page="I-36 to I-46", checked=READ),),
    ),
    Case(
        "D-70",
        "Load transfer in an encased W-shape",
        "Design, AISC 360-22",
        "The force across the interface, two sets of plates between the flanges and the studs "
        "of the example.",
        "W10x45, Fy = 50 ksi, in 24 x 24 in. of 5 ksi concrete with 8 No. 8 bars, Pu = 1560 kip; "
        "3/4 in. studs of 65 ksi, two on each flange.",
        _transfer_encased,
        source=(Citation(AISC_EXAMPLES_16, item="Example I.8", page="I-83 to I-96", checked=READ),),
    ),
    Case(
        "D-71",
        "Headed stud in shear and tension",
        "Design, AISC 360-22",
        "Strengths and interaction of one stud in a composite component (I8.3).",
        "3/4 in. stud of 65 ksi, 6 in. long; 10.4 kip of shear and 15.6 kip of tension.",
        _transfer_stud,
        source=(
            Citation(AISC_EXAMPLES_16, item="Example I.12", page="I-123 to I-126", checked=READ),
        ),
    ),
    Case(
        "D-72",
        "Composite beam over an interior support",
        "Design, AISC 360-22",
        "The plastic stress distribution of C-I3-13 worked by hand (the steps are in the "
        "source of the case), and the Cb the Commentary prints for its moment diagram.",
        "W21x50, Fy = 50 ksi, with the slab of D-29 and 3 in.² of 60 ksi bars 2 in. below its "
        "top; Cb for end moments of -100 and +200 kip-ft with +50 kip-ft at the middle.",
        _continuous_beam,
        source=(
            Citation(AISC_360_22, item="Commentary C-I3-13", page="16.1-439", checked=READ),
            Citation(
                AISC_360_22, item="Commentary C-F1-5 and C-F1.4", page="16.1-375", checked=READ
            ),
        ),
    ),
    Case(
        "D-75",
        "Encased column of a special moment frame",
        "Design, AISC 341-22",
        "The requirements of D1.4b.2 worked by hand: hoop area, end regions, spacing, and the "
        "shear of two hinges with the expected strengths.",
        "The column of D-68 with a clear height of 14 ft and No. 4 hoops of three legs, every "
        "4 in. at the ends and 6 in. between them; Pu = 1170 kip.",
        _seismic_encased,
        source=(Citation(AISC_341_22, item="D1.4b", page="9.1-24 to 9.1-27", checked=READ),),
    ),
    Case(
        "D-76",
        "Coupled composite plate shear walls",
        "Design, AISC 341-22",
        "The strengths and stiffnesses of the walls and of the coupling beams of the example, "
        "and the forces of the mechanism with every beam yielding (H8.3c), with the Rc = 1.5 it "
        "takes. Its compression strength is not compared: it uses the inertias of the strip "
        "about the other axis, on the safe side.",
        "A core of L walls with legs of 12 ft, 16 in. thick with 1/2 in. plates of 50 ksi and "
        "6 ksi concrete, in two pairs; coupling beams of 24 x 16 in. in 18 storeys.",
        _coupled_walls,
        source=(Citation(FEMA_P2192_V1, item="Chapter 5", page="193 to 210", checked=READ),),
    ),
    Case(
        "D-77",
        "Straight composite plate walls",
        "Design, AISC 341-22",
        "The plastic moment with closure plates and with half-round ends, the compression between "
        "floors, the shear and the tension of the ties, worked by hand (the steps are in the "
        "source of the case).",
        "Walls of 144 x 16 in. with 1/2 in. plates of 50 ksi and 6 ksi concrete, storeys of 17 ft, "
        "3/4 in. ties every 12 in. at the base.",
        _straight_walls,
        source=(
            Citation(AISC_360_22, item="I1.2a, I2.3 and I4.4"),
            Citation(AISC_341_22, item="H7.4 and H7.5", page="9.1-129 to 9.1-131", checked=READ),
        ),
    ),
]
