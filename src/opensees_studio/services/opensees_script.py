"""Export a project as a plain OpenSeesPy script.

The GUI never writes Tcl or Python by hand: :class:`OpenSeesRunner` translates
the model into ``ops.*`` calls and executes them. This module reuses that
translator with a recorder standing in for OpenSeesPy, so the exported script
is **the same command sequence the solver would be given** — not a second
implementation that can drift from it.

What the script contains:

- the model, exactly what :meth:`OpenSeesRunner.build` emits;
- when a case is selected, the case's patterns, its analysis setup
  (system, numberer, constraints, test, algorithm, integrator, and Rayleigh
  damping) and its step protocol, recorded by dry-running the case.

Everything that only *reads* results (``nodeDisp``, ``eleForce``, …) is left
out: the script builds and runs the model, it does not harvest diagrams.

A static case with P-Delta or a stiffness factor runs on a copy of the model
(``opensees_runner.case_model``), and the script is built from that same copy.

The transient case is the one that cannot be dry-run: its run writes recorder
files and reads them back, which a recorder standing in for OpenSees cannot
produce. Its preloads and setup are recorded the same way, in the runner's
order; what needs the solver's answers (the eigenvalues of mode-1 Rayleigh
damping) and the step loop are written as code.
``tests/integration/test_script_parity.py`` and ``test_script_parity_cases.py``
run the generated script and compare the numbers with the runner's.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from opensees_studio.core import Project
from opensees_studio.core.analysis import TransientCase, test_args
from opensees_studio.core.modal import SOLVER_AUTO, free_dof_count, resolve_modal_solver
from opensees_studio.services.opensees_runner import (
    OpenSeesRunner,
    _transient_eigen_modes,
    case_model,
)

#: Calls that read results. They are part of a run, not of a model script, and
#: the recorder answers them with benign values so the runner's extraction code
#: can finish.
READ_ONLY_CALLS = frozenset(
    {
        "nodeDisp",
        "nodeReaction",
        "nodeVel",
        "nodeAccel",
        "nodeEigenvector",
        "nodeDOFs",
        "eleForce",
        "eleResponse",
        "eleNodes",
        "getTime",
        "getNodeTags",
        "getEleTags",
        "version",
    }
)

_HEADER = '''"""OpenSees model exported by OpenSees Studio {version}.

{provenance}

