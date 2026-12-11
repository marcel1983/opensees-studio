"""A planned rectangular concrete tank (ACI 350-20, phase T1) solved by OpenSees."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("openseespy.opensees")

from opensees_studio.core import Project
from opensees_studio.core.tanks.concrete import ConcreteTankSpec, plan_concrete_tank
from opensees_studio.services.opensees_runner import OpenSeesRunner


def test_the_ground_takes_the_liquid_and_the_concrete() -> None:
    project = Project(ndm=3, ndf=6)
    spec = ConcreteTankSpec(length=12.0, width=8.0, cells_x=2, mesh_size=1.0)
    plan = plan_concrete_tank(project, spec)
    plan.model.apply(project)
    project.validate_references()
    cases = {c.name: c for c in project.analyses}
    coords = {n.id: n.coords for n in project.nodes}

    def run(name: str):  # type: ignore[no-untyped-def]
        return OpenSeesRunner(project).run(cases[name])

    def base(results) -> np.ndarray:  # type: ignore[no-untyped-def]
        return sum(np.asarray(r)[-1][:3] for r in results.node_reaction.values())

    def at(x: float, y: float, z: float) -> int:
        return next(i for i, c in coords.items() if np.allclose(c, (x, y, z)))

    half = plan.summary.water_weight / 2.0 * 1000.0
    full = run("WATER C1")
    assert base(full) == pytest.approx([0.0, 0.0, half], rel=1e-6, abs=1e-3)
    assert base(run("DEAD"))[2] == pytest.approx(plan.summary.concrete_weight * 1000.0, rel=1e-6)
    # The water pushes the end wall of its cell out (-X) and the partition into
    # the empty cell (+X), each against the tilt of the whole tank.
    z = spec.mesh_z()[2]
    end, partition, far = (
        np.asarray(full.node_disp[at(x, 4.0, z)])[-1][0] for x in (0.0, 6.0, 12.0)
    )
    assert end < far < partition


def test_soil_balances_itself_and_the_ground_water_lifts_the_slab() -> None:
    project = Project(ndm=3, ndf=6)
    spec = ConcreteTankSpec(
        length=8.0, width=6.0, mesh_size=1.0, backfill_height=3.0, groundwater_height=1.5
    )
    plan_concrete_tank(project, spec).model.apply(project)
    cases = {c.name: c for c in project.analyses}

    def base(name: str) -> np.ndarray:
        results = OpenSeesRunner(project).run(cases[name])
        return sum(np.asarray(r)[-1][:3] for r in results.node_reaction.values())

    # Earth pressure from all four sides: no resultant.
    assert base("SOIL") == pytest.approx([0.0, 0.0, 0.0], abs=1e-3)
    # The water on the walls balances too; the uplift on the modelled slab
    # (between the walls' centre lines) goes into the springs, downwards.
    uplift = 9810.0 * (1.5 + 0.175) * 8.0 * 6.0
    assert base("GROUND WATER") == pytest.approx([0.0, 0.0, -uplift], rel=1e-6, abs=1e-3)
