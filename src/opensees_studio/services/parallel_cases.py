"""Solve the cases of one run in several processes at the same time.

Every case is independent: it builds the model from scratch and runs its own
preloads (``OpenSeesRunner.run``), so the order in which cases are solved, and
the process that solves them, do not reach the results. What this module adds is
that nothing is **shared** while they run:

* one OpenSees per process (its model is global state, so never threads);
* the input is the project file the run started from, which nobody writes;
* each case writes in a folder of its own (``.parallel-<pid>-…/case_<id>``).
  Only this process moves the files to the output folder, one case after another
  in the order they were asked for, once their owner has finished them; a case
  cut short never leaves a file there;
* the manifest and the results database are written by this process alone.

The workers are the analysis CLI itself (``run.py --worker``): each loads the
project once, reads case ids from its stdin and answers with the CLI's own
protocol lines. The longest cases go first, and a worker gets the next one as
soon as it is free. A closed stdin with no :data:`QUIT` before it means this
process died, and the worker ends too.

No Qt, no OpenSeesPy.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opensees_studio.core.custom_commands import enabled_blocks
from opensees_studio.services import cpu_budget
from opensees_studio.services.child_group import ChildGroup, group_options
from opensees_studio.services.process_alive import process_alive
from opensees_studio.services.result_store import MANIFEST_NAME, is_results_file
from opensees_studio.services.stderr_tail import StderrTail

#: What a worker reads on stdin when there are no more cases.
QUIT = "quit"

#: Prefix of the working folder inside the output folder, before the process id.
STAGE_PREFIX = ".parallel-"

#: Seconds the workers must save, by :func:`estimated_seconds`, to be worth starting.
WORTH_SECONDS = 1.5

#: Variables that keep the numeric libraries of a worker on one thread: the cores
#: are already taken by the other workers.
ONE_THREAD = {
    name: "1"
    for name in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    )
}

#: Exit codes of the CLI this module returns (``run.py``).
EXIT_OK, EXIT_ANALYSIS_ERROR, EXIT_WORKER_DIED = 0, 2, 255

Emit = Callable[..., None]


# ─────────────────────────── how many ───────────────────────────
def _steps(project: Any, case: Any) -> int:
    """Roughly how many times the case solves the model."""
    kind = str(getattr(case, "type", ""))
    if kind == "InfluenceLine":
        return 200
    if kind in ("ResponseSpectrum", "Buckling", "Modal"):
        return 20
    if kind == "IDA":
        record = next((c for c in project.analyses if c.id == case.transient_case_id), None)
        return 10 * (_steps(project, record) if record is not None else 1000)
    if kind == "Staged":
        return sum(int(stage.n_steps) for stage in case.stages)
    return int(getattr(case, "n_steps", 1) or 1)


def _dof(project: Any) -> int:
    return len(project.nodes) * int(project.ndf)


def estimated_seconds(project: Any, case: Any) -> float:
    """A rough time for ``case``: it orders the queue and rules out tiny runs.

    The coefficients come from timing the examples; being wrong costs time, never
    a result.
    """
    return _dof(project) * (3e-4 + 5e-5 * _steps(project, case))


def estimated_memory(project: Any, cases: Sequence[Any]) -> int:
    """Bytes one worker may need: the interpreter plus the largest system matrix."""
    banded = any(
        str(getattr(case, "system", "BandGeneral")).startswith(("Band", "Profile", "Full"))
        for case in cases
    )
    return int(150e6 + _dof(project) * (100e3 if banded else 25e3))


def plan_workers(project: Any, cases: Sequence[Any], requested: int) -> tuple[int, str]:
    """``(workers, why)``: how many processes solve ``cases``; 1 is one after another.

    ``why`` is the log line when something other than the request decided.
    """
    ids = [case.id for case in cases]
    workers = min(requested, len(cases))
    if workers <= 1 or len(set(ids)) != len(ids):
        return 1, ""
    if enabled_blocks(project.custom_commands):
        return 1, (
            "Cases run one after another: the project's custom Python blocks may "
            "write to files the cases would share."
        )
    times = [estimated_seconds(project, case) for case in cases]
    if sum(times) - max(max(times), sum(times) / workers) < WORTH_SECONDS:
        return 1, ""
    fitting = cpu_budget.fit_memory(workers, estimated_memory(project, cases))
    if fitting < workers:
        return fitting, f"Free memory limits the run to {fitting} case(s) at a time."
    return workers, ""


# ─────────────────────────── the run ───────────────────────────
class _Terminated(BaseException):
    """SIGTERM: the caller cancelled the run."""


@contextmanager
def _sigterm_raises() -> Iterator[None]:
    """Turn SIGTERM into :class:`_Terminated`, so the workers are ended on the way out."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def _raise(_signal: int, _frame: object) -> None:
        raise _Terminated

    previous = signal.signal(signal.SIGTERM, _raise)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


