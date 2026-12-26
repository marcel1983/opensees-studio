"""What goes back to Revit: the sections changed here and the members added here."""

from __future__ import annotations

from typing import Any

import pytest

from opensees_studio.core import Node, Project
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.mesh import pre_run_auto_mesh
from opensees_studio.core.mesh_apply import apply_mesh_plan
from opensees_studio.core.revit_exchange import RevitExchange
from opensees_studio.core.sections import RectShape
from opensees_studio.core.units import UnitSystem
from opensees_studio.services.revit_changes import changes_for_revit
from opensees_studio.services.revit_import import (
    RevitImportError,
    RevitImportOptions,
    build_project,
)
from opensees_studio.services.revit_update import update_from_revit
from tests.revit_samples import LX, LY, H, building


def _project(units: UnitSystem = UnitSystem.SI_M_KN) -> Project:
    exchange = RevitExchange.model_validate(building())
    return build_project(exchange, RevitImportOptions(units=units)).project


def _run(project: Project) -> None:
    apply_mesh_plan(project, pre_run_auto_mesh(project))


def _set(project: Project, ident: str, **update: Any) -> None:
    assert project.revit is not None
    for k, element in enumerate(project.elements):
        if element.id in project.revit.members[ident]:
            project.elements[k] = element.model_copy(update=update)


def _section_of(project: Project, ident: str) -> int:
    assert project.revit is not None
    number = project.revit.members[ident][0]
    return next(e.section_id for e in project.elements if e.id == number)


@pytest.mark.parametrize("run", [False, True])
def test_an_import_has_nothing_to_take_back(run: bool) -> None:
    project = _project()
    if run:
        _run(project)
    assert changes_for_revit(project).is_empty


def test_a_member_with_another_type_of_revit_names_it() -> None:
    project = _project()
    _set(project, "G1", section_id=_section_of(project, "C1"))
    _run(project)
    changes = changes_for_revit(project)
    (change,) = changes.section_changes
    assert (change.member, change.label, change.was) == ("G1", "G1", "W12X26")
    (section,) = changes.sections
    assert (section.id, section.name, section.type_id) == (change.section, "W10X33", "col")
    assert not (changes.new_members or changes.moved or changes.deleted or changes.not_written)


@pytest.mark.parametrize("units", [UnitSystem.SI_M_KN, UnitSystem.SI_MM_N])
def test_a_section_made_here_goes_with_its_dimensions_in_metres(units: UnitSystem) -> None:
    project = _project(units)
    metre = 1.0 if units is UnitSystem.SI_M_KN else 1000.0
    template = next(s for s in project.sections if s.id == _section_of(project, "G1"))
    shape = RectShape(d=0.5 * metre, b=0.3 * metre)
    project.sections.append(
        template.model_copy(update={"id": 90, "name": "300 x 500", "shape": shape})
    )
    _set(project, "G2", section_id=90)
    (section,) = changes_for_revit(project).sections
    assert section.type_id is None and section.name == "300 x 500"
    assert section.shape is not None
    assert (section.shape.kind, section.shape.d, section.shape.b) == (
        "rectangle",
        pytest.approx(0.5),
        pytest.approx(0.3),
    )


def test_a_section_edited_in_place_changes_every_member_that_has_it() -> None:
    project = _project()
    k = [s.id for s in project.sections].index(_section_of(project, "C1"))
    project.sections[k] = project.sections[k].model_copy(update={"name": "W10X49", "A": 0.0093})
    changes = changes_for_revit(project)
    assert [c.label for c in changes.section_changes] == ["C1", "C2", "C3", "C4"]
    assert [(s.name, s.type_id) for s in changes.sections] == [("W10X49", None)]


def test_other_properties_under_the_same_name_are_only_reported() -> None:
    project = _project()
    k = [s.id for s in project.sections].index(_section_of(project, "C1"))
    project.sections[k] = project.sections[k].model_copy(update={"A": 0.0093})
    changes = changes_for_revit(project)
    assert changes.section_changes == []
    assert changes.not_written == ["C1", "C2", "C3", "C4"]


def _with_a_new_beam() -> tuple[Project, int]:
    """A beam across the middle of B1 and B2, released at its start."""
    project = _project()
    assert project.revit is not None
    beam = next(e for e in project.elements if e.id == project.revit.members["B3"][0])
    top = max(n.id for n in project.nodes)
    project.nodes += [
        Node(id=top + 1, coords=(0.0, 1.5, H)),
        Node(id=top + 2, coords=(LX, 1.5, H)),
    ]
    releases = beam.releases.model_copy(update={"j": type(beam.releases.j)()})
    number = max(e.id for e in project.elements) + 1
    project.elements.append(
        beam.model_copy(
            update={"id": number, "name": "", "nodes": (top + 1, top + 2), "releases": releases}
        )
    )
    return project, number


@pytest.mark.parametrize("run", [False, True])
def test_a_member_added_here_is_one_member_even_after_a_run(run: bool) -> None:
    project, _ = _with_a_new_beam()
    if run:
        before = len(project.elements)
        _run(project)
        assert len(project.elements) > before
    (new,) = changes_for_revit(project).new_members
    assert new.axis == [(0.0, 1.5, H), (LX, 1.5, H)]
    assert (new.role, new.material) == ("beam", "steel")
    assert new.depth_direction == (0.0, 0.0, 1.0)
    assert (new.releases.start, new.releases.end) == (("strong", "weak"), ())


def _frames(project: Project) -> int:
    return sum(isinstance(e, FRAME_ELEMENT_CLASSES) for e in project.elements)


@pytest.mark.parametrize("run", [False, True])
def test_the_new_member_is_not_doubled_when_revit_sends_it_back(run: bool) -> None:
    project, number = _with_a_new_beam()
    if run:
        _run(project)
    data = building()
    sent = next(m for m in data["members"] if m["id"] == "B3")
    data["members"].append({**sent, "id": "N1", "mark": "N1", "axis": [[0, 1.5, H], [LX, 1.5, H]]})
    result = update_from_revit(project, RevitExchange.model_validate(data))
    assert _frames(result.project) == _frames(project)  # the floor is meshed again
    assert result.adopted == 1 and result.kept == []
    assert result.project.revit is not None
    if not run:
        assert result.project.revit.members["N1"] == [number]
    assert changes_for_revit(result.project).is_empty


def test_moved_and_deleted_members_are_only_listed() -> None:
    project = _project()
    assert project.revit is not None
    gone = project.revit.members["B3"][0]
    project.elements[:] = [e for e in project.elements if e.id != gone]
    corner = next(k for k, n in enumerate(project.nodes) if n.coords == (LX, LY, 0.0))
    project.nodes[corner] = project.nodes[corner].model_copy(update={"coords": (LX, LY, -1.0)})
    changes = changes_for_revit(project)
    assert (changes.moved, changes.deleted) == (["C3"], ["B3"])
    assert not changes.section_changes


def test_a_project_that_is_not_from_revit_is_refused() -> None:
    with pytest.raises(RevitImportError, match="not imported from Revit"):
        changes_for_revit(Project())
