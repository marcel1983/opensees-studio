"""A modal case's stiffness factor scales the frames' stiffness, not the mass."""

from __future__ import annotations

import math

import pytest

pytest.importorskip("openseespy")

from opensees_studio.services.opensees_runner import OpenSeesRunner
from tests.integration._synthetic import grid_frame


def test_a_stiffness_factor_lengthens_every_period_by_its_root() -> None:
    project = grid_frame(2, 2, 2, n_modes=3)
    full = project.analyses[0]
    reduced = full.model_copy(update={"stiffness_factor": 0.8})
    t_full = OpenSeesRunner(project).run(full).periods
    t_reduced = OpenSeesRunner(project).run(reduced).periods
    assert list(t_reduced) == pytest.approx([t / math.sqrt(0.8) for t in t_full], rel=1e-6)
    # The project itself keeps its stiffness.
    assert list(OpenSeesRunner(project).run(full).periods) == pytest.approx(list(t_full))


def _preloaded(p_delta: bool) -> tuple[list[float], list[float]]:
    from opensees_studio.core import LinearTimeSeries, NodalLoad, PlainLoadPattern
    from opensees_studio.core.analysis import StaticCase

    project = grid_frame(1, 1, 3, n_modes=3)
    # Ten times the weight of the floor masses at every joint: a heavy gravity load.
    loads = [
        NodalLoad(node_id=n.id, forces=(0.0, 0.0, -10 * 2500.0 * 9.81, 0.0, 0.0, 0.0))
        for n in project.nodes
        if n.coords[2] > 0
    ]
    project.time_series = [LinearTimeSeries(id=1)]
    project.load_patterns = [
        PlainLoadPattern(id=1, name="Gravity", time_series_id=1, nodal_loads=loads)
    ]
    gravity = StaticCase(id=3, name="Gravity", pattern_ids=[1], p_delta=p_delta)
    plain = project.analyses[0]
    loaded = plain.model_copy(update={"id": 4, "preload_case_ids": [3]})
    project.analyses = [plain, gravity, loaded]
    return (
        list(OpenSeesRunner(project).run(plain).periods),
        list(OpenSeesRunner(project).run(loaded).periods),
    )


def test_a_p_delta_preload_softens_the_modes() -> None:
    plain, loaded = _preloaded(p_delta=True)
    # Compression takes stiffness away: every sway mode is longer.
    assert all(t_loaded > t * 1.01 for t, t_loaded in zip(plain, loaded, strict=True))


def test_a_first_order_preload_leaves_the_modes_alone() -> None:
    plain, loaded = _preloaded(p_delta=False)
    assert loaded == pytest.approx(plain, rel=1e-9)


def _spectrum_of(p_delta: bool | None) -> tuple[object, float]:
    """The X spectrum of a preloaded frame (``None``: no preload), and its gravity load."""
    from opensees_studio.core import LinearTimeSeries, NodalLoad, PlainLoadPattern, ResponseSpectrum
    from opensees_studio.core.analysis import ResponseSpectrumCase, StaticCase

    project = grid_frame(1, 1, 3, n_modes=6)
    weight = 10 * 2500.0 * 9.81
    loads = [
        NodalLoad(node_id=n.id, forces=(0.0, 0.0, -weight, 0.0, 0.0, 0.0))
        for n in project.nodes
        if n.coords[2] > 0
    ]
    project.time_series = [LinearTimeSeries(id=1)]
    project.load_patterns = [
        PlainLoadPattern(id=1, name="Gravity", time_series_id=1, nodal_loads=loads)
    ]
    project.spectra = [
        ResponseSpectrum(id=1, name="flat", periods=[0.01, 100.0], accelerations=[3.0, 3.0])
    ]
    modal = project.analyses[0]
    if p_delta is not None:
        modal = modal.model_copy(update={"preload_case_ids": [3]})
    rs = ResponseSpectrumCase(id=4, name="RS X", modal_case_id=1, spectrum_id=1, direction=1)
    project.analyses = [
        modal,
        StaticCase(id=3, name="Gravity", pattern_ids=[1], p_delta=bool(p_delta)),
        rs,
    ]
    return OpenSeesRunner(project).run(rs), weight * len(loads)


def test_a_spectrum_on_a_first_order_preload_is_the_spectrum_alone() -> None:
    plain, _ = _spectrum_of(None)
    loaded, _ = _spectrum_of(False)
    for eid, force in plain.element_forces.items():  # type: ignore[attr-defined]
        assert loaded.element_forces[eid] == pytest.approx(force, rel=1e-6, abs=1e-6)  # type: ignore[attr-defined]
    for nid, reaction in plain.node_reaction.items():  # type: ignore[attr-defined]
        assert loaded.node_reaction[nid] == pytest.approx(reaction, rel=1e-6, abs=1e-6)  # type: ignore[attr-defined]


def test_a_spectrum_on_a_p_delta_preload_takes_its_stiffness_not_its_load() -> None:
    plain, gravity = _spectrum_of(None)
    loaded, _ = _spectrum_of(True)
    moment = max(abs(f[4]) for f in plain.element_forces.values())  # type: ignore[attr-defined]
    moment_loaded = max(abs(f[4]) for f in loaded.element_forces.values())  # type: ignore[attr-defined]
    assert moment_loaded > moment * 1.01
    # The vertical reactions are the earthquake's, not the gravity load's.
    vertical = sum(abs(r[2]) for r in loaded.node_reaction.values())  # type: ignore[attr-defined]
    assert vertical < 0.5 * gravity