@dataclass(eq=False)
class _Worker:
    """One worker process and the case it is solving."""

    process: subprocess.Popen[str]
    case: Any = None
    reported_error: bool = False
    logs: list[dict[str, Any]] = field(default_factory=list)
    stderr: StderrTail = field(default_factory=StderrTail)
    readers: list[threading.Thread] = field(default_factory=list)

    def send(self, line: str) -> None:
        # A worker that has just died is noticed on its stdout, not here.
        with suppress(OSError):
            assert self.process.stdin is not None
            self.process.stdin.write(line + "\n")
            self.process.stdin.flush()


def _remove_abandoned_stages(out_dir: Path) -> None:
    """Drop the working folders of runs whose process is gone."""
    for folder in out_dir.glob(f"{STAGE_PREFIX}*"):
        pid = folder.name.removeprefix(STAGE_PREFIX).split("-")[0]
        if pid.isdigit() and not process_alive(int(pid)):
            shutil.rmtree(folder, ignore_errors=True)


def case_folder(stage: Path, case_id: int) -> Path:
    """The folder only the worker that solves ``case_id`` writes to."""
    return stage / f"case_{case_id}"


def _publish(folder: Path, entry: dict[str, Any], out_dir: Path) -> None:
    """Move a finished case's files to the output folder, whole files only."""
    for name in entry["files"]:
        path = folder / name
        if not is_results_file(path):
            raise RuntimeError(
                f"The results file of case '{entry['case_name']}' is missing or damaged."
            )
    for source in sorted(folder.rglob("*")):
        relative = source.relative_to(folder)
        if source.is_dir() or relative.as_posix() == MANIFEST_NAME:
            continue
        target = out_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)


