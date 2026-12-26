"""A project brought up to a new export of its Revit model keeps what was added to it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from opensees_studio.core import NodalLoad, Node, Project, SurfaceLoad, UniformElementLoad
from opensees_studio.core.combinations import CombinationTerm, LoadCombination, model_fingerprint
from opensees_studio.core.groups import Group
from opensees_studio.core.mesh import pre_run_auto_mesh
from opensees_studio.core.mesh_apply import apply_mesh_plan
from opensees_studio.core.revit_exchange import RevitExchange
from opensees_studio.services.revit_import import (
    RevitImportError,
    RevitImportOptions,
    build_project,
)
from opensees_studio.services.revit_update import RevitUpdate, update_from_revit
from tests.revit_samples import LX, LY, H, building

Edit = Callable[[dict[str, Any]], None]


def _exchange(edit: Edit | None = None) -> RevitExchange:
    data = building()
    if edit is not None:
        edit(data)
    return RevitExchange.model_validate(data)


def _project(*, run: bool = False, **options: Any) -> Project:
    project = build_project(_exchange(), RevitImportOptions(**options)).project
    if run:
        apply_mesh_plan(project, pre_run_auto_mesh(project))
    return project


def _update(project: Project, edit: Edit | None = None) -> RevitUpdate:
    return update_from_revit(project, _exchange(edit))


def _member(data: dict[str, Any], ident: str) -> dict[str, Any]:
    return next(m for m in data["members"] if m["id"] == ident)


def _of(project: Project, ident: str) -> list[Any]:
    assert project.revit is not None
    ids = project.revit.members.get(ident) or project.revit.panels[ident]
    by_id = {e.id: e for e in project.elements}
    return [by_id[i] for i in ids]


def _ends(project: Project, element: Any) -> list[tuple[float, float, float]]:
    coords = {n.id: n.coords for n in project.nodes}
    return [coords[n] for n in element.nodes]


def _as_new(project: Project) -> dict[str, Any]:
    """The model without its ids: what an import of the same file would have to give."""
    coords = {n.id: tuple(round(c, 6) for c in n.coords) for n in project.nodes}
    section = {s.id: s.name for s in project.sections}
    where = {e.id: tuple(sorted(coords[n] for n in e.nodes)) for e in project.elements}
    loads = []
    for pattern in project.load_patterns:
        for name in ("element_loads", "distributed_loads", "point_loads", "surface_loads"):
            for load in getattr(pattern, name):
                rest = load.model_dump(exclude={"element_id"})
                loads.append((pattern.name, name, where[load.element_id], str(rest)))
        for load in pattern.nodal_loads:
            loads.append((pattern.name, "nodal", coords[load.node_id], str(load.forces)))
    return {
        "elements": sorted((where[e.id], section[e.section_id]) for e in project.elements),
        "nodes": sorted((coords[n.id], n.restraint, n.spring) for n in project.nodes),
        "loads": sorted(loads),
        "storeys": [(s.name, s.elevation) for s in project.storeys],
    }


@pytest.mark.parametrize("run", [False, True])
def test_the_same_file_changes_nothing(run: bool) -> None:
    project = _project(run=run)
    before = project.model_dump_json()
    result = _update(project)
    assert result.is_empty, (result.summary(), result.kept)
    assert result.project.model_dump_json() == before
    assert project.model_dump_json() == before


def _move_grid(data: dict[str, Any]) -> None:
    """The far edge of the building from x = 6 to x = 7 m."""

    def moved(point: list[float]) -> list[float]:
        return [7.0 if point[0] == LX else point[0], *point[1:]]

    for member in data["members"]:
        member["axis"] = [moved(p) for p in member["axis"]]
    for panel in data["panels"]:
        panel["contour"] = [moved(p) for p in panel["contour"]]
    for support in data["supports"]:
        support["points"] = [moved(p) for p in support["points"]]
    for load in data["line_loads"]:
        load["start"], load["end"] = moved(load["start"]), moved(load["end"])
    for load in data["point_loads"]:
        load["point"] = moved(load["point"])


def _many(data: dict[str, Any]) -> None:
    _move_grid(data)
    data["members"] = [m for m in data["members"] if m["id"] != "B3"]
    data["members"].append({**_member(data, "B1"), "id": "B4", "mark": "B4"})
    _member(data, "B4")["axis"] = [[2.0, 0.0, H], [2.0, LY, H]]
    _member(data, "G2")["section"] = "beam"
    data["panels"] = [p for p in data["panels"] if p["id"] != "wall"]
    data["supports"] = [s for s in data["supports"] if s["id"] != "SW"]
    data["area_loads"][0]["force"] = [0.0, 0.0, -2500.0]
    data["levels"][1]["name"] = "Roof"


def test_an_untouched_project_becomes_what_a_new_import_would_be() -> None:
    result = _update(_project(), _many)
    assert result.kept == []
    fresh = build_project(_exchange(_many)).project
    assert _as_new(result.project) == _as_new(fresh)
    changes = result.changes
    assert (changes["Members"].added, changes["Members"].removed) == (1, 1)
    assert changes["Floors and walls"].removed == 1
    assert not _update(result.project, _many).kept
    assert _update(result.project, _many).is_empty


def test_after_a_run_the_moved_members_are_whole_again() -> None:
    result = _update(_project(run=True), _move_grid)
    girder = _of(result.project, "G1")
    assert len(girder) == 1
    assert _ends(result.project, girder[0]) == [(0.0, 0.0, H), (7.0, 0.0, H)]
    # What did not move is still divided, and its loads add up.
    fresh = build_project(_exchange(_move_grid)).project
    again = result.project.model_copy(deep=True)
    apply_mesh_plan(again, pre_run_auto_mesh(again))
    apply_mesh_plan(fresh, pre_run_auto_mesh(fresh))
    assert _as_new(again)["elements"] == _as_new(fresh)["elements"]
    assert _as_new(again)["nodes"] == _as_new(fresh)["nodes"]


def test_a_moved_column_takes_along_what_was_put_on_its_joints() -> None:
    project = _project()
    column = _of(project, "C2")[0]
    base, top = column.nodes
    project.nodes.append(Node(id=900, coords=(LX, 0.0, 5.0)))
    antenna = column.model_copy(update={"id": 900, "name": "Antenna", "nodes": (top, 900)})
    project.elements.append(antenna)
    project.groups.append(Group(id=1, name="Mine", element_ids=[column.id, 900]))
    case = project.load_patterns[1]
    case.nodal_loads.append(NodalLoad(node_id=900, forces=(1.0, 0, 0, 0, 0, 0)))
    result = _update(project, _move_grid)
    after = result.project
    moved = _of(after, "C2")[0]
    assert (moved.id, moved.nodes) == (column.id, (base, top))
    assert _ends(after, moved) == [(7.0, 0.0, 0.0), (7.0, 0.0, H)]
    assert after.elements[[e.id for e in after.elements].index(900)].nodes == (top, 900)
    assert after.groups[0].element_ids == [column.id, 900]
    assert any(load.node_id == 900 for load in after.load_patterns[1].nodal_loads)


def test_a_section_changed_here_stays_and_is_reported() -> None:
    project = _project()
    girder = _of(project, "G1")[0]
    k = [e.id for e in project.elements].index(girder.id)
    chosen = _of(project, "C1")[0].section_id
    project.elements[k] = girder.model_copy(update={"section_id": chosen})

    def edit(data: dict[str, Any]) -> None:
        _member(data, "G1")["section"] = "beam"
        _member(data, "G2")["section"] = "beam"

    result = _update(project, edit)
    assert _of(result.project, "G1")[0].section_id == chosen
    assert result.kept == ["Member G1"]
    names = {s.id: s.name for s in result.project.sections}
    assert names[_of(result.project, "G2")[0].section_id] == "IPE 200"


def test_a_new_yield_stress_reaches_the_material_and_a_new_modulus_the_sections() -> None:
    project = _project()

    def edit(data: dict[str, Any]) -> None:
        data["materials"][0].update(E=210e9, fy=250e6)

    after = _update(project, edit).project
    steel = after.materials[0]
    assert (steel.E, steel.Fy) == pytest.approx((210e6, 250e3))
    assert _of(after, "C1")[0].section_id == _of(project, "C1")[0].section_id
    section = next(s for s in after.sections if s.id == _of(after, "C1")[0].section_id)
    assert pytest.approx(210e6) == section.E


def test_releases_change_on_the_ends_of_a_divided_member() -> None:
    project = _project(run=True)
    assert len(_of(project, "B1")) > 1

    def edit(data: dict[str, Any]) -> None:
        _member(data, "B1")["releases"] = {"start": ["strong"], "end": ["weak"]}

    after = _update(project, edit).project
    pieces = _of(after, "B1")
    assert len(pieces) == len(_of(project, "B1"))
    assert sorted(p.releases.i.released for p in pieces)[-1] == ("M2",)
    assert sum(bool(p.releases.i.released) for p in pieces) == 1
    assert sum(bool(p.releases.j.released) for p in pieces) == 1


def test_a_support_changed_here_stays_and_another_follows_revit() -> None:
    project = _project()
    base = _of(project, "C2")[0].nodes[0]
    k = [n.id for n in project.nodes].index(base)
    project.nodes[k] = project.nodes[k].model_copy(update={"restraint": (True,) * 3 + (False,) * 3})

    def edit(data: dict[str, Any]) -> None:
        for support in data["supports"][1:3]:  # C2 and C3
            support["fixity"] = ["fixed"] * 3 + ["free", "free", 1e6]

    result = _update(project, edit)
    nodes = {n.id: n for n in result.project.nodes}
    assert nodes[base].spring[5] == 0.0
    assert len(result.kept) == 1 and result.kept[0].startswith("Support of")
    other = nodes[_of(project, "C3")[0].nodes[0]]
    assert other.restraint == (True,) * 3 + (False,) * 3
    assert other.spring[5] == pytest.approx(1e3)


@pytest.mark.parametrize("run", [False, True])
def test_loads_follow_revit_and_the_ones_added_here_stay(run: bool) -> None:
    project = _project(run=run)
    dead = project.load_patterns[0]
    girder = _of(project, "G1")
    mine = [UniformElementLoad(element_id=e.id, wz=-7.0) for e in girder]
    dead.element_loads += mine
    column = _of(project, "C1")[0].nodes[1]
    dead.nodal_loads.append(NodalLoad(node_id=column, forces=(0, 0, -9.0, 0, 0, 0)))

    def edit(data: dict[str, Any]) -> None:
        q = data["line_loads"][0]
        q["force_start"] = q["force_end"] = [0.0, 0.0, -6000.0]
        data["area_loads"] = data["area_loads"][1:]

    result = _update(project, edit)
    after = result.project.load_patterns[0]
    values = sorted(x.wz for x in after.element_loads if x.element_id == girder[0].id)
    assert values == pytest.approx([-7.0, -6.0])
    assert after.surface_loads == []
    assert after.nodal_loads == dead.nodal_loads
    assert (result.changes["Loads"].changed, result.changes["Loads"].removed) == (1, 1)
    assert result.kept == []


def test_a_revit_load_deleted_here_does_not_come_back() -> None:
    project = _project()
    project.load_patterns[0].element_loads.clear()
    assert _update(project).project.load_patterns[0].element_loads == []

    def edit(data: dict[str, Any]) -> None:
        data["line_loads"][0]["force_end"] = [0.0, 0.0, -9000.0]

    result = _update(project, edit)
    assert result.project.load_patterns[0].distributed_loads == []
    assert result.kept == ["Load of 'DL1' changed or deleted here"]


def test_a_member_deleted_here_does_not_come_back() -> None:
    project = _project()
    gone = _of(project, "B3")[0]
    project.elements.remove(gone)
    after = _update(project, _move_grid).project
    assert after.revit is not None and "B3" not in after.revit.members
    assert len(_of(after, "B1")) == 1
    assert gone.id not in {e.id for e in after.elements}


def test_a_pressure_added_on_a_whole_floor_covers_its_new_shells() -> None:
    project = _project()
    shells = _of(project, "floor")
    live = project.load_patterns[1]
    live.surface_loads += [SurfaceLoad(element_id=e.id, value=-0.5) for e in shells]
    project.groups.append(Group(id=1, name="Slab", element_ids=[e.id for e in shells]))
    result = _update(project, _move_grid)
    after = _of(result.project, "floor")
    loaded = [
        x.element_id for x in result.project.load_patterns[1].surface_loads if x.value == -0.5
    ]
    assert sorted(loaded) == sorted(e.id for e in after)
    assert result.project.groups[0].element_ids == sorted(loaded)


def test_cases_and_combinations_follow_and_the_ones_made_here_stay() -> None:
    project = _project()
    own = LoadCombination(id=9, name="Mine", terms=[CombinationTerm(source="case", ref_id=1)])
    project.combinations.append(own)

    def edit(data: dict[str, Any]) -> None:
        data["load_cases"].append({"id": "snow", "name": "SNOW", "nature": "snow"})
        data["combinations"][0]["terms"][1]["factor"] = 1.0
        data["combinations"].append(
            {"id": "c3", "name": "1.2D+1.6S", "terms": [{"ref": "snow", "factor": 1.6}]}
        )

    result = _update(project, edit)
    after = {c.name: c for c in result.project.combinations}
    assert after["Mine"] == own
    assert after["1.2D+1.6L"].terms[1].factor == 1.0
    snow = next(c for c in result.project.analyses if c.name == "SNOW")
    assert after["1.2D+1.6S"].terms[0].ref_id == snow.id
    assert after["1.2D+1.6S"].id == 10


def test_another_model_is_refused_and_so_is_a_project_without_a_link() -> None:
    def edit(data: dict[str, Any]) -> None:
        for item in (*data["members"], *data["panels"]):
            item["id"] = f"other-{item['id']}"

    with pytest.raises(RevitImportError, match="another Revit model"):
        _update(_project(), edit)
    project = _project()
    project.revit = None
    with pytest.raises(RevitImportError, match="not imported from Revit"):
        _update(project)


def test_the_link_is_no_part_of_the_model_and_survives_a_save() -> None:
    project = _project()
    bare = project.model_copy(deep=True)
    bare.revit = None
    assert model_fingerprint(project) == model_fingerprint(bare)
    assert "revit" not in bare.model_dump()
    loaded = Project.model_validate_json(project.model_dump_json())
    assert loaded.revit is not None
    assert loaded.revit.last_exchange() == _exchange()
