"""ACI 369.1-22 joints, walls, coupling beams and slab-column connections on pushovers."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import (
    ElasticBeamColumn,
    ElasticSection,
    Node,
    Project,
    ProjectMeta,
    PushoverCase,
    Steel02,
    UnitSystem,
)
from opensees_studio.core.design.nsp_model import ConcreteHingeSettings, NspSettings
from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
from opensees_studio.core.design.slab_model import SlabColumnSpec, SlabDesign
from opensees_studio.core.design.wall_model import CouplingBeam
from opensees_studio.core.target_spectrum import TargetSpectrum
from opensees_studio.services import concrete_components
from opensees_studio.services.nsp_component import JOINT_YIELDS, ComponentState, TargetState
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.persistence import load_project
from opensees_studio.services.verification.design_concrete_hinges import (
    LW,
    SPRING,
    STOREY,
    TW,
    WALL_INERTIA,
    B,
    H,
    hinged_wall_project,
    interior_joint_project,
)
from opensees_studio.services.verification.design_walls import special_wall_project

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def _push(project, patterns, node, target, steps=10, preload=(), dof=1):  # type: ignore[no-untyped-def]
    base = [n.id for n in project.nodes if n.restraint[0] and n.coords[2] == 0.0]
    case = PushoverCase(
        id=900,
        name="Push",
        pattern_ids=patterns,
        control_node=node,
        control_dof=dof,
        target_disp=target,
        step_size=target / steps,
        base_nodes=base,
        preload_case_ids=list(preload),
    )
    project.analyses.append(case)
    return case, OpenSeesRunner(project).run(case)


def _states(project, results, **choices) -> list[ComponentState]:  # type: ignore[no-untyped-def]
    state = TargetState(
        project,
        results,
        project.design or DesignSettings(),
        ConcreteHingeSettings(**choices),
        len(results.control_disp) - 1,
    )
    return concrete_components.component_states(state)


# ───────────────────────────── walls ─────────────────────────────
def test_the_hinge_at_the_base_of_a_wall() -> None:
    """The spring's rotation, less the elastic one of the storey above lp = 2.0 m."""
    project = hinged_wall_project()
    turn = 0.012
    _case, results = _push(project, [1, 2], 4, turn * 2 * STOREY)
    base, second = (s for s in _states(project, results))
    assert base.where.endswith("bottom") and base.kind == "Wall, flexure"
    assert base.axial_ratio == pytest.approx(1.0e6 / (LW * TW * 28e6), rel=1e-6)
    moment = SPRING * turn
    ei = 0.25 * 4700.0 * math.sqrt(28.0) * 1e6 * WALL_INERTIA
    # My is under M here, so it caps the curvature: My / EI over the metre left.
    my = base.limits.theta_y * ei / 2.0
    assert 0.0 < my < moment
    second_moment = moment / 2.0
    s = np.linspace(2.0, 3.0, 2001)
    rest = float(np.mean(np.minimum(my + (min(second_moment, my) - my) * s / 3.0, my))) / ei
    assert base.value == pytest.approx(turn - rest, rel=1e-3)
    # Nothing turns in the second storey but what M / My gives of θy.
    assert second.value is not None and second.value <= second.limits.theta_y * 1.0001
    # lw c / b² with the ends without ties: Table 7.4.1.1.1b.
    assert base.limits.table == "7.4.1.1.1b"


def test_a_wall_with_little_horizontal_steel() -> None:
    """φ8 at 200 in one 300 mm wall is 0.0017; φ6 gives 0.00094: force-controlled."""
    project = hinged_wall_project("φ6")
    _case, results = _push(project, [1, 2], 4, 0.05)
    states = _states(project, results)
    assert {s.kind for s in states} == {"Wall, light web steel"}
    assert all(s.limits.elastic and s.value is not None for s in states)
    # The strengths given are the expected ones: their lower bound is less.
    nominal = _states(project, results, nominal_strengths=True)
    worst, worst_nominal = (max(s.value or 0.0 for s in x) for x in (states, nominal))
    assert worst > worst_nominal > 0.0
    assert ">CP" in {s.state for s in states}


