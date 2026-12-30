"""What an AI assistant's settings need to start this program's server.

Help → Connect AI Assistant shows these texts for the user to paste. The command is
this installation's own (:func:`~opensees_studio.child_cli.assistant_command`), so the
desktop bundle needs nothing else installed. Nothing here edits another program's files.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import subprocess
from pathlib import Path

from opensees_studio.child_cli import assistant_command

#: The name the assistant shows the server under.
SERVER_NAME = "opensees-studio"

#: Clients the window writes the text for: key → name.
CLIENTS: dict[str, str] = {
    "claude_desktop": "Claude Desktop",
    "claude_code": "Claude Code",
    "vscode": "VS Code",
    "other": "Cursor and others",
}


def server_available() -> bool:
    """Whether the ``mcp`` package (the ``assistant`` extra) is installed."""
    return importlib.util.find_spec("mcp") is not None


def server_command(folder: str | Path, *, read_only: bool = False) -> list[str]:
    """argv of the server for ``folder``."""
    command = [*assistant_command(), "--folder", str(folder)]
    return [*command, "--read-only"] if read_only else command


def client_text(client: str, folder: str | Path, *, read_only: bool = False) -> str:
    """The text ``client`` (a key of :data:`CLIENTS`) takes: a JSON block or a command."""
    command = server_command(folder, read_only=read_only)
    if client == "claude_code":
        line = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
        return f"claude mcp add --transport stdio {SERVER_NAME} --scope user -- {line}"
    if client not in CLIENTS:
        raise ValueError(f"Unknown client {client!r}.")
    entry: dict[str, object] = {"command": command[0], "args": command[1:]}
    if client == "vscode":
        entry = {"type": "stdio", **entry}
        return json.dumps({"servers": {SERVER_NAME: entry}}, indent=2, ensure_ascii=False)
    return json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2, ensure_ascii=False)
