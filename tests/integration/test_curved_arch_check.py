"""The steel check of an arch no longer depends on how many pieces draw it."""

from __future__ import annotations

import math

import pytest

from opensees_studio.core import (
    ElasticBeamColumn,
    LinearTimeSeries,
    NodalLoad,
    Node,
    PlainLoadPattern,
    Project,
    ProjectMeta,
    StaticCase,
    UnitSystem,
)
from opensees_studio.core.aisc import get_shape, shape_to_elastic_section
from opensees_studio.core.design.settings import DesignSettings, SteelMemberDesign
from opensees_studio.services import steel_design
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.steel_design import MemberResult, steel_frame_check
from opensees_studio.services.verification.design_curved import arch_model

E = 200e9
SPAN, RISE, LOAD = 24.0, 6.0, 20e3


def _arch(pieces: int) -> Project:
    xs = [SPAN * k / pieces for k in range(pieces + 1)]
    ends = (0, pieces)
    return Project(
        meta=ProjectMeta(name="Arch", units=UnitSystem.SI_M_N),
        nodes=[
            Node(
                id=k + 1,
                coords=(x, 0.0, 4.0 * RISE * x * (SPAN - x) / SPAN**2),
                restraint=(True, True, True, True, False, True) if k in ends else (False,) * 6,
            )
            for k, x in enumerate(xs)
        ],
        sections=[
            shape_to_elastic_section(
                get_shape("W10X49"), elastic_modulus=E, shear_modulus=77e9, section_id=1, ndm=3
            )
        ],
        elements=[
            ElasticBeamColumn(id=k, nodes=(k, k + 1), section_id=1) for k in range(1, pieces + 1)
        ],
        time_series=[LinearTimeSeries(id=1, name="Ramp")],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                name="Uniform on plan",
                time_series_id=1,
                nodal_loads=[
                    NodalLoad(node_id=k, forces=(0, 0, -LOAD * SPAN / pieces, 0, 0, 0))
                    for k in range(2, pieces + 1)
                ],
            )
        ],
        analyses=[StaticCase(id=1, name="D", pattern_ids=[1])],
    )


def test_an_unbraced_arch_is_checked_with_its_developed_length() -> None:
    ratios = []
    for pieces in (12, 24):
        project = _arch(pieces)
        results = OpenSeesRunner(project).run(project.analyses[0])
        report = steel_frame_check(project, {1: results}, DesignSettings())
        worst = max(report.members, key=lambda m: m.ratios["Compression"])
        assert worst.unbraced == pytest.approx((worst.member_length,) * 3)
        ratios.append(worst.ratios["Compression"])
    # By hand, elastic buckling about the minor axis (E3-3) over the developed length:
    # Pr = w L²/8H √(1 + 16 (H/L)²) (Design Guide 33, Eq. 6-2) = 339 kN at the support, and
    # Ko of Eq. 6-6 at the angle of Eq. 6-8, 2 acos(1 - 8 / (4 + 4²)) = 106.3 degrees.
    developed = 0.5 * SPAN * (math.sqrt(2.0) + math.asinh(1.0))
    iy, j, cw = 93.4 * 0.0254**4, 1.39 * 0.0254**4, 2070 * 0.0254**6
    pr = LOAD * SPAN**2 / (8 * RISE) * math.sqrt(2.0)
    share = (2.0 * math.acos(0.6) / math.pi) ** 2
    co = (77e9 * j / E + cw * (math.pi / developed) ** 2) / iy
    ko = math.sqrt(1.0 + share / co) / (1.0 - share)
    pc = 0.9 * 0.877 * math.pi**2 * E * iy / (ko * developed) ** 2
    assert ratios[1] == pytest.approx(pr / pc, rel=0.05)
    assert ratios[0] == pytest.approx(ratios[1], rel=0.05)
    assert ratios[0] > 1.0


# ── Design Guide 33, Chapter 6 ─────────────────────────────────────────────


def _check(project: Project, settings: DesignSettings | None = None) -> dict[int, MemberResult]:
    results = OpenSeesRunner(project).run(project.analyses[0])
    report = steel_frame_check(project, {1: results}, settings or DesignSettings())
    return {m.element_id: m for m in report.members}


def _braced(project: Project) -> Project:
    """The arch held out of its plane at every joint."""
    for node in project.nodes:
        node.restraint = (*node.restraint[:1], True, *node.restraint[2:])
    return project