class _Run:
    """Hands the cases to the workers and collects what they answer."""

    def __init__(
        self, emit: Emit, command: list[str], cases: Sequence[Any], workers: int, stage: Path
    ) -> None:
        self._emit = emit
        self._command = [*command, "--out", str(stage)]
        self._pending = deque(cases)
        self._count = workers
        self._events: queue.SimpleQueue[tuple[_Worker, str | None]] = queue.SimpleQueue()
        self._stderr_lock = threading.Lock()
        self._children = ChildGroup()
        #: Manifest entry per finished case id.
        self.entries: dict[int, dict[str, Any]] = {}

    def solve(self) -> int:
        """Run every case; the exit code of the run. No worker is left when it returns."""
        try:
            alive = 0
            for _ in range(self._count):
                self._next_case(self._start())
                alive += 1
            while alive:
                worker, line = self._events.get()
                if line is None:
                    alive -= 1
                    code = self._ended(worker)
                else:
                    code = self._answer(worker, line)
                if code != EXIT_OK:
                    return code
            return EXIT_OK
        finally:
            self._children.kill_all()

    def _start(self) -> _Worker:
        process = subprocess.Popen(
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, **ONE_THREAD, "PYTHONUNBUFFERED": "1"},
            **group_options(),
        )
        self._children.add(process)
        worker = _Worker(process)
        for target in (self._read_stdout, self._read_stderr):
            thread = threading.Thread(target=target, args=(worker,), daemon=True)
            worker.readers.append(thread)
            thread.start()
        return worker

    def _read_stdout(self, worker: _Worker) -> None:
        assert worker.process.stdout is not None
        for line in worker.process.stdout:
            self._events.put((worker, line))
        self._events.put((worker, None))

    def _read_stderr(self, worker: _Worker) -> None:
        """Pass the solver's own output on, whole lines at a time."""
        assert worker.process.stderr is not None
        for line in worker.process.stderr:
            worker.stderr.feed(line.encode("utf-8", errors="replace"))
            with self._stderr_lock:
                sys.stderr.write(line)

    def _next_case(self, worker: _Worker) -> None:
        worker.case = self._pending.popleft() if self._pending else None
        worker.logs = []
        worker.send(QUIT if worker.case is None else str(worker.case.id))

    def _answer(self, worker: _Worker, line: str) -> int:
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            payload = {"type": "log", "message": line.strip()}
        kind = payload.get("type")
        if kind == "log":
            # Kept until the case ends, so the log of one case reads in one piece.
            worker.logs.append(payload)
        elif kind == "case_finished":
            if worker.case is None or payload.get("case_id") != worker.case.id:
                self._emit(
                    type="error",
                    message=f"A worker answered with a case it was not given: {line.strip()}",
                    traceback="",
                )
                return EXIT_ANALYSIS_ERROR
            self._flush_logs(worker)
            entry = {k: v for k, v in payload.items() if k != "type"}
            self.entries[worker.case.id] = entry
            self._emit(**payload)
            self._next_case(worker)
        elif kind == "error":
            worker.reported_error = True
            self._flush_logs(worker)
            self._emit(**payload)
        else:
            self._emit(**payload)
        return EXIT_OK

    def _flush_logs(self, worker: _Worker) -> None:
        for payload in worker.logs:
            self._emit(**payload)
        worker.logs = []

    def _ended(self, worker: _Worker) -> int:
        """A worker's stdout closed: the end of its work, or its death."""
        code = worker.process.wait()
        if code == EXIT_OK and worker.case is None:
            return EXIT_OK
        self._children.kill_all()
        self._flush_logs(worker)
        # Last on stderr, so the report shows the case that failed, not its neighbours.
        for thread in worker.readers:
            thread.join(timeout=5)
        with self._stderr_lock:
            sys.stderr.write("\n" + worker.stderr.text() + "\n")
            sys.stderr.flush()
        if worker.reported_error:
            return EXIT_ANALYSIS_ERROR
        name = f"case '{worker.case.name}'" if worker.case is not None else "the last case"
        self._emit(
            type="error",
            message=(
                f"The process solving {name} died (exit code {code}): a hard exit inside "
                "the solver, or not enough memory for so many cases at a time "
                "(Options → Solver)."
            ),
            traceback="",
        )
        return EXIT_WORKER_DIED


def run_parallel(
    emit: Emit, command: list[str], project: Any, cases: Sequence[Any], workers: int, out_dir: Path
) -> tuple[list[dict[str, Any]], int]:
    """Solve ``cases`` with ``workers`` processes started with ``command``.

    Returns the manifest entries of the finished cases, in the order of
    ``cases`` however they ended, and the exit code. The first case that fails
    ends the run, as it does one after another.
    """
    _remove_abandoned_stages(out_dir)
    emit(type="parallel", workers=workers, total=len(cases))
    emit(type="log", message=f"Solving {len(cases)} cases, {workers} at a time.")
    longest_first = sorted(cases, key=lambda c: estimated_seconds(project, c), reverse=True)
    stage = Path(tempfile.mkdtemp(prefix=f"{STAGE_PREFIX}{os.getpid()}-", dir=out_dir))
    try:
        with _sigterm_raises():
            run = _Run(emit, command, longest_first, workers, stage)
            code = run.solve()
            entries = []
            for case in cases:
                entry = run.entries.get(case.id)
                if entry is not None:
                    _publish(case_folder(stage, case.id), entry, out_dir)
                    entries.append(entry)
            return entries, code
    except _Terminated:
        raise SystemExit(128 + signal.SIGTERM) from None
    except (OSError, RuntimeError) as exc:
        emit(type="error", message=str(exc), traceback="")
        return [], EXIT_ANALYSIS_ERROR
    finally:
        shutil.rmtree(stage, ignore_errors=True)
