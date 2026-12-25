"""The MCP server: the methods of :class:`~opensees_studio.assistant.session.Session` as tools.

An assistant that speaks the Model Context Protocol (Claude Desktop, Claude Code,
VS Code, Cursor…) starts this program itself and talks to it over standard input and
output; nothing listens on the network. The ``mcp`` package is the ``assistant`` extra,
part of the desktop install.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from opensees_studio import __version__
from opensees_studio.assistant.session import INSTRUCTIONS, Session, as_text

if TYPE_CHECKING:
    from mcp.server import MCPServer

EXIT_USAGE = 2

#: Tools that only read: the client may run them without asking the user.
READING = (
    "list_projects",
    "project_summary",
    "describe_items",
    "get_items",
    "find_steel_shapes",
    "check_model",
    "analysis_status",
    "get_results",
    "member_forces",
    "reaction_totals",
    "check_design",
    "material_quantities",
)
#: Tools that change the project in memory; nothing is on disk until it is saved.
EDITING = (
    "open_project",
    "new_project",
    "add_items",
    "update_items",
    "remove_items",
    "undo",
    "add_section",
    "add_load_case",
    "add_loads",
    "add_code_combinations",
    "create_building",
    "create_warehouse",
    "run_analysis",
)
#: Tools that wait for the solver: they do not hold the others back (each of those says
#: that an analysis is running), so that the one that cancels it gets through.
WAITING = ("run_analysis", "analysis_status")
#: Tools that write files in the folder: left out of a read-only connection.
WRITING = ("save_project", "export_file")


def _tool(session: Session, name: str) -> Callable[..., str]:
    """The method ``name``, one call at a time, its refusals as errors the model reads."""
    from mcp.server.mcpserver.exceptions import ToolError

    from opensees_studio.api import AnalysisError

    method = getattr(session, name)

    @functools.wraps(method)
    def call(*args: Any, **kwargs: Any) -> str:
        try:
            with contextlib.nullcontext() if name in WAITING else session.lock:
                return as_text(method(*args, **kwargs))
        except (ValueError, LookupError, OSError, AnalysisError) as exc:
            raise ToolError(str(exc)) from exc

    call.__annotations__ = {**method.__annotations__, "return": "str"}
    return call


def build_server(session: Session) -> MCPServer[Any]:
    """The server with every tool ``session`` allows."""
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations

    server: MCPServer[Any] = MCPServer(
        "opensees-studio",
        title="OpenSees Studio",
        version=__version__,
        instructions=INSTRUCTIONS,
        log_level="WARNING",
    )
    names = [*READING, *EDITING, *(() if session.read_only else WRITING)]
    for name in names:
        hints = ToolAnnotations(
            read_only_hint=name in READING,
            destructive_hint=name in ("remove_items", *WRITING),
            open_world_hint=False,
        )
        server.tool(name=name, annotations=hints, structured_output=False)(_tool(session, name))
    return server


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m opensees_studio.assistant",
        description="MCP server that lets an AI assistant work on the projects of a folder.",
    )
    parser.add_argument(
        "--folder", required=True, help="the only folder it reads and writes files in"
    )
    parser.add_argument(
        "--read-only", action="store_true", help="open, solve and check, but write no files"
    )
    return parser.parse_args(argv)


def _open_standard_streams() -> None:
    """Give Python its standard streams back where it has none.

    A windowed bundle on Windows starts with ``sys.stdin`` and ``sys.stdout`` at None,
    though the client's pipes are there as descriptors 0 to 2.
    """
    for name, fd, mode in (("stdin", 0, "r"), ("stdout", 1, "w"), ("stderr", 2, "w")):
        if getattr(sys, name) is None:
            with contextlib.suppress(OSError):
                setattr(sys, name, os.fdopen(fd, mode, encoding="utf-8", closefd=False))


def main(argv: list[str] | None = None) -> int:
    _open_standard_streams()
    args = _parse_args(argv)
    folder = Path(args.folder).expanduser()
    if not folder.is_dir():
        print(f"There is no folder {folder}.", file=sys.stderr)
        return EXIT_USAGE
    try:
        import mcp.server  # noqa: F401
    except ImportError:
        print(
            "The AI assistant server needs the 'mcp' package: "
            'pip install "mcp>=2.4,<3" (the assistant extra).',
            file=sys.stderr,
        )
        return EXIT_USAGE
    session = Session(folder, read_only=args.read_only)
    try:
        build_server(session).run("stdio")
    finally:
        session.close()
    return 0
