"""Cases solved in parallel: same bytes as one after another, and nothing left behind."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import h5py
import pytest

pytest.importorskip("openseespy.opensees")

from opensees_studio.core.custom_commands import CustomCommandBlock
from opensees_studio.services import cpu_budget, load_project, parallel_cases
from opensees_studio.services.process_alive import process_alive

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"

#: The CLI, but parallel however short the run is.
_ALWAYS = """
import sys
from opensees_studio.services import parallel_cases
parallel_cases.WORTH_SECONDS = -1.0
from opensees_studio.run import main
sys.exit(main())
"""


def _command(example: str, out: Path, workers: int, extra: tuple[str, ...] = ()) -> list[str]:
    path = EXAMPLES / f"{example}.osmodel"
    ids = [str(case.id) for case in load_project(path).analyses]
    return [
        *(sys.executable, "-u", "-c", _ALWAYS, "--project", str(path), "--cases", *ids),
        *("--out", str(out), "--workers", str(workers), *extra),
    ]


def _run(example: str, out: Path, workers: int, env: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
    done = subprocess.run(
        _command(example, out, workers),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        env={**os.environ, **(env or {})},
    )
    return done, [json.loads(line) for line in done.stdout.splitlines()]


def _arrays(path: Path) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    with h5py.File(path, "r") as f:
        f.visititems(
            lambda name, obj: (
                found.__setitem__(name, obj[()].tobytes())
                if isinstance(obj, h5py.Dataset)
                else None
            )
        )
    return found


def _files(out: Path) -> list[str]:
    return sorted(p.relative_to(out).as_posix() for p in out.rglob("*"))


@pytest.mark.slow
@pytest.mark.parametrize(
    "example",
    # Statics, modal and spectrum; two transients with recorders; P-Delta and preloads.
    ["building_3storey_diaphragm", "isolated_portal2d_fp", "ex1a_canti2d", "guyed_mast_30m"],
)
def test_parallel_results_are_the_serial_ones_bit_by_bit(example: str, tmp_path: Path) -> None:
    serial, parallel = tmp_path / "serial", tmp_path / "parallel"
    one, _ = _run(example, serial, 1)
    many, lines = _run(example, parallel, 3)
    assert one.returncode == many.returncode == 0, many.stderr[-2000:]
    assert lines[1]["type"] == "parallel"

    manifests = [json.loads((d / "manifest.json").read_text()) for d in (serial, parallel)]
    assert manifests[0] == manifests[1]  # the order of the cases included
    assert _files(serial) == _files(parallel)  # no working folder left
    for entry in manifests[0]["cases"]:
        for name in entry["files"]:
            assert _arrays(serial / name) == _arrays(parallel / name), (example, name)


def _manifest_cases(out: Path) -> list[dict]:  # type: ignore[type-arg]
    target = out / "manifest.json"
    return json.loads(target.read_text())["cases"] if target.exists() else []


def _worker_pids(parent: int) -> list[int]:
    pids = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if int(fields[1]) == parent:
            pids.append(int(stat.parent.name))
    return pids


@pytest.mark.slow
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_a_worker_that_dies_names_its_case_and_leaves_no_partial_result(tmp_path: Path) -> None:
    child = subprocess.Popen(
        _command("seaoc_v5_e2_smf_dampers", tmp_path, 2),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    assert child.stdout is not None
    lines = []
    for text in child.stdout:
        lines.append(json.loads(text))
        if lines[-1]["type"] == "progress":
            break
    workers = _worker_pids(child.pid)
    os.kill(workers[0], signal.SIGKILL)
    lines += [json.loads(text) for text in child.stdout]
    assert child.wait(timeout=20) == 255
    errors = [line["message"] for line in lines if line["type"] == "error"]
    assert len(errors) == 1 and "died (exit code -9)" in errors[0]
    assert "case '" in errors[0]
    assert not [pid for pid in workers if _running(pid)]
    listed = {name for entry in _manifest_cases(tmp_path) for name in entry["files"]}
    assert {p.name for p in tmp_path.glob("case_*.h5")} == listed
    assert not list(tmp_path.glob(".parallel-*"))


@pytest.mark.slow
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
@pytest.mark.parametrize("how", [signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)])
def test_no_worker_outlives_a_cancelled_run(how: signal.Signals, tmp_path: Path) -> None:
    child = subprocess.Popen(
        _command("seaoc_v5_e2_smf_dampers", tmp_path, 2),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    assert child.stdout is not None
    for line in child.stdout:
        if json.loads(line)["type"] == "progress":
            break
    workers = _worker_pids(child.pid)
    assert len(workers) == 2
    child.send_signal(how)
    child.wait(timeout=20)
    deadline = time.monotonic() + 20
    while any(_running(pid) for pid in workers) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not [pid for pid in workers if _running(pid)]
    assert not list(tmp_path.glob("case_*"))
    if how == signal.SIGTERM:
        assert not list(tmp_path.glob(".parallel-*"))


def _running(pid: int) -> bool:
    """Alive and not a zombie waiting for the container's init."""
    if not process_alive(pid):
        return False
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def test_a_failing_case_ends_the_run_with_its_error(tmp_path: Path) -> None:
    path = EXAMPLES / "ex1a_canti2d.osmodel"
    data = json.loads(path.read_text(encoding="utf-8"))
    static = next(c for c in data["analyses"] if c["type"] == "Static")
    broken = {**static, "algorithm": "Newton", "tolerance": 1e-300, "max_iter": 1, "n_steps": 3}
    override = tmp_path / "override.json"
    override.write_text(json.dumps([broken]), encoding="utf-8")
    out = tmp_path / "out"
    done = subprocess.run(
        _command("ex1a_canti2d", out, 3, ("--case-override", str(override))),
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 2, done.stdout[-2000:]
    errors = [x for x in map(json.loads, done.stdout.splitlines()) if x["type"] == "error"]
    assert len(errors) == 1 and errors[0]["traceback"]
    assert static["id"] not in [entry["case_id"] for entry in _manifest_cases(out)]


# ─────────────────────────── the plan ───────────────────────────
@pytest.fixture
def _roomy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cpu_budget, "available_memory", lambda: 64_000_000_000)