This is plain OpenSeesPy: ``python {filename}`` builds the model{and_runs}.
It is the same command sequence the application gives the solver, with the
result extraction removed.
"""

import openseespy.opensees as ops

'''


def _literal(value: Any) -> str:
    """A Python literal for ``value``, including NumPy scalars and arrays."""
    if isinstance(value, np.ndarray):
        return "[" + ", ".join(_literal(v) for v in value.tolist()) + "]"
    if isinstance(value, np.generic):
        return _literal(value.item())
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_literal(v) for v in value) + "]"
    return repr(value)


class _CallRecorder:
    """Stands in for ``openseespy.opensees`` and records calls as source lines.

    Anything in :data:`READ_ONLY_CALLS` is answered instead of recorded:
    ``analyze`` reports success so the runner's step loop runs to the end, an
    ``eigen`` call returns the right number of eigenvalues, and the result
    readers return zeros.
    """

    def __init__(self) -> None:
        self.lines: list[str] = []

    def __getattr__(self, name: str) -> Any:
        def _call(*args: Any, **kwargs: Any) -> Any:
            if name not in READ_ONLY_CALLS:
                rendered = ", ".join(
                    [
                        *(_literal(a) for a in args),
                        *(f"{k}={_literal(v)}" for k, v in kwargs.items()),
                    ]
                )
                if name == "analyze":
                    # A step that does not converge stops the script, as it
                    # stops the run, instead of going on from a wrong state.
                    self.lines += [
                        f"if ops.analyze({rendered}) != 0:",
                        '    raise RuntimeError("the analysis step did not converge")',
                    ]
                else:
                    self.lines.append(f"ops.{name}({rendered})")
            return _return_value(name, args)

        return _call


def _return_value(name: str, args: tuple[Any, ...]) -> Any:
    """What a read-only or control call has to return for the runner to go on."""
    if name == "analyze":
        return 0  # "converged": the step loop has to run to the end
    if name == "eigen":
        modes = next((a for a in reversed(args) if isinstance(a, int)), 1)
        return [1.0] * modes
    if name in ("eleForce", "eleResponse"):
        return []
    if name in READ_ONLY_CALLS:
        return 0.0
    return None


def _analysis_block(project: Project, case: Any) -> list[str]:
    """The recorded analysis commands for ``case``, transient included."""
    recorder = _CallRecorder()
    runner = OpenSeesRunner(project, ops_module=recorder)

    if isinstance(case, TransientCase):
        return _transient_block(project, case, runner, recorder)

    # ``run`` builds the model first, so the analysis part is everything after
    # the model's own line count (the build is deterministic).
    model_lines = len(_record_model(project, case))
    runner.run(case)
    return recorder.lines[model_lines:]


def _transient_block(
    project: Project, case: TransientCase, runner: OpenSeesRunner, recorder: _CallRecorder
) -> list[str]:
    """A transient case in the order ``_run_transient_staged`` runs it.

    It cannot be dry-run (see the module docstring), so the parts that need the
    solver's answers are written as code: the preloads run and are locked first,
    then the eigenvalues the damping needs (on the preloaded state), then the
    removed patterns, the case's patterns and setup, the mode-1 Rayleigh
    coefficient computed from those eigenvalues, and the step loop with the
    runner's fallback algorithms.
    """
    runner._run_preload_sequence(case)
    lines = list(recorder.lines)
    n_eigen = _transient_eigen_modes(case, project)
    damping = case.rayleigh_mode1_damping
    if n_eigen is not None:
        solver, _reason = resolve_modal_solver(SOLVER_AUTO, free_dof_count(project), n_eigen)
        lines.append(f"_eigenvalues = ops.eigen({_literal('-' + solver)}, {n_eigen})")
        if damping is not None:
            lines += [
                "if _eigenvalues[0] <= 0.0:",
                '    raise RuntimeError("first eigenvalue <= 0: no mode-1 Rayleigh damping")',
            ]
        if case.modal_damping is not None:
            lines.append(f"ops.modalDamping({_literal(float(case.modal_damping))})")
    recorder.lines = []
    for pid in case.remove_patterns or []:
        recorder.remove("loadPattern", pid)
    runner._emit_patterns_for_case(case.pattern_ids)
    runner._setup_analysis(case)
    lines += recorder.lines
    if damping is not None:
        alpha = _literal(float(case.rayleigh_alpha_m))
        lines.append(
            f"ops.rayleigh({alpha}, 0.0, 0.0, "
            f"2.0 * {_literal(float(damping))} / _eigenvalues[0] ** 0.5)"
        )
    # ``analyze(1)`` alone is ambiguous for a transient analysis (OpenSees
    # rejects it with "insufficient args: analyze numIncr deltaT"), so each
    # step carries the case's dt, exactly as the runner's loop does.
    dt = _literal(case.dt)
    test = ", ".join(_literal(a) for a in (case.test, *test_args(case.test, case.tolerance, 1000)))
    test_back = ", ".join(
        _literal(a) for a in (case.test, *test_args(case.test, case.tolerance, case.max_iter))
    )
    algorithm = ", ".join(_literal(a) for a in (case.algorithm, *case.algorithm_args))
    return [
        *lines,
        f"for _step in range({case.n_steps}):",
        f"    _status = ops.analyze(1, {dt})",
        "    if _status != 0:",
        f"        ops.test({test})",
        "        ops.algorithm('Newton', '-initial')",
        f"        _status = ops.analyze(1, {dt})",
        "        if _status != 0:",
        "            ops.algorithm('Broyden', 8)",
        f"            _status = ops.analyze(1, {dt})",
        "        if _status != 0:",
        "            ops.algorithm('NewtonLineSearch', 0.8)",
        f"            _status = ops.analyze(1, {dt})",
        f"        ops.test({test_back})",
        f"        ops.algorithm({algorithm})",
        "    if _status != 0:",
        '        print(f"Stopped at step {_step + 1}: no convergence, even with the fallbacks.")',
        "        break",
    ]


def _record_model(project: Project, case: Any | None = None) -> list[str]:
    """The model commands, exactly what ``build()`` emits for ``case``.

    A static case with P-Delta or a stiffness factor runs on a copy of the
    model (``case_model``), and so does its script: ``runner.run`` in
    :func:`_analysis_block` builds that same copy.
    """
    recorder = _CallRecorder()
    model = case_model(project, case)[0] if case is not None else project
    OpenSeesRunner(model, ops_module=recorder).build(case)
    return recorder.lines


def case_label(case: Any) -> str:
    """``#3 Transient 'Sine-Gust-2s'`` — how a case is named in the UI."""
    return f"#{case.id} {case.type} {case.name!r}"


def export_script(
    project: Project,
    case: Any | None = None,
    *,
    version: str = "",
    filename: str = "model.py",
) -> str:
    """Return ``project`` as a runnable OpenSeesPy script.

    Args:
        project: The model to export.
        case: An analysis case to append, or None for the model alone.
        version: Application version for the provenance header.
        filename: Name to suggest in the header's run instructions.

    Returns:
        The script source, ending in a newline.
    """
    model_lines = _record_model(project, case)
    lines = list(model_lines)

    if case is not None:
        block = _analysis_block(project, case)
        lines += [
            "",
            # ASCII only: the script is downloaded, opened in whatever editor
            # the user has and written by tools whose default encoding on
            # Windows is cp1252 — a box-drawing rule here made `write_text`
            # raise UnicodeEncodeError there (CI, Windows, 2026-10-10).
            f"# --- Analysis: case {case_label(case)} ---",
            "# Setup and step protocol as the application runs them.",
            *block,
        ]

    meta = project.meta
    units = getattr(getattr(meta, "units", None), "value", None) or "as modelled"
    provenance = "\n".join(
        [
            f"Project: {meta.name or '(unnamed)'}",
            f"Units:   {units}",
            f"Model:   {len(project.nodes)} nodes, {len(project.elements)} elements, "
            f"ndm={project.ndm}, ndf={project.ndf}",
            f"Case:    {case_label(case) if case is not None else 'model only'}",
        ]
    )
    header = _HEADER.format(
        version=version or "(unknown version)",
        provenance=provenance,
        filename=filename,
        and_runs=" and runs the case above" if case is not None else "",
    )
    return header + "\n".join(lines) + "\n"
