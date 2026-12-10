"""Design → U-Frames on the pedestrian bridge example (AASHTO Guide 7.1, Design Example)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("openseespy.opensees")

from opensees_studio.core.units import UnitSystem, force_scale, length_scale
from opensees_studio.services import load_project
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.u_frames import UFrameError, role_members, u_frame_report

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "footbridge_72ft.osmodel"


def _solved(rotate_verticals: bool):  # type: ignore[no-untyped-def]
    project = load_project(EXAMPLE)
    if rotate_verticals:
        verticals = set(role_members(project)["verticals"])
        for element in project.elements:
            if element.id in verticals:
                element.local_axis_angle = 90.0
    results = {
        case.id: OpenSeesRunner(project).run(case)
        for case in project.analyses
        if case.type == "Static"
    }
    return project, results


def test_the_design_example_with_its_vertical_orientation() -> None:
    # The Guide's example bends the HSS5x3x5/16 verticals about their strong
    # axis (Ic = 12.6 in4) with h = 54 in, b = 126 in, Ib = 30.8 in4: C = 2.863
    # kip/in, K = 1.47 at 134.57 kip, Hf = 0.91 kip; end post 0.01 x 34.27.
    project, results = _solved(rotate_verticals=True)
    kip = force_scale(UnitSystem.US_IN_KIP, project.meta.units)
    inch = length_scale(UnitSystem.US_IN_KIP, project.meta.units)
    report = u_frame_report(project, results, height=54.0 * inch)
    assert report.panels == 12
    assert report.width / inch == pytest.approx(126.0)
    assert len(report.verticals) == 22
    for vertical in report.verticals:
        assert vertical.stiffness / (kip / inch) == pytest.approx(2.863, abs=0.0005)
    # Rigid U-frames: the chords are within 3 % of the example's pinned truss.
    largest = max(report.verticals, key=lambda v: v.average_compression)
    assert largest.average_compression / kip == pytest.approx(134.57, rel=0.03)
    assert largest.combination == "Strength I"
    assert largest.k == pytest.approx(1.47, rel=0.03)
    assert max(v.force for v in report.verticals) / kip == pytest.approx(0.91, rel=0.03)
    assert largest.moment == pytest.approx(largest.force * 54.0 * inch)
    assert len(report.end_posts) == 4
    for post in report.end_posts:
        assert post.force / kip == pytest.approx(0.34, abs=0.01)
        assert post.force == pytest.approx(0.01 * post.compression)


def test_the_model_as_built_and_the_least_force() -> None:
    project, results = _solved(rotate_verticals=False)
    report = u_frame_report(project, results)
    assert report.verticals
    for vertical in report.verticals:
        # Never under 0.003 of the average compression.
        assert vertical.force >= 0.003 * vertical.average_compression - 1e-9
        assert vertical.force == pytest.approx(
            max(0.01 / vertical.k, 0.003) * vertical.average_compression
        )


def test_without_results_or_groups() -> None:
    project = load_project(EXAMPLE)
    report = u_frame_report(project, {})
    assert not report.verticals and report.notes
    project.groups.clear()
    with pytest.raises(UFrameError):
        u_frame_report(project, {})
