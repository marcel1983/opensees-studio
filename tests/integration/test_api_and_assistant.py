"""The public API and the AI assistant server, solving for real."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from opensees_studio import api

pytest.importorskip("openseespy.opensees")


def _beam(load: float = -10.0) -> api.Model:
    """6 m, simply supported, uniform ``load`` [kN/m]."""
    model = api.new_model("Beam", dimensions=2)
    section = model.add_steel_section("W14X48")
    model.add(
        "nodes",
        [
            {"coords": [0, 0, 0], "restraint": [True, False, True, False, False, False]},
            {"coords": [6, 0, 0], "restraint": [False, False, True, False, False, False]},
        ],
    )
    beam = model.add(
        "elements", [{"type": "ElasticBeamColumn", "nodes": [1, 2], "section_id": section}]
    )
    model.add_line_load(model.add_load_case("DEAD")["pattern"], beam, (0, 0, load))
    return model


def test_a_simply_supported_beam() -> None:
    run = _beam().analyze()
    assert run.names()["cases"] == ["DEAD"]
    moment = run.member_forces("DEAD", 1)["M3"]
    assert max(abs(v) for _s, v in moment) == pytest.approx(10.0 * 6.0**2 / 8.0)
    total = next(r for r in run.reaction_totals().rows if r.name == "DEAD")
    assert total.values[2] == pytest.approx(60.0)
    with pytest.raises(api.ApiError, match="No results for 'LIVE'"):
        run.table("LIVE", "disp")


def test_results_stored_beside_the_file_serve_until_the_model_changes(tmp_path: Path) -> None:
    model = _beam()
    with pytest.raises(api.ApiError, match="Save the model"):
        model.analyze(store=True)
    model.save(tmp_path / "beam.osmodel")
    solved = model.analyze(store=True)

    again = api.open_model(tmp_path / "beam.osmodel")
    stored = again.stored_run()
    assert stored is not None
    assert stored.table("DEAD", "reaction").rows == solved.table("DEAD", "reaction").rows
    again.update("nodes", [{"id": 2, "coords": [7, 0, 0]}])
    assert again.stored_run() is None


def test_a_failure_is_an_error_and_not_an_empty_result() -> None:
    model = _beam()
    with pytest.raises(api.ApiError, match="No analysis case 'WIND'"):
        model.analyze(["WIND"])
    model.update("nodes", [{"id": n, "restraint": [False] * 6} for n in (1, 2)])
    with pytest.raises(api.AnalysisError):
        model.analyze()


def test_a_run_can_be_cancelled_or_time_out() -> None:
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(api.AnalysisError, match="cancelled"):
        _beam().analyze(cancel=cancel)
    with pytest.raises(api.AnalysisError, match="longer than the time allowed"):
        _beam().analyze(timeout=0.01)


def test_custom_python_does_not_run_without_consent(tmp_path: Path) -> None:
    model = _beam()
    trace = tmp_path / "ran"
    model.add("custom_commands", [{"name": "x", "code": f"open({str(trace)!r}, 'w').close()"}])
    with pytest.raises(api.AnalysisError):
        model.analyze()
    assert not trace.exists()
    model.analyze(allow_custom_commands=True)
    assert trace.exists()


def test_a_building_from_the_first_line_to_the_report(tmp_path: Path) -> None:
    model = api.new_model("Building")
    model.create_building(
        {"spans_x": [6, 6], "spans_y": [5], "storey_heights": [3.5, 3]},
        {"code": "asce7_lrfd", "floor_dead": 4.0, "floor_live": 2.4},
    )
    run = model.analyze()
    assert run.names()["combinations"]
    assert run.steel_check().members
    for suffix in (".html", ".xlsx", ".ods"):
        assert run.export(tmp_path / f"building{suffix}", language="es").stat().st_size > 5000


# ── the server, as a client sees it ──────────────────────────────────
@pytest.mark.parametrize("read_only", [False, True])
def test_an_assistant_builds_solves_and_saves(tmp_path: Path, read_only: bool) -> None:
    pytest.importorskip("mcp")
    from mcp import Client, StdioServerParameters

    arguments = ["-m", "opensees_studio.assistant", "--folder", str(tmp_path)]
    if read_only:
        arguments.append("--read-only")
    parameters = StdioServerParameters(command=sys.executable, args=arguments)

    async def talk() -> None:
        async with Client(parameters, read_timeout_seconds=120) as client:

            async def call(tool: str, /, **values: Any) -> Any:
                result = await client.call_tool(tool, values)
                text = result.content[0].text
                assert not result.is_error, text
                return json.loads(text)

            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert ("save_project" in tools) is not read_only
            assert tools["get_results"].annotations.read_only_hint
            assert all(tool.description for tool in tools.values())

            await call("new_project", name="Building")
            await call(
                "create_building",
                spans_x=[6],
                spans_y=[5],
                storey_heights=[3],
                loads={"code": "asce7_lrfd", "floor_dead": 4.0, "floor_live": 2.0},
            )
            assert (await call("run_analysis"))["status"] == "finished"
            table = await call("get_results", name="DEAD", table="reaction", limit=2)
            assert len(table["rows"]) == 2
            assert table["total_rows"] == 4
            assert (await call("check_design", material="steel"))["members"]

            refused = await client.call_tool(
                "open_project", {"path": "../other.osmodel", "discard_changes": True}
            )
            assert refused.is_error
            assert "outside the project folder" in refused.content[0].text
            if not read_only:
                await call("save_project", path="building.osmodel")

    asyncio.run(talk())
    assert (tmp_path / "building.osmodel").is_file() is not read_only
