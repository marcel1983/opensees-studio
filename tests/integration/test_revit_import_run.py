"""The model the Revit link makes is solved: its reactions balance Revit's loads."""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core.mesh import pre_run_auto_mesh
from opensees_studio.core.mesh_apply import apply_mesh_plan
from opensees_studio.core.revit_exchange import RevitExchange
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.revit_import import RevitImportOptions, build_project
from tests.revit_samples import TOTALS, building


@pytest.mark.parametrize("case_name", list(TOTALS))
def test_the_reactions_balance_the_loads_of_the_file(case_name: str) -> None:
    exchange = RevitExchange.model_validate(building())
    project = build_project(exchange, RevitImportOptions(self_weight=False)).project
    apply_mesh_plan(project, pre_run_auto_mesh(project))  # what Run does first
    case = next(c for c in project.analyses if c.name == case_name)
    reactions = OpenSeesRunner(project).run(case).node_reaction
    base = [n.id for n in project.nodes if any(n.restraint)]
    total = [sum(reactions[n][-1][k] for n in base) for k in range(3)]
    expected = [-v / 1000.0 for v in TOTALS[case_name]]  # the project is in kN
    assert total == pytest.approx(expected, rel=1e-6, abs=1e-6)
