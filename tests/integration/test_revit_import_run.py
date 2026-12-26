"""The model the Revit link makes is solved: its reactions balance Revit's loads."""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core.mesh import pre_run_auto_mesh
from opensees_studio.core.mesh_apply import apply_mesh_plan
from opensees_studio.core.revit_exchange import RevitExchange
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.revit_import import RevitImportOptions, build_project
from opensees_studio.services.revit_update import update_from_revit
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


def test_an_updated_project_solves_like_a_new_import() -> None:
    """Imported, run, updated and run again: the same reactions as the new file alone."""
    data = building()
    project = build_project(RevitExchange.model_validate(data)).project
    apply_mesh_plan(project, pre_run_auto_mesh(project))
    data["members"][5]["section"] = "beam"
    data["members"][8]["axis"] = [[2.0, 0.0, 3.0], [2.0, 4.0, 3.0]]
    data["area_loads"][0]["force"] = [0.0, 0.0, -2500.0]
    exchange = RevitExchange.model_validate(data)
    models = [update_from_revit(project, exchange).project, build_project(exchange).project]
    reactions = []
    for model in models:
        apply_mesh_plan(model, pre_run_auto_mesh(model))
        result = OpenSeesRunner(model).run(model.analyses[0]).node_reaction
        reactions.append(
            {n.coords: result[n.id][-1].tolist() for n in model.nodes if any(n.restraint)}
        )
    updated, fresh = reactions
    assert updated.keys() == fresh.keys()
    for place, values in fresh.items():
        assert updated[place] == pytest.approx(values, rel=1e-6, abs=1e-6)
