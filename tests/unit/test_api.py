"""The public API without a solver: building, editing, undoing and saving a model."""

from __future__ import annotations

from pathlib import Path

import pytest

from opensees_studio import api


def _beam() -> tuple[api.Model, list[int]]:
    """A 6 m simply supported beam in the X-Z plane."""
    model = api.new_model("Beam", dimensions=2)
    section = model.add_steel_section("W14X48")
    model.add(
        "nodes",
        [
            {"coords": [0, 0, 0], "restraint": [True, False, True, False, False, False]},
            {"coords": [6, 0, 0], "restraint": [False, False, True, False, False, False]},
        ],
    )
    member = {"type": "ElasticBeamColumn", "nodes": [1, 2], "section_id": section}
    return model, model.add("elements", [member])


def test_items_without_an_id_take_the_next_free_one() -> None:
    model, beam = _beam()
    assert beam == [1]
    assert model.add("nodes", [{"id": 9, "coords": [1, 0, 0]}, {"coords": [2, 0, 0]}]) == [9, 10]
    assert model.summary()["counts"]["nodes"] == 4
    assert model.items("nodes", [10])[0]["coords"] == [2.0, 0.0, 0.0]


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        ({"type": "ElasticBeamColumn", "nodes": [1, 77], "section_id": 1}, "77"),
        ({"type": "Beam", "nodes": [1, 2]}, '"type" must be one of'),
        (
            {"type": "ElasticBeamColumn", "nodes": [1, 2], "section_id": 1, "colour": 1},
            "no field 'colour'",
        ),
        ({"type": "ElasticBeamColumn", "section_id": 1}, "nodes"),
        ({"id": 1, "type": "ElasticBeamColumn", "nodes": [1, 2], "section_id": 1}, "Duplicate"),
    ],
)
def test_a_wrong_item_is_refused_and_nothing_changes(item: dict[str, object], reason: str) -> None:
    model, _ = _beam()
    before = model.project.model_dump_json()
    good = {"type": "ElasticBeamColumn", "nodes": [2, 1], "section_id": 1}
    with pytest.raises(api.ApiError, match=reason):
        model.add("elements", [good, item])
    assert model.project.model_dump_json() == before


def test_a_node_in_use_is_not_removed_and_a_free_one_is() -> None:
    model, _ = _beam()
    with pytest.raises(api.ApiError):
        model.remove("nodes", [2])
    spare = model.add("nodes", [{"coords": [3, 0, 3]}])
    assert model.remove("nodes", spare) == 1
    with pytest.raises(api.ApiError, match="No nodes with id 3"):
        model.remove("nodes", spare)


def test_update_changes_only_the_fields_given_and_undo_takes_it_back() -> None:
    model, _ = _beam()
    model.update("nodes", [{"id": 2, "coords": [8, 0, 0]}])
    node = model.items("nodes", [2])[0]
    assert node["coords"][0] == 8.0
    assert node["restraint"][2] is True
    assert model.undo()
    assert model.items("nodes", [2])[0]["coords"][0] == 6.0


def test_an_edit_that_raises_puts_the_model_back() -> None:
    model, _ = _beam()
    with pytest.raises(RuntimeError), model.edit() as project:
        project.nodes.clear()
        raise RuntimeError
    assert len(model.project.nodes) == 2


def test_a_global_line_load_is_stored_in_the_member_axes() -> None:
    model = api.new_model("Column")
    section = model.add_rectangular_section(0.3, 0.5)
    model.add("nodes", [{"coords": [0, 0, 0]}, {"coords": [0, 0, 3]}])
    column = model.add(
        "elements", [{"type": "ElasticBeamColumn", "nodes": [1, 2], "section_id": section}]
    )
    case = model.add_load_case("DEAD", self_weight=1.0)
    assert model.add_line_load(case["pattern"], column, (0, 0, -4)) == 1
    pattern = next(p for p in model.project.load_patterns if p.id == case["pattern"])
    load = pattern.element_loads[0]
    assert (load.wx, load.wy, load.wz) == pytest.approx((-4.0, 0.0, 0.0))
    with pytest.raises(api.ApiError, match="already a case"):
        model.add_load_case("DEAD")


def test_the_strong_axis_of_a_section_takes_gravity() -> None:
    model = api.new_model("Sections")
    steel = model.project.section(model.add_steel_section("w14x48"))
    concrete = model.project.section(model.add_rectangular_section(0.3, 0.6))
    assert steel.Iy > steel.Iz
    assert concrete.Iy == pytest.approx(0.3 * 0.6**3 / 12)
    with pytest.raises(api.ApiError):
        model.add_steel_section("W999")
    with pytest.raises(api.ApiError, match="No material named"):
        model.add_steel_section("W14X48", material="Adamantium")


def test_code_combinations_come_from_the_names_of_the_cases() -> None:
    model, _ = _beam()
    with pytest.raises(api.ApiError, match="load role"):
        model.add_code_combinations("asce7_lrfd")
    dead = model.add_load_case("DEAD")["case"]
    model.add_load_case("LIVE")
    names = model.add_code_combinations("asce7_lrfd")
    assert any("1.2" in n and "1.6" in n for n in names)
    assert model.add_code_combinations("asce7_lrfd") == []
    with pytest.raises(api.ApiError, match="No case with id 99"):
        model.add_code_combinations("asce7_lrfd", {"D": [dead], "L": [99]})


def test_saving_never_replaces_somebody_elses_work(tmp_path: Path) -> None:
    model, _ = _beam()
    with pytest.raises(api.ApiError, match="no file yet"):
        model.save()
    saved = model.save(tmp_path / "beam")
    assert saved == tmp_path / "beam.osmodel"
    assert not model.modified

    other, _ = _beam()
    with pytest.raises(api.ApiError, match="already exists"):
        other.save(saved)

    reader = api.open_model(saved)
    model.add("nodes", [{"coords": [1, 0, 1]}])
    model.save()
    with pytest.raises(api.ApiError, match="changed on disk"):
        reader.save()
    assert len(api.open_model(saved).project.nodes) == 3
    reader.save(overwrite=True)
    assert len(api.open_model(saved).project.nodes) == 2


def test_every_collection_has_a_schema() -> None:
    for name, types in api.collections().items():
        for kind in types:
            assert api.schema(name, kind)["properties"]
    with pytest.raises(api.ApiError, match="several types"):
        api.schema("elements")
    with pytest.raises(api.ApiError, match="Unknown collection"):
        api.schema("beams")


def test_the_generators_refuse_what_they_do_not_know() -> None:
    model = api.new_model("Building")
    spec = {"spans_x": [6], "spans_y": [5], "storey_heights": [3]}
    with pytest.raises(api.ApiError, match="no field 'floors'"):
        model.create_building({**spec, "floors": 3})
    assert model.create_building(spec)
    assert model.summary()["counts"]["elements"] == 8
    assert model.undo()
    assert not model.project.elements


def test_export_needs_a_known_format_and_a_free_name(tmp_path: Path) -> None:
    model, _ = _beam()
    script = model.export(tmp_path / "beam.py")
    assert "ops.element" in script.read_text(encoding="utf-8")
    with pytest.raises(api.ApiError, match="already exists"):
        model.export(script)
    with pytest.raises(api.ApiError, match="Unknown format"):
        model.export(tmp_path / "beam.docx")
