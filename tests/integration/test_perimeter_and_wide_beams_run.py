"""Perimeter beams (9.7.7.1) and beams wider than their columns (18.6.2.1(c)) of a building."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import Project
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.services import load_project
from opensees_studio.services.concrete_autosize import (
    enlarge_sections,
    resize_elastic,
    resize_fibre,
)
from opensees_studio.services.concrete_design import concrete_frame_check
from opensees_studio.services.concrete_perimeter import perimeter_of
from opensees_studio.services.concrete_reinforcement import apply_design, design_reinforcement
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.rc_detail_sections import section_geometry

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "nscm_ejemplo_iii.osmodel"
ENDS = "Perimeter beam: stirrup spacing at the supports"
WIDTH = "SMF beam: projection past the column"


def _settings(project: Project, code: str, system: str) -> DesignSettings:
    assert project.design is not None and project.design.concrete is not None
    concrete = project.design.concrete.model_copy(update={"code": code, "frame_system": system})
    combos = [c for c in project.combinations if c.combination_type != "Envelope"][:2]
    sets = [DesignLoadSet(source="combination", ref_id=c.id) for c in combos]
    return project.design.model_copy(update={"concrete": concrete, "load_sets": sets})


def _solved(project: Project) -> dict[int, Any]:
    return {c.id: OpenSeesRunner(project).run(c) for c in project.analyses if c.type == "Static"}


def test_the_stirrups_of_the_beams_around_the_floors() -> None:
    project = load_project(EXAMPLE)
    results = _solved(project)
    ends: dict[str, dict[int, float]] = {}
    for code in ("ACI 318-19", "ACI 318-25"):
        settings = _settings(project, code, "ordinary")
        designed = apply_design(settings, design_reinforcement(project, results, settings))
        check = concrete_frame_check(
            project.model_copy(update={"design": designed}), results, designed
        )
        assert all(m.status == "OK" for m in check.members)
        ends[code] = {m.element_id: m.ratios[ENDS] for m in check.members if ENDS in m.ratios}
        around = perimeter_of(project, designed.concrete)
        assert (around is None) == (code == "ACI 318-19")
        if around is not None:
            # The outer ring of each of the four floors, not the 16 beams inside.
            assert set(ends[code]) == set(around.members)
            assert len(around.members) == 32
    assert not ends["ACI 318-19"]
    assert max(ends["ACI 318-25"].values()) <= 1.0


@pytest.mark.parametrize("code", ["ACI 318-19", "ACI 318-25"])
def test_a_beam_too_wide_for_its_column_is_said_and_not_widened(code: str) -> None:
    project = load_project(EXAMPLE)
    fibre, elastic = project.sections[4], project.sections[5]  # T-1 30x60
    old = section_geometry(fibre)  # type: ignore[arg-type]
    assert old is not None
    wide = replace(old, b=1.5)  # past the 550 mm columns by 475 mm on each side
    project.sections[4] = resize_fibre(fibre, old, wide, fibre.name)  # type: ignore[arg-type]
    project.sections[5] = resize_elastic(elastic, old, wide, elastic.name)
    results = _solved(project)
    settings = _settings(project, code, "special")
    report = design_reinforcement(project, results, settings)
    stopped = [row for row in report.rows if row.too_wide]
    assert stopped and all(row.kind == "beam" and row.status == "NG" for row in stopped)
    designed = apply_design(settings, report)
    check = concrete_frame_check(project.model_copy(update={"design": designed}), results, designed)
    ratios = [m.ratios[WIDTH] for m in check.members if WIDTH in m.ratios]
    limit = (0.70 if code == "ACI 318-25" else 0.75) * 0.55
    assert ratios and max(ratios) == pytest.approx(0.475 / limit, rel=1e-3)

    found = enlarge_sections(project, results, settings)
    assert found.wide == [fibre.name]
