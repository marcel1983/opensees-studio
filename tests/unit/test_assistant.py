"""What an AI assistant may and may not do, and the text that connects it. No MCP needed."""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path

import pytest

from opensees_studio import api, child_cli
from opensees_studio.assistant import server
from opensees_studio.assistant.session import Session
from opensees_studio.services import assistant_config


@pytest.fixture
def session(tmp_path: Path) -> Session:
    folder = tmp_path / "projects"
    folder.mkdir()
    return Session(folder)


def test_it_does_not_leave_its_folder(session: Session, tmp_path: Path) -> None:
    outside = tmp_path / "outside.osmodel"
    api.new_model("Secret").save(outside)
    link = session.folder / "link.osmodel"
    try:
        link.symlink_to(outside)
    except OSError:  # Windows without the privilege
        link = outside
    for path in ("../outside.osmodel", str(outside), str(link)):
        with pytest.raises(api.ApiError, match="outside the project folder"):
            session.open_project(path)
    session.new_project("Mine")
    with pytest.raises(api.ApiError, match="outside the project folder"):
        session.save_project("../mine.osmodel")
    with pytest.raises(api.ApiError, match="outside the project folder"):
        session.export_file("../report.html")
    assert session.list_projects()["projects"] == []


def test_custom_code_and_records_are_not_written(session: Session) -> None:
    session.new_project("Mine")
    for collection in ("custom_commands", "ground_motions"):
        with pytest.raises(api.ApiError, match="only be changed in the application"):
            session.add_items(collection, [{"name": "x"}])
        with pytest.raises(api.ApiError, match="only be changed in the application"):
            session.update_items(collection, [{"id": 1}])
        assert collection not in session.describe_items()


def test_read_only_writes_nothing(tmp_path: Path) -> None:
    session = Session(tmp_path, read_only=True)
    session.new_project("Mine")
    with pytest.raises(api.ApiError, match="read-only"):
        session.save_project("mine.osmodel")
    with pytest.raises(api.ApiError, match="read-only"):
        session.export_file("mine.html")
    with pytest.raises(api.ApiError, match="read-only"):
        session.run_analysis(save_results=True)
    assert list(tmp_path.iterdir()) == []


def test_unsaved_changes_are_not_dropped_silently(session: Session) -> None:
    session.new_project("First")
    with pytest.raises(api.ApiError, match="not saved"):
        session.new_project("Second")
    session.save_project("first.osmodel")
    session.new_project("Second")
    with pytest.raises(api.ApiError, match="already exists"):
        session.save_project("first.osmodel")
    session.new_project("Third", discard_changes=True)
    assert session.list_projects()["projects"] == ["first.osmodel"]


def test_it_says_what_is_missing(session: Session) -> None:
    with pytest.raises(api.ApiError, match="No project is open"):
        session.project_summary()
    session.new_project("Mine")
    with pytest.raises(api.ApiError, match="run_analysis"):
        session.get_results("DEAD")


def test_every_tool_is_a_described_method_and_every_method_a_tool() -> None:
    names = [*server.READING, *server.EDITING, *server.WRITING]
    assert len(names) == len(set(names))
    methods = {
        name
        for name, member in vars(Session).items()
        if not name.startswith("_") and inspect.isfunction(member)
    }
    assert set(names) == methods - {"close"}
    assert set(server.WAITING) <= set(names)
    for name in names:
        assert inspect.getdoc(getattr(Session, name)), name


# ── the text that connects it ────────────────────────────────────────
def test_each_client_gets_the_form_it_reads(tmp_path: Path) -> None:
    folder = tmp_path / "my projects"
    command = assistant_config.server_command(folder, read_only=True)
    assert command[-3:] == ["--folder", str(folder), "--read-only"]
    for client, outer in (("claude_desktop", "mcpServers"), ("other", "mcpServers")):
        entry = json.loads(assistant_config.client_text(client, folder, read_only=True))
        assert entry[outer]["opensees-studio"] == {"command": command[0], "args": command[1:]}
    code = json.loads(assistant_config.client_text("vscode", folder))
    assert code["servers"]["opensees-studio"]["type"] == "stdio"
    line = assistant_config.client_text("claude_code", folder)
    assert line.startswith("claude mcp add --transport stdio opensees-studio --scope user -- ")
    assert f"'{folder}'" in line or f'"{folder}"' in line


def test_a_bundle_is_its_own_server(monkeypatch: pytest.MonkeyPatch) -> None:
    assert child_cli.assistant_command() == [sys.executable, "-m", "opensees_studio.assistant"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert child_cli.assistant_command() == [sys.executable, "--assistant"]
    monkeypatch.setenv("APPIMAGE", "/home/me/OpenSeesStudio.AppImage")
    assert child_cli.assistant_command() == ["/home/me/OpenSeesStudio.AppImage", "--assistant"]


def test_the_server_needs_a_folder_that_exists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert server.main(["--folder", str(tmp_path / "nowhere")]) == server.EXIT_USAGE
    captured = capsys.readouterr()
    assert "There is no folder" in captured.err
    assert captured.out == ""