def test_a_short_wall_is_controlled_by_shear() -> None:
    """Half the height: the drift of each storey against Table 7.4.1.1.2."""
    project = hinged_wall_project("φ8")
    for node, z in ((3, 0.8), (4, 1.6)):
        project.nodes[node - 1].coords = (0.0, 0.0, z)
    turn = 0.006
    _case, results = _push(project, [1, 2], 4, turn * 1.6)
    states = _states(project, results)
    assert {s.kind for s in states} == {"Wall, shear"}
    for s in states:
        assert s.shear_ratio > 1.0
        assert s.value == pytest.approx(turn, rel=1e-3)
        assert (s.limits.table, s.state) == ("7.4.1.1.2", "LS")


def test_a_wall_of_shells_equals_the_one_of_frames() -> None:
    """SEAOC Vol. 3 Example 1: the same axial load, shear and limits either way."""
    found = []
    for project in (load_project(EXAMPLES / "seaoc_v3_e1_wall.osmodel"), special_wall_project()):
        height = max(n.coords[2] for n in project.nodes)
        top = min(
            (n for n in project.nodes if n.coords[2] == height),
            key=lambda n: abs(n.coords[0]) + abs(n.coords[1]),
        )
        earthquake = next(p.id for p in project.load_patterns if p.name == "EQ X")
        _case, results = _push(project, [earthquake], top.id, 0.01 * height, preload=[1])
        found.append(_states(project, results))
    frames, shells = found
    assert len(frames) == len(shells) == 8
    for a, b in zip(frames, shells, strict=True):
        assert a.axial_ratio == pytest.approx(b.axial_ratio, rel=1e-5)
        assert a.shear_ratio == pytest.approx(b.shear_ratio, rel=1e-2)
        assert (a.limits.io, a.limits.cp) == pytest.approx((b.limits.io, b.limits.cp), rel=1e-2)
        # A storey is one bar and two rows of shells: what is cut beyond lp differs.
        assert a.value == pytest.approx(b.value, rel=0.12)


# ───────────────────────────── coupling beams ─────────────────────────────
def _coupled(offset: float) -> Project:
    """A beam of 2 m clear on two walls that turn alike, its joints ``offset`` from their faces."""
    beam = CouplingBeam(
        name="CB",
        element_ids=[1],
        height=0.6,
        width=0.3,
        clear_length=2.0,
        fc=28e6,
        fy=420e6,
        cover=0.03,
        longitudinal_bar="φ20",
        longitudinal_bars=3,
        stirrup="φ10",
        stirrup_spacing=0.15,
    )
    length = 2.0 + 2.0 * offset
    return Project(
        meta=ProjectMeta(units=UnitSystem.SI_M_N),
        ndm=2,
        ndf=3,
        nodes=[Node(id=1, coords=(0.0, 0.0, 3.0)), Node(id=2, coords=(length, 0.0, 3.0))],
        sections=[ElasticSection(id=1, E=25e9, A=0.18, Iz=5.4e-3)],
        elements=[ElasticBeamColumn(id=1, nodes=(1, 2), section_id=1)],
        design=DesignSettings(concrete=ConcreteDesign(coupling_beams=[beam])),
    )


@pytest.mark.parametrize("offset", [0.0, 1.5])
def test_the_chord_of_a_coupling_beam(offset: float) -> None:
    """Both walls turn θ: the faces are ``2 offset θ`` apart in height, so the chord turns
    ``2 offset / ln`` the other way and the beam ``θ (1 + 2 offset / ln)``."""
    from opensees_studio.services.results import PushoverResults

    project = _coupled(offset)
    turn = 0.01
    disp = np.zeros((2, 3))
    disp[1, 2] = turn
    forces = np.zeros((2, 6))
    results = PushoverResults(
        case_id=1,
        case_name="Push",
        n_steps=1,
        control_node=1,
        control_dof=1,
        control_disp=np.array([0.0, 1.0]),
        base_shear=np.array([0.0, 1.0]),
        node_disp={1: disp, 2: disp},
        element_forces={1: forces},
    )
    (found,) = _states(project, results)
    steel, d = 3 * 314.159e-6, 0.6 - 0.03 - 0.010 - 0.010
    pull = steel * 420e6
    my = pull * (d - 0.5 * pull / (0.85 * 28e6 * 0.3))
    vs = 2 * 78.54e-6 * 420e6 * d / 0.15
    vc = 0.17 * math.sqrt(28.0) * 1e6 * 0.3 * d
    assert found.kind == "Coupling beam, flexure"
    assert found.shear_ratio == pytest.approx(my / (vc + vs), rel=1e-3)
    # No force on it, so no elastic part to take off.
    assert found.value == pytest.approx(turn * (1.0 + offset), rel=1e-9)
    ei = 0.05 * (2.0 / 0.6) * 4700.0 * math.sqrt(28.0) * 1e6 * 0.3 * 0.6**3 / 12.0
    assert found.limits.theta_y == pytest.approx(my * 2.0 / (6.0 * ei), rel=1e-3)
    # φ10 at 150 < d / 3, and Vs over 3/4 of 2 My / ln: conforming, under 3 √f'c.
    assert found.limits.cp == pytest.approx(0.05)


