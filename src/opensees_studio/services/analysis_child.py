"""One analysis child, started and waited for: the headless way to solve.

The GUI drives the analysis CLI with ``QProcess`` and the batch CLI with a pool;
a script (:mod:`opensees_studio.api`) and the AI assistant server want one call
that starts the child, hands over its protocol lines and returns when it ends.
The child is the same as theirs (:func:`~opensees_studio.child_cli.analysis_cli_command`,
the engine of Options → Solver in its environment), so a hard exit inside OpenSees
never takes the caller down.

No Qt and no OpenSeesPy here.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from opensees_studio.child_cli import analysis_cli_command
from opensees_studio.services.batch import failure_message, parse_line
from opensees_studio.services.child_group import ChildGroup, group_options
from opensees_studio.services.engines import child_environment


@dataclass
class ChildOutcome:
    """How the child ended, and every protocol line it printed."""

    exit_code: int
    lines: list[dict[str, Any]] = field(default_factory=list)
    stderr: str = ""
    timed_out: bool = False
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not (self.timed_out or self.cancelled)

    @property
    def error(self) -> str:
        """Why it failed, in one line; empty when it did not."""
        if self.ok:
            return ""
        if self.timed_out:
            return "The analysis was stopped: it took longer than the time allowed."
        if self.cancelled:
            return "The analysis was cancelled."
        errors = [str(p.get("message", "")) for p in self.lines if p.get("type") == "error"]
        return failure_message(self.exit_code, errors[-1] if errors else "", self.stderr)

    @property
    def log(self) -> list[str]:
        return [str(p.get("message", "")) for p in self.lines if p.get("type") == "log"]


def run_child(
    arguments: Sequence[str],
    *,
    timeout: float | None = None,
    cancel: threading.Event | None = None,
    on_line: Callable[[dict[str, Any]], None] | None = None,
) -> ChildOutcome:
    """Run the analysis CLI with ``arguments`` and wait; ``timeout`` in seconds.

    Setting ``cancel`` from another thread kills the child and what it started.
    The child gets no standard input: a server that talks over its own must not
    share it. Progress lines go to ``on_line`` and are not kept.
    """
    group = ChildGroup()
    cancel = cancel or threading.Event()
    finished = threading.Event()
    expired = threading.Event()
    lines: list[dict[str, Any]] = []
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as stderr:
        child = subprocess.Popen(
            [*analysis_cli_command(), *arguments],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONUNBUFFERED": "1", **child_environment()},
            **group_options(),
        )
        group.add(child)

        def watch() -> None:
            deadline = time.monotonic() + timeout if timeout else None
            while not finished.wait(0.2):
                if deadline is not None and time.monotonic() > deadline:
                    expired.set()
                if expired.is_set() or cancel.is_set():
                    group.kill_all()
                    return

        threading.Thread(target=watch, daemon=True).start()
        try:
            assert child.stdout is not None
            for raw in child.stdout:
                payload = parse_line(raw)
                if payload is None:
                    continue
                if payload.get("type") != "progress":
                    lines.append(payload)
                if on_line is not None:
                    on_line(payload)
            code = child.wait()
        finally:
            finished.set()
            group.kill_all()
        stderr.seek(0)
        tail = stderr.read()[-4000:]
    return ChildOutcome(code, lines, tail, expired.is_set(), cancel.is_set() and code != 0)
