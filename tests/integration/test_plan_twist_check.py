"""The twist in service of a steel beam curved in plan (AISC Design Guide 33, 7.7)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from opensees_studio.core.combinations import CombinationTerm, LoadCombination
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.core.units import UnitSystem
from opensees_studio.services import plan_twist
from opensees_studio.services.calc_memory import build_member_memory
from opensees_studio.services.design_i18n import translate_design
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.plan_twist import TwistReport, TwistRow
from opensees_studio.services.steel_design import (
    DesignReport,
    ishape_in_units,
    steel_frame_check,
)
from opensees_studio.services.verification.design_curved import (
    curved_beam_twist,
    service_twist_model,
)

W21X83 = ishape_in_units("W21X83", UnitSystem.US_IN_KIP)
GJ, ECW, EI = 11200.0 * W21X83.J, 29000.0 * W21X83.Cw, 29000.0 * W21X83.Ix
SERVICE = DesignSettings(curved_twist_sets=[DesignLoadSet(source="case", ref_id=1)])


def _report(project: Any, settings: DesignSettings = SERVICE) -> DesignReport:
    results = OpenSeesRunner(project).run(project.analyses[0])
    return steel_frame_check(project, {1: results}, settings)


def _twist(project: Any, settings: DesignSettings = SERVICE) -> TwistReport:
    found = _report(project, settings).plan_twist
    assert found is not None
    return found


def _row(project: Any, settings: DesignSettings = SERVICE) -> TwistRow:
    rows = _twist(project, settings).rows
    assert len(rows) == 1
    return rows[0]


def _balcony() -> Any:
    """The same arc held at one end alone."""
    project = service_twist_model()
    for element in project.elements:
        element.releases = type(element.releases)()
    project.nodes[-1].restraint = (False,) * 6
    for load in project.load_patterns[0].nodal_loads:
        load.forces = tuple(0.3 * f for f in load.forces)
    return project


def test_the_beam_of_example_8_3_in_service() -> None:
    row = _row(service_twist_model())
    exact = math.degrees(curved_beam_twist(GJ, ECW, EI))
    assert row.twist == pytest.approx(exact, rel=0.01)
    assert row.node_id == 9
    assert row.analysis > 2.3 * row.twist
    assert row.status == "OK"
    strict = SERVICE.model_copy(update={"curved_twist_limit": 1.5})
    assert _row(service_twist_model(), strict).status == "NG"


def test_the_twist_does_not_depend_on_the_torsional_constant_of_the_analysis() -> None:
    reference = _row(service_twist_model())
    for factor in (0.5, 2.5):
        project = service_twist_model()
        for element in project.elements:
            element.modifiers = type(element.modifiers)(torsion=factor)
        row = _row(project)
        assert row.analysis == pytest.approx(reference.analysis / factor, rel=0.06)
        assert row.twist == pytest.approx(reference.twist, rel=1e-3)


def test_reversed_elements_and_turned_axes_do_not_change_it() -> None:
    reference = _row(service_twist_model())
    project = service_twist_model()
    for k, element in enumerate(project.elements):
        if 0 < k < 15 and k % 2:
            element.nodes = element.nodes[::-1]
    assert _row(project).twist == pytest.approx(reference.twist, rel=1e-6)


def _balcony_closed_form() -> float:
    """Tip rotation of the balcony with its root held against warping, in degrees.

    Statics gives the moment vector of every section; ``GJ θ' - ECw θ''' = T`` is solved by
    finite differences and the rotation vector summed from the root.
    """
    radius, angle, load, count = 360.0, math.pi / 6.0, 0.3 / 12.0, 3000
    s = np.linspace(0.0, angle, count + 1)
    step = radius * angle / count
    point = radius * np.column_stack([np.cos(s), np.sin(s)])
    tangent = np.column_stack([-np.sin(s), np.cos(s)])
    radial = np.column_stack([np.cos(s), np.sin(s)])
    rest = radius * (angle - s)
    after = np.array([np.trapezoid(point[k:], dx=step, axis=0) for k in range(count + 1)])
    arm = after - point * rest[:, None]
    moment = load * np.column_stack([-arm[:, 1], arm[:, 0]])
    torque = np.einsum("ij,ij->i", moment, tangent)
    bending = np.einsum("ij,ij->i", moment, radial)
    k = ECW / step**2
    matrix = np.diag(np.full(count + 1, GJ + 2.0 * k))
    matrix -= np.diag(np.full(count, k), 1) + np.diag(np.full(count, k), -1)
    matrix[0, :2] = (1.0, 0.0)
    matrix[-1, -2] = -2.0 * k
    torque[0] = 0.0
    rate = np.linalg.solve(matrix, torque)
    growth = rate[:, None] * tangent + (bending / EI)[:, None] * radial
    turned = np.trapezoid(growth, dx=step, axis=0)
    return math.degrees(abs(float(turned @ tangent[-1])))


def test_a_balcony_held_against_warping(monkeypatch: pytest.MonkeyPatch) -> None:
    worst = _row(_balcony())
    # Free to warp at the root, warping takes little off the rotation of the analysis.
    assert worst.twist == pytest.approx(worst.analysis, rel=0.1)
    original = plan_twist._member_row

    def only_held(project: Any, results: Any, checks: Any, *rest: Any) -> TwistRow:
        from dataclasses import replace

        return original(
            project, results, [replace(c, responses=c.responses[1:]) for c in checks], *rest
        )

    monkeypatch.setattr(plan_twist, "_member_row", only_held)
    assert _row(_balcony()).twist == pytest.approx(_balcony_closed_form(), rel=0.02)


def test_the_load_sets_come_from_the_names_of_the_combinations() -> None:
    project = service_twist_model()
    strength = LoadCombination(id=1, name="1.5 D", terms=[CombinationTerm(ref_id=1, factor=1.5)])
    service = LoadCombination(id=2, name="ASD D", terms=[CombinationTerm(ref_id=1)])
    project.combinations = [strength, service]
    found = _twist(project, DesignSettings())
    assert found.notes == []
    assert found.rows[0].load_set == "Combination ASD D"
    project.combinations = [strength]
    found = _twist(project, DesignSettings())
    assert found.rows[0].load_set == "Combination 1.5 D"
    assert found.notes == [plan_twist.NO_SERVICE_NOTE]
    for text in (*found.notes, found.summary()):
        assert translate_design(text, "es").startswith("Giro")


def test_the_settings_are_left_out_of_a_file_that_does_not_use_them() -> None:
    assert "curved_twist_limit" not in DesignSettings().model_dump()
    assert SERVICE.model_dump()["curved_twist_sets"]
    kept = DesignSettings(curved_twist_limit=1.0)
    assert DesignSettings.model_validate(kept.model_dump()).curved_twist_limit == 1.0


def test_the_report_and_the_calculation_memory_show_it() -> None:
    from opensees_studio.services.report import _design_section
    from opensees_studio.services.report_i18n import _phrase

    project = service_twist_model()
    project.design = SERVICE
    results = OpenSeesRunner(project).run(project.analyses[0])
    html = _design_section(project, {1: results})
    title = "Twist in service of beams curved in plan (AISC Design Guide 33, Section 7.7)"
    assert title in html
    assert _phrase(title).startswith("Giro en servicio")
    report = steel_frame_check(project, {1: results}, SERVICE)
    assert "Giro en servicio" in str(build_member_memory(project, report, language="es"))