def test_the_coupled_wall_of_shells() -> None:
    project = load_project(EXAMPLES / "coupled_shell_wall.osmodel")
    top = max(project.nodes, key=lambda n: (n.coords[2], -n.coords[0])).id
    _case, results = _push(project, [3], top, 0.08, preload=[1])
    states = _states(project, results)
    beams = [s for s in states if s.label.startswith("S1")]
    assert len(beams) == 5 and len(states) == 15
    assert {s.limits.table for s in beams} == {"7.6.2a"}
    assert all(s.limits.cp == pytest.approx(0.05) for s in beams)  # diagonal bars
    # Pushed to +X, the far pier has more compression than at rest and the near one less.
    axial = {s.label: s.axial_ratio for s in states if s.where.startswith("Story1")}
    assert axial["P2"] > axial["P1"]


# ───────────────────────────── joints ─────────────────────────────
def test_the_shear_of_an_interior_joint_by_statics() -> None:
    project = interior_joint_project()
    _case, results = _push(project, [1], 3, 60.0, steps=60)
    (joint,) = _states(project, results)
    column = abs(float(results.base_shear[-1]))
    # Storey shear Vc over 3 m is in balance with Vb over the 4 m between inflection points.
    beam_shear = column * 3000.0 / 4000.0
    face = beam_shear * (2000.0 - H / 2.0)
    shear = 2.0 * face / (0.9 * 450.0) - column
    gamma = 13.0  # interior, no beams across, no hoops, hc = hb, no axial load
    strength = gamma * math.sqrt(28.0) / 12.0430 * B * H
    assert joint.kind == "Interior joint" and joint.axial_ratio == pytest.approx(0.0, abs=1e-6)
    assert joint.shear_ratio == pytest.approx(shear / strength, rel=1e-3)
    assert joint.shear_ratio < 1.0 and joint.state == "IO"
    # Hoops in the joint: 15 instead of 13, and the lines "C" of the table.
    (hooped,) = _states(project, results, joints_hooped=True)
    assert hooped.shear_ratio == pytest.approx(joint.shear_ratio * 13.0 / 15.0)
    assert (joint.limits.cp, hooped.limits.cp) == pytest.approx((0.02, 0.03))


def test_a_joint_past_its_strength_has_no_level() -> None:
    project = interior_joint_project()
    for material in project.materials:
        if isinstance(material, Steel02):
            material.Fy = 1000.0
    _case, results = _push(project, [1], 3, 120.0, steps=120)
    (joint,) = _states(project, results)
    assert joint.shear_ratio > 1.0
    assert joint.value is None and joint.state == JOINT_YIELDS
    row = concrete_components.component_rows([joint])[0]
    assert row[6] == "—" and row[-1] == JOINT_YIELDS


