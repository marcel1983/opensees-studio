"""The Revit link's file becomes a model: axes, sections, panels, supports, loads."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.model_check import check_model
from opensees_studio.core.units import UnitSystem
from opensees_studio.services.persistence import load_project, save_project
from opensees_studio.services.revit_import import (
    RevitImport,
    RevitImportError,
    RevitImportOptions,
    import_revit,
)
from tests.revit_samples import LX, LY, H, building


def _import(tmp_path: Path, data: dict[str, Any], **options: Any) -> RevitImport:
    path = tmp_path / "sample.osrevit"
    path.write_text(json.dumps(data), encoding="utf-8")
    return import_revit(path, RevitImportOptions(**options))


def _named(imported: RevitImport, name: str) -> Any:
    return next(e for e in imported.project.elements if e.name == name)


def _only(data: dict[str, Any], *members: str) -> dict[str, Any]:
    """The sample with only these members, and nothing on them."""
    data["members"] = [m for m in data["members"] if m["id"] in members]
    for key in ("panels", "supports", "area_loads", "line_loads", "point_loads"):
        data[key] = []
    return data


def test_the_building_imports_whole_and_passes_the_model_check(tmp_path: Path) -> None:
    imported = _import(tmp_path, building())
    assert not imported.dropped
    report = check_model(imported.project)
    assert report.is_clean, report.summary()
    assert [s.name for s in imported.project.storeys] == ["Level 2"]  # not the base, not above
    assert "sample.rvt" in imported.project.meta.description


def test_it_saves_and_opens(tmp_path: Path) -> None:
    project = _import(tmp_path, building()).project
    save_project(project, tmp_path / "p.osmodel")
    assert load_project(tmp_path / "p.osmodel") == project


def test_sections_come_from_the_aisc_table_or_from_revit(tmp_path: Path) -> None:
    project = _import(tmp_path, building(), units=UnitSystem.SI_MM_N).project
    by_name = {s.name: s for s in project.sections}
    inch = 25.4
    assert by_name["W12X26"].Iy == pytest.approx(204 * inch**4)  # AISC v16: Ix = 204 in⁴
    assert pytest.approx(7.65 * inch**2) == by_name["W12X26"].A
    ipe = by_name["IPE 200"]
    assert (ipe.A, ipe.Iy, ipe.Iz) == pytest.approx((2850, 1943e4, 142e4))
    assert ipe.J > 0  # from the dimensions: the family gave none
    steel = project.materials[0]
    assert (steel.E, steel.Fy, steel.Fu) == pytest.approx((199948, 344.7, 448.2))
    assert ipe.material_id == steel.id
    assert ipe.unit_weight == pytest.approx(7850 * 9.80665e-9)


@pytest.mark.parametrize("turn", [0.0, 30.0, 90.0, -60.0])
@pytest.mark.parametrize("member", ["C1", "G1", "B1"])
def test_the_section_stands_along_revit_s_depth_direction(
    tmp_path: Path, member: str, turn: float
) -> None:
    data = _only(building(), member)
    start, end = (np.array(p) for p in data["members"][0]["axis"])
    axis = (end - start) / np.linalg.norm(end - start)
    depth = np.array(data["members"][0]["depth_direction"])
    a = math.radians(turn)
    depth = depth * math.cos(a) + np.cross(axis, depth) * math.sin(a)
    data["members"][0]["depth_direction"] = depth.tolist()
    imported = _import(tmp_path, data)
    element = imported.project.elements[0]
    axes = frame_local_axes(3, start, end, element.local_axis_angle)
    assert axes is not None
    assert abs(float(axes[2] @ depth)) == pytest.approx(1.0, abs=1e-9)


def test_a_section_that_is_not_symmetric_is_not_turned_upside_down(tmp_path: Path) -> None:
    data = _only(building(), "B1")
    data["sections"][2]["shape"]["kind"] = "tee"
    data["members"][0]["depth_direction"] = [0.0, 0.0, -1.0]
    element = _import(tmp_path, data).project.elements[0]
    axes = frame_local_axes(3, (0, 0, H), (0, LY, H), element.local_axis_angle)
    assert axes is not None
    assert axes[2] == pytest.approx([0, 0, -1])


def test_releases_name_what_they_release(tmp_path: Path) -> None:
    data = building()
    data["members"][8]["releases"] = {"start": ["torsion", "strong"], "end": ["weak", "axial"]}
    imported = _import(tmp_path, data)
    beam = _named(imported, "B3")
    assert beam.releases.i.released == ("T", "M2")  # strong bending is about local y in 3D
    assert beam.releases.j.released == ("M3",)
    assert imported.dropped["axial or shear end release"] == 1


def test_a_member_pinned_at_both_ends_does_not_spin(tmp_path: Path) -> None:
    data = building()
    pinned = ["torsion", "strong", "weak"]
    data["members"][8]["releases"] = {"start": pinned, "end": pinned}
    imported = _import(tmp_path, data)
    beam = _named(imported, "B3")
    assert beam.releases.i.released == ("T", "M2", "M3")
    assert beam.releases.j.released == ("M2", "M3")
    assert check_model(imported.project).is_clean


def test_floor_wall_and_beams_share_their_joints(tmp_path: Path) -> None:
    project = _import(tmp_path, building()).project
    at = {n.id: np.array(n.coords) for n in project.nodes}
    shells = [e for e in project.elements if e.type.startswith("Shell")]
    floor = [e for e in shells if all(at[n][2] == H for n in e.nodes)]
    wall = [e for e in shells if all(at[n][0] == 0.0 for n in e.nodes)]
    assert len(floor) + len(wall) == len(shells)
    edge = {n for n in at if at[n][0] == 0.0 and at[n][2] == H}
    assert edge <= {n for e in floor for n in e.nodes}
    assert edge <= {n for e in wall for n in e.nodes}
    # The secondary beam's axis has joints of the floor along it, for Run to divide it at.
    assert sum(1 for p in at.values() if p[0] == 3.0 and p[2] == H) >= 5

    def area(e: Any) -> float:
        p = [at[n] for n in e.nodes]
        cuts = [np.cross(p[k] - p[0], p[k + 1] - p[0]) for k in range(1, len(p) - 1)]
        return 0.5 * float(np.linalg.norm(sum(cuts)))

    assert sum(map(area, floor)) == pytest.approx(LX * LY - 1.0)  # less the opening
    assert sum(map(area, wall)) == pytest.approx(LY * H)


def test_panels_can_be_left_out(tmp_path: Path) -> None:
    imported = _import(tmp_path, building(), include_panels=False)
    assert all(e.type == "ElasticBeamColumn" for e in imported.project.elements)
    assert imported.dropped["floor or wall panel (left out by choice)"] == 2
    assert imported.dropped["area load on no panel"] == 1


def test_supports_at_points_along_lines_and_as_springs(tmp_path: Path) -> None:
    data = building()
    data["supports"][1]["fixity"] = ["fixed", "fixed", 5.0e6, "free", 2.0e4, "free"]
    project = _import(tmp_path, data).project
    at = {n.coords: n for n in project.nodes}
    assert at[0.0, 0.0, 0.0].restraint == (True,) * 6
    spring = at[LX, 0.0, 0.0]
    assert spring.restraint == (True, True, False, False, False, False)
    assert spring.spring == pytest.approx((0, 0, 5000, 0, 20, 0))  # kN/m, kN·m/rad
    foot = [n for n in project.nodes if n.coords[0] == 0 and n.coords[2] == 0]
    assert len(foot) >= 5
    assert all(n.restraint[:3] == (True, True, True) for n in foot)


def test_a_support_turned_a_quarter_acts_in_its_own_directions(tmp_path: Path) -> None:
    data = _only(building(), "C1")
    support = {
        "id": "s",
        "points": [[0, 0, 0]],
        "fixity": ["fixed", "free", "fixed"] + ["free"] * 3,
    }
    data["supports"] = [{**support, "axes": [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]}]
    project = _import(tmp_path, data).project
    assert project.nodes[0].restraint == (False, True, True, False, False, False)
    c = math.sqrt(0.5)
    data["supports"] = [{**support, "axes": [[c, c, 0], [-c, c, 0], [0, 0, 1]]}]
    assert _import(tmp_path, data).dropped["support inclined to the global axes"] == 1


def test_a_projected_load_on_a_slope(tmp_path: Path) -> None:
    data = _only(building(), "G1")
    data["members"][0]["axis"] = [[0, 0, 0], [4, 0, 3]]
    load = {"id": "q", "case": "dl", "start": [0, 0, 0], "end": [4, 0, 3], "projected": True}
    data["line_loads"] = [{**load, "force_start": [0, 0, -1000], "force_end": [0, 0, -1000]}]
    pattern = _import(tmp_path, data).project.load_patterns[0]
    w = pattern.element_loads[0]
    # 1 kN per metre of plan over 4 m of plan, on a member 5 m long.
    assert math.hypot(w.wx, w.wy, w.wz) * 5 == pytest.approx(4.0)


def test_a_line_load_over_two_beams_reaches_both(tmp_path: Path) -> None:
    data = _only(building(), "G1")
    second = {**data["members"][0], "id": "G9", "mark": "G9", "axis": [[LX, 0, H], [2 * LX, 0, H]]}
    data["members"].append(second)
    q = {"force_start": [0, 0, 0], "force_end": [0, 0, -1200]}
    data["line_loads"] = [
        {"id": "q", "case": "dl", "host": "G1", "start": [0, 0, H], "end": [2 * LX, 0, H], **q}
    ]
    pattern = _import(tmp_path, data).project.load_patterns[0]
    ends = [(w.wz_start, w.wz_end) for w in pattern.distributed_loads]
    assert ends == [pytest.approx((0, -0.6)), pytest.approx((-0.6, -1.2))]


def test_what_loads_reach_nothing_is_said(tmp_path: Path) -> None:
    data = _only(building(), "G1")
    data["point_loads"] = [{"id": "p", "case": "dl", "point": [9, 9, 9], "force": [0, 0, -1]}]
    data["line_loads"] = [
        {
            "id": "q",
            "case": "dl",
            "start": [9, 9, 9],
            "end": [8, 9, 9],
            "force_start": [0, 0, -1],
            "force_end": [0, 0, -1],
        }
    ]
    imported = _import(tmp_path, data)
    assert imported.dropped["point load on no member nor panel"] == 1
    assert imported.dropped["line load on no member nor panel"] == 1
    assert "Not imported" in imported.summary()


def test_combinations_keep_their_factors_and_nest(tmp_path: Path) -> None:
    sum_, envelope = _import(tmp_path, building()).project.combinations
    assert [(t.source, t.ref_id, t.factor) for t in sum_.terms] == [
        ("case", 1, 1.2),
        ("case", 2, 1.6),
    ]
    assert envelope.combination_type == "Envelope"
    assert [(t.source, t.ref_id) for t in envelope.terms] == [("combination", 1), ("case", 3)]


def test_the_self_weight_goes_to_the_dead_case_and_can_be_left_out(tmp_path: Path) -> None:
    with_it = _import(tmp_path, building()).project
    assert [p.self_weight for p in with_it.load_patterns] == [1.0, 0.0, 0.0]
    without = _import(tmp_path, building(), self_weight=False).project
    assert [p.self_weight for p in without.load_patterns] == [0.0, 0.0, 0.0]


def test_a_curved_member_is_its_chords(tmp_path: Path) -> None:
    data = _only(building(), "B3")
    data["members"][0]["axis"] = [[0, 0, H], [1, 1, H], [2, 1, H], [3, 0, H]]
    pieces = _import(tmp_path, data).project.elements
    assert len(pieces) == 3
    assert pieces[0].releases.i.released and not pieces[0].releases.j.released
    assert pieces[2].releases.j.released and not pieces[2].releases.i.released


def test_what_revit_does_not_say_is_replaced_and_told(tmp_path: Path) -> None:
    data = _only(building(), "G1", "B1")
    data["members"][0].update(section=None, material=None)
    data["sections"][2].update(shape=None, A=None)
    notes = " ".join(_import(tmp_path, data).notes)
    assert "Members without a section" in notes
    assert "'IPE 200'" in notes
    assert "no material in Revit" in notes
    assert "no supports" in notes


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"format": "other"}, "not a file of the OpenSees Studio add-in"),
        ({"version": 99}, "newer add-in"),
        ({"members": [{"id": "x", "axis": [[0, 0, 0]]}]}, "not valid at members"),
        ({"members": [], "panels": []}, "no analytical member"),
    ],
)
def test_a_file_that_makes_no_model_says_why(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    with pytest.raises(RevitImportError, match=message):
        _import(tmp_path, {**building(), **change})


def test_a_file_that_is_not_json_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "broken.osrevit"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(RevitImportError, match="could not be read"):
        import_revit(path)


def test_what_a_newer_add_in_adds_is_ignored(tmp_path: Path) -> None:
    data = building()
    data["phases"] = [1, 2]
    data["members"][0]["fire_rating"] = "2h"
    assert len(_import(tmp_path, data).project.elements) > 9