def test_the_arch_of_example_8_1() -> None:
    project = arch_model()
    found = _check(project, DesignSettings(code="AISC 360-16"))
    crown = found[18]
    assert crown.ratio == pytest.approx(0.886, rel=0.015)
    assert crown.check == "P-M interaction"
    # Table 8-2: 6,160 kip-in at the crown over 8,370; 182 kip at the supports over 783.
    assert crown.ratios["Major flexure"] == pytest.approx(6160 / 8370, rel=0.015)
    assert crown.ratios["Compression"] == pytest.approx(182 / 783, rel=0.015)
    # Away from the crown the axial ratio is still that of the whole arch.
    assert found[9].ratios["Compression"] == pytest.approx(182 / 783, rel=0.015)
    # The same arch by symmetry, though its local axes and inner side are read again.
    for k in range(1, 19):
        assert found[37 - k].ratio == pytest.approx(found[k].ratio, rel=1e-6)


def test_the_screen_and_the_station_loop_agree(monkeypatch: pytest.MonkeyPatch) -> None:
    project = arch_model()
    fast = _check(project)
    monkeypatch.setattr(steel_design, "screen", lambda *_: None)
    slow = _check(project)
    for k, member in fast.items():
        assert member.ratios == slow[k].ratios
        assert (member.ratio, member.station) == (slow[k].ratio, slow[k].station)


def test_a_reversed_element_and_turned_axes_keep_the_result() -> None:
    reference = _check(arch_model())
    project = arch_model()
    turned = arch_model()
    for k, element in enumerate(project.elements):
        if k % 2:
            element.nodes = element.nodes[::-1]
    for element in turned.elements:
        element.local_axis_angle = 180.0
    for other in (_check(project), _check(turned)):
        for k, member in reference.items():
            assert other[k].ratio == pytest.approx(member.ratio, rel=1e-6)


def test_a_2d_arch_is_checked_as_the_3d_one() -> None:
    three = arch_model()
    data = three.model_dump(mode="json")
    data.update(ndm=2, ndf=3)
    for node in data["nodes"]:
        node["restraint"] = [node["restraint"][0], False, node["restraint"][2], False, False, False]
    # In 2D the section bends about its local z axis.
    section = data["sections"][0]
    section["Iz"], section["Iy"] = section["Iy"], section["Iz"]
    two = Project.model_validate(data)
    # The braces out of the plane are not in a 2D model: their lengths are entered.
    lengths = [
        SteelMemberDesign(element_id=e.id, length_minor=173.4, length_ltb=173.4)
        for e in two.elements
    ]
    flat, solid = _check(two, DesignSettings(members=lengths)), _check(three)
    # Without the braces the segment is the whole arch, with its largest compression.
    assert flat[18].ratios["Compression"] == pytest.approx(182 / 726, rel=0.015)
    # Its Cbs is that of the whole arch too, lower than the 2.39 of the last span.
    assert 6160 / 8370 <= flat[18].ratios["Major flexure"] < 0.80
    assert flat[18].k_factors == pytest.approx(solid[18].k_factors, rel=2e-3)


def test_what_table_6_2_does_not_cover_keeps_the_k_entered() -> None:
    fixed, pinned = _braced(_arch(24)), _braced(_arch(24))
    for node in (fixed.nodes[0], fixed.nodes[-1]):
        node.restraint = (True,) * 6
    assert _check(fixed)[1].k_factors[0] == 0.40
    assert _check(pinned)[1].k_factors[0] == 0.50
    sliding = _braced(_arch(24))
    sliding.nodes[-1].restraint = (False, True, True, True, False, True)
    spread = _check(sliding)[1]
    assert spread.k_factors[0] == 1.0
    assert any("it can spread" in note for note in spread.notes)
    entered = DesignSettings(
        members=[SteelMemberDesign(element_id=e.id, k_major=0.7) for e in pinned.elements]
    )
    assert _check(pinned, entered)[1].k_factors[0] == 0.7


def test_a_shallow_stocky_arch_warns_of_snap_through() -> None:
    project = _braced(_arch(24))
    for node in project.nodes:
        node.coords = (node.coords[0] / 6, 0.0, node.coords[2] / 6 * 0.5)
    member = _check(project)[1]
    assert member.k_factors[0] == 1.0
    assert any("it can snap through" in note for note in member.notes)


@pytest.mark.parametrize("shape", ["HSS10X6X3_8", "Pipe10STD"])
def test_an_hss_or_pipe_arch(shape: str) -> None:
    project = _arch(24)
    project.sections[0] = shape_to_elastic_section(
        get_shape(shape), elastic_modulus=E, shear_modulus=77e9, section_id=1, ndm=3
    )
    free = _check(project)[1]
    held = _check(_braced(project))[1]
    assert held.k_factors[0] == 0.50
    assert free.k_factors[1] > held.k_factors[1] >= 1.0
    assert free.ratio > held.ratio
