"""Concrete sections that grow until bars can carry the forces, solved with OpenSees."""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import StaticCase
from opensees_studio.core.design.rc_shapes import CircGeometry, RectGeometry
from opensees_studio.core.design.settings import (
    ConcreteDesign,
    ConcreteServiceability,
    DesignSettings,
)
from opensees_studio.core.sections import ElasticSection
from opensees_studio.core.sections.concrete import ConcreteSectionSpec, build_concrete_section
from opensees_studio.services.concrete_autosize import (
    enlarge_sections,
    grown,
    resize_elastic,
    resize_fibre,
    resized_name,
)
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.rc_detail_sections import section_geometry
from opensees_studio.services.verification.design_concrete import aci_beam_project


def _heavier(factor: float):  # type: ignore[no-untyped-def]
    project = aci_beam_project()
    for pattern in project.load_patterns:
        for load in pattern.element_loads:
            load.wy *= factor
    assert isinstance(project.analyses[0], StaticCase)
    return project, {1: OpenSeesRunner(project).run(project.analyses[0])}


@pytest.mark.parametrize("shape", ["rect", "tee", "ell", "circ"])
def test_a_resized_section_is_the_wizard_s_one_of_that_size(shape: str) -> None:
    def built(h: float, b: float):  # type: ignore[no-untyped-def]
        return build_concrete_section(
            ConcreteSectionSpec(shape=shape, h=h, b=b, bf=1.0, hf=0.12, role="beam"),  # type: ignore[arg-type]
            material_id=1,
            section_id=1,
            elastic=True,
        )

    old, wanted = built(0.5, 0.3), built(0.6, 0.35)
    before, after = section_geometry(old.fiber), section_geometry(wanted.fiber)
    assert before is not None and after is not None
    if shape == "ell":  # its flange grows from one face; the new web keeps the edge of the old
        after = grown(grown(before, "beam", 0.1), "column", 0.0)
    fibre = resize_fibre(old.fiber, before, after, "new")
    found = section_geometry(fibre)
    assert found is not None
    assert (found.h, found.b, found.cover) == pytest.approx((after.h, after.b, after.cover))
    assert found.gross_area == pytest.approx(after.gross_area)
    twin = resize_elastic(old.elastic, before, after, "new")
    assert isinstance(twin, ElasticSection)
    if shape != "ell":
        assert (twin.A, twin.Iz, twin.Iy) == pytest.approx(
            (wanted.elastic.A, wanted.elastic.Iz, wanted.elastic.Iy)
        )
        assert pytest.approx(float(wanted.elastic.J), rel=0.02) == twin.J


def test_a_beam_gets_deeper_and_then_wider() -> None:
    beam = RectGeometry(h=0.6, b=0.25, yc=0.0, zc=0.0, cover=0.05)
    assert (grown(beam, "beam", 0.05).h, grown(beam, "beam", 0.05).b) == (0.6, 0.3)
    low = RectGeometry(h=0.5, b=0.25, yc=0.0, zc=0.0, cover=0.05)
    assert grown(low, "beam", 0.05).h == pytest.approx(0.55)
    assert grown(low, "beam", 0.05, max_depth=0.5).b == pytest.approx(0.3)
    column = grown(low, "column", 0.05)
    assert (column.h, column.b) == pytest.approx((0.55, 0.3))
    assert grown(CircGeometry(0.5, 0.0, 0.0, 0.05), "column", 0.05).h == pytest.approx(0.55)


def test_the_size_in_the_name_follows() -> None:
    old = RectGeometry(h=0.5, b=0.25, yc=0.0, zc=0.0, cover=0.05)
    new = RectGeometry(h=0.6, b=0.3, yc=0.0, zc=0.0, cover=0.05)
    assert resized_name("V-1 25x50", old, new) == "V-1 30x60"
    assert resized_name("Beam 250 × 500", old, new) == "Beam 300 × 600"
    assert resized_name("RC 0.25x0.5m 8φ20", old, new) == "RC 0.3x0.6m 8φ20"
    assert resized_name("V-1", old, new) == "V-1"
    round_ = CircGeometry(0.5, 0.0, 0.0, 0.05), CircGeometry(0.6, 0.0, 0.0, 0.05)
    assert resized_name("RC D0.5m 8φ20", *round_) == "RC D0.6m 8φ20"


def test_the_section_of_a_beam_without_layout_grows() -> None:
    project, results = _heavier(3.0)
    found = enlarge_sections(project, results)
    (change,) = found.changes
    assert change.element_ids == [1, 2] and change.new.h > change.old.h
    assert found.report.rows and all(r.status == "OK" for r in found.report.rows)
    # The fibre section and its elastic twin, which links to it by name.
    names = [s.name or "" for s in found.sections()]
    assert names[0] == change.new_name and names[1].startswith(f"{change.new_name} (elastic")
    # The depth allowed is kept, and the project itself is not touched.
    low = enlarge_sections(project, results, max_depth=0.7)
    assert low.changes[0].new.h <= 0.7 and low.changes[0].new.b > change.old.b
    assert project.sections[0].name == change.name


def test_a_beam_that_deflects_too_much_grows_when_asked() -> None:
    project, results = _heavier(1.0)
    assert not enlarge_sections(project, results).changes
    strict = ConcreteServiceability(dead_cases=[1], long_term_divisor=480.0)
    settings = DesignSettings(concrete=ConcreteDesign(serviceability=strict))
    found = enlarge_sections(project, results, settings)
    assert found.changes and found.changes[0].reason == "deflection"


def test_a_section_nothing_can_save_keeps_its_size() -> None:
    project, results = _heavier(60.0)
    found = enlarge_sections(project, results)
    assert not found.changes and found.stuck == ["Beam 300x500"]