@pytest.mark.usefixtures("_roomy")
def test_the_plan_goes_parallel_only_when_it_pays() -> None:
    long = load_project(EXAMPLES / "seaoc_v5_e2_smf_dampers.osmodel")
    short = load_project(EXAMPLES / "cantilever.osmodel")
    assert parallel_cases.plan_workers(long, long.analyses, 4) == (4, "")
    assert parallel_cases.plan_workers(long, long.analyses, 1) == (1, "")
    assert parallel_cases.plan_workers(long, long.analyses[:1], 4) == (1, "")
    assert parallel_cases.plan_workers(short, short.analyses, 4) == (1, "")


@pytest.mark.usefixtures("_roomy")
def test_custom_python_blocks_run_one_after_another() -> None:
    project = load_project(EXAMPLES / "seaoc_v5_e2_smf_dampers.osmodel")
    project.custom_commands.append(CustomCommandBlock(id=1, name="B", code="pass", enabled=True))
    workers, why = parallel_cases.plan_workers(project, project.analyses, 4)
    assert workers == 1 and "custom Python blocks" in why


def test_little_free_memory_reduces_the_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    project = load_project(EXAMPLES / "seaoc_v5_e2_smf_dampers.osmodel")
    each = parallel_cases.estimated_memory(project, project.analyses)
    monkeypatch.setattr(cpu_budget, "available_memory", lambda: 3 * each)
    workers, why = parallel_cases.plan_workers(project, project.analyses, 4)
    assert workers == 2 and "memory" in why


def test_the_folder_of_a_dead_run_is_removed(tmp_path: Path) -> None:
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    abandoned = tmp_path / f"{parallel_cases.STAGE_PREFIX}{dead.pid}-x"
    ours = tmp_path / f"{parallel_cases.STAGE_PREFIX}{os.getpid()}-x"
    abandoned.mkdir()
    ours.mkdir()
    parallel_cases._remove_abandoned_stages(tmp_path)
    assert not abandoned.exists() and ours.exists()
