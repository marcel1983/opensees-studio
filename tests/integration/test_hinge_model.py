"""Hinges of ACI 369.1-22 generated in the model: what OpenSees does with them."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import BeamWithHingesElement, Project
from opensees_studio.core.design.nsp_model import ConcreteHingeSettings, MemberHinge
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.services import concrete_hinges, hinge_model
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.persistence import load_project
from tests.integration.test_concrete_hinges import _cantilever

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def _with(project: Project, plan: hinge_model.HingePlan) -> Project:
    data = project.model_copy(deep=True)
    data.materials[:], data.sections[:] = plan.materials, plan.sections
    data.elements[:] = plan.elements
    return Project.model_validate_json(data.model_dump_json())  # the references hold


@pytest.mark.parametrize("axis", ["y", "z"])
@pytest.mark.parametrize("sense", [1.0, -1.0])
def test_a_generated_hinge_follows_its_curve(axis: str, sense: float) -> None:
    """Twice the steel on one side: peak 1.1 My of that sense at θp = a, then c My past b."""
    project = _cantilever(axis, sense)
    plan = hinge_model.plan_hinges(
        project, {1: np.zeros((1, 12))}, ConcreteHingeSettings(), hardening=1.1
    )
    model = _with(project, plan)
    model.analyses[0].target_disp = sense * 400.0
    results = OpenSeesRunner(model).run(model.analyses[0])
    assert abs(results.control_disp[-1]) == pytest.approx(400.0, rel=1e-6)
    slot = {"y": 5, "z": 4}[axis]
    moments = np.abs(results.element_forces[1][:, slot])
    states = concrete_hinges.hinge_states(
        model, results, DesignSettings(), ConcreteHingeSettings(), 60
    )
    base = next(s for s in states if s.end == "i")
    assert base.axis == axis
    peak = int(np.argmax(moments))
    assert moments[peak] == pytest.approx(1.1 * base.strength, rel=5e-3)
    at_peak = concrete_hinges.hinge_states(
        model, results, DesignSettings(), ConcreteHingeSettings(), peak
    )
    plastic = next(s for s in at_peak if s.end == "i").plastic_rotation
    assert plastic == pytest.approx(base.limits.a, abs=6e-4)
    row = next(r for r in plan.rows if r.end == "i" and r.axis == axis)
    assert row.positive is not None and row.negative is not None
    assert abs(row.positive.strength / row.negative.strength - 1.0) > 0.15
    residual = max(base.limits.c, 0.01) * base.strength
    assert moments[-1] == pytest.approx(residual, rel=1e-3)


def _example() -> tuple[Project, object]:
    project = load_project(EXAMPLES / "rc_frame_pushover.osmodel")
    push = next(c for c in project.analyses if c.type == "Pushover")
    return project, push


def test_the_rc_frame_with_hinges_runs_and_goes_back() -> None:
    project, push = _example()
    gravity = OpenSeesRunner(project).run(push)
    choices = ConcreteHingeSettings()
    plan = hinge_model.plan_hinges(project, gravity.element_forces, choices)
    assert plan.changed
    model = _with(project, plan)
    assert hinge_model.hinged_ids(model)
    after = next(c for c in model.analyses if c.id == push.id)
    results = OpenSeesRunner(model).run(after)
    # The gravity forces that gave the hinges are still there at the first step.
    for eid in hinge_model.hinged_ids(model):
        assert results.element_forces[eid][0, 0] == pytest.approx(
            gravity.element_forces[eid][0, 0], rel=0.05
        )
    assert concrete_hinges.hinge_states(model, results, DesignSettings(), choices, 5)
    # Again on the same model: nothing accumulates.
    again = hinge_model.plan_hinges(model, results.element_forces, choices)
    assert len(again.sections) == len(plan.sections)
    assert len(again.materials) == len(plan.materials)
    back = hinge_model.remove_hinges(model)
    assert [s.id for s in back.sections] == [s.id for s in project.sections]
    assert [m.id for m in back.materials] == [m.id for m in project.materials]
    assert not any(isinstance(e, BeamWithHingesElement) for e in back.elements)


def test_a_short_lap_lowers_the_strength_of_its_end_only() -> None:
    project = _cantilever("y", 1.0)
    forces = {1: np.zeros((1, 12))}
    choices = ConcreteHingeSettings(members=[MemberHinge(element_id=1, end_i="splice", length=300)])
    lap = hinge_model.plan_hinges(project, forces, choices).rows
    free = hinge_model.plan_hinges(project, forces, ConcreteHingeSettings()).rows
    pick = {(r.end, r.axis): r for r in lap}
    base = {(r.end, r.axis): r for r in free}
    weak, full = pick["i", "y"].positive, base["i", "y"].positive
    assert weak is not None and full is not None
    # ld by hand: fy = 420/1.25, f'c = 28/1.5, db of 500 mm² bars, Table 25.4.2.3.
    db = (4 * 500 / np.pi) ** 0.5
    required = (420 / 1.25) / (1.7 * (28 / 1.5) ** 0.5) * db
    ratio = (300 / required) ** (2 / 3)
    assert ratio < 1.0
    assert weak.strength / full.strength == pytest.approx(ratio, abs=0.05)
    assert "splices" in weak.limits.table
    assert pick["j", "y"].positive.strength == pytest.approx(  # type: ignore[union-attr]
        base["j", "y"].positive.strength  # type: ignore[union-attr]
    )
    assert "splices" not in pick["j", "y"].positive.limits.table  # type: ignore[union-attr]


def test_a_beam_cut_by_a_joint_or_in_pieces() -> None:
    """No hinge where nothing holds the joint, and none in a member with joints along it."""
    from opensees_studio.core import Node

    project = _cantilever("y", 1.0)
    project.nodes.append(Node(id=3, coords=(0.0, 0.0, 1000.0)))
    forces = {k: np.zeros((1, 12)) for k in (1, 2)}
    crossed = hinge_model.plan_hinges(project, forces, ConcreteHingeSettings())
    assert crossed.skipped == {"B1": hinge_model.CROSSED} and not crossed.changed
    column = project.elements[0]
    project.elements[:] = [
        column.model_copy(update={"nodes": (1, 3)}),
        column.model_copy(update={"id": 2, "nodes": (3, 2)}),
    ]
    rows = hinge_model.plan_hinges(project, forces, ConcreteHingeSettings()).rows
    stops = {(r.element_id, r.end) for r in rows if r.note == hinge_model.CONTINUES}
    assert stops == {(1, "j"), (2, "i")}


def test_the_mass_of_the_member_stays() -> None:
    from opensees_studio.core import ElasticBeamColumn, ElasticSection, ModalCase

    project = _cantilever("y", 1.0)
    project.sections.append(
        ElasticSection(
            id=2, name="C300x500 (elastic)", E=25e3, G=1e4, A=15e4, Iz=3.125e9, Iy=1.125e9, J=2.8e9
        )
    )
    project.elements[:] = [ElasticBeamColumn(id=1, nodes=(1, 2), section_id=2, rho=4e-4)]
    plan = hinge_model.plan_hinges(project, {1: np.zeros((1, 12))}, ConcreteHingeSettings())
    hinged = plan.elements[0]
    assert isinstance(hinged, BeamWithHingesElement) and hinged.rho == 4e-4
    modal = ModalCase(id=9, name="M", n_modes=2)
    model = _with(project, plan)
    back = _with(model, hinge_model.remove_hinges(model))
    periods = []
    for case_of in (model, back):
        case_of.analyses.append(modal)
        periods.append(OpenSeesRunner(case_of).run(modal).periods[0])
    # The same stiffness and mass, but for E of the section against 4700 √f'c.
    modulus = 4700.0 * 28.0**0.5
    assert periods[0] / periods[1] == pytest.approx((25e3 / modulus) ** 0.5, rel=1e-4)