# ───────────────────────────── slab-column ─────────────────────────────
def _slab_columns(turn: float) -> tuple[Project, object]:
    """One 400 mm column under a slab, with the joint turned by ``turn`` about Y."""
    from opensees_studio.services.results import PushoverResults

    project = Project(
        meta=ProjectMeta(units=UnitSystem.SI_M_N),
        ndm=3,
        ndf=6,
        nodes=[
            Node(id=1, coords=(0.0, 0.0, 0.0), restraint=(True,) * 6),
            Node(id=2, coords=(0.0, 0.0, 3.0)),
        ],
        sections=[ElasticSection(id=1, E=25e9, A=0.16, Iz=2e-3, Iy=2e-3, G=1e10, J=3e-3)],
        elements=[ElasticBeamColumn(id=1, nodes=(1, 2), section_id=1)],
        design=DesignSettings(
            slabs=[
                SlabDesign(
                    name="L1",
                    elevation=3.0,
                    thickness=0.2,
                    cover=0.032,
                    bar_diameter=0.016,
                    fc=28e6,
                    fy=420e6,
                    columns=[SlabColumnSpec(node_id=2, c_x=0.4, c_y=0.4)],
                )
            ]
        ),
    )
    disp, forces = np.zeros((2, 6)), np.zeros((2, 12))
    disp[1, 4] = turn
    forces[:, 0], forces[:, 6] = 150e3, -150e3
    results = PushoverResults(
        case_id=1,
        case_name="Push",
        n_steps=1,
        control_node=2,
        control_dof=1,
        control_disp=np.array([0.0, 1.0]),
        base_shear=np.array([0.0, 1.0]),
        node_disp={2: disp},
        element_forces={1: forces},
    )
    return project, results


def test_a_slab_column_connection_by_hand() -> None:
    project, results = _slab_columns(0.03)
    (found,) = _states(project, results)
    d = 200.0 - 32.0 - 8.0
    vo = 0.33 * math.sqrt(28.0) * 4 * (400.0 + d) * d  # λs = 1 under 250 mm
    ratio = 150e3 / vo
    assert 0.2 < ratio < 0.4
    assert found.shear_ratio == pytest.approx(ratio, rel=1e-6)
    assert found.value == pytest.approx(0.02)
    assert found.where == "L1, X"
    assert found.limits.cp == pytest.approx(np.interp(ratio, [0.2, 0.4], [0.02, 0.01]))
    assert found.state == ">CP"
    (continuous,) = _states(project, results, slab_continuity_bars=True)
    assert continuous.limits.cp == pytest.approx(np.interp(ratio, [0.2, 0.4], [0.04, 0.03]))
    assert continuous.state == "LS"
    (nominal,) = _states(project, results, nominal_strengths=True)
    assert nominal.shear_ratio == pytest.approx(ratio / math.sqrt(1.5), rel=1e-6)


def test_a_connection_with_much_gravity_shear_is_force_controlled() -> None:
    project, results = _slab_columns(0.0)
    results.element_forces[1] *= 3.0  # type: ignore[attr-defined]
    (found,) = _states(project, results)
    assert found.shear_ratio > 0.6 and found.limits.elastic
    # No moment: the shear alone, over the lower-bound strength (f'c / 1.5).
    assert found.value == pytest.approx(found.shear_ratio * math.sqrt(1.5), rel=1e-6)


# ───────────────────────────── report ─────────────────────────────
def test_the_report_lists_them_in_both_languages() -> None:
    from opensees_studio.services.report import build_report
    from opensees_studio.services.report_i18n import translate_html

    project = hinged_wall_project()
    case, results = _push(project, [1, 2], 4, 0.06, steps=20)
    project.target_spectra.append(
        TargetSpectrum(id=1, name="BSE-2N", kind="asce7_16", sds=1.0, sd1=0.6)
    )
    project.design.nsp = NspSettings(  # type: ignore[union-attr]
        pushover_case_id=case.id, target_spectrum_id=1, ti=0.3, weight=2.0e6
    )
    report = build_report(project, {case.id: results})
    assert concrete_components.COMPONENT_TITLE in report
    assert "Total rotation over lp" in report
    spanish = translate_html(report, "es")
    assert "Nudos, muros y conexiones losa-columna de concreto en δt" in spanish
    for english in ("Total rotation over lp", "Wall, flexure", ", bottom<"):
        assert english in report
        assert english not in spanish


def test_a_project_without_the_options_saves_the_same() -> None:
    assert ConcreteHingeSettings().model_dump() == {}
    chosen = ConcreteHingeSettings(joints_hooped=True, slab_continuity_bars=True)
    assert chosen.model_dump() == {"joints_hooped": True, "slab_continuity_bars": True}
