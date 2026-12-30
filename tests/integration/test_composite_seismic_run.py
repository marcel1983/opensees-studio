"""Strong column and weak beam at the composite columns of a solved portal frame (G3-1)."""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import (
    ElasticBeamColumn,
    ElasticSection,
    LinearTimeSeries,
    NodalLoad,
    Node,
    PlainLoadPattern,
    Project,
    ProjectMeta,
    StaticCase,
    UniformElementLoad,
    UnitSystem,
)
from opensees_studio.core.design.composite_column_model import (
    ColumnSeismic,
    CompositeColumn,
    CompositeColumnSettings,
    SteelBox,
)
from opensees_studio.core.design.composite_model import (
    CompositeBeam,
    CompositeDeck,
    CompositeSettings,
)
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.services.composite_columns import analysis_section, composite_column_check
from opensees_studio.services.memory_tables import MEMORY_SECTIONS
from opensees_studio.services.opensees_runner import OpenSeesRunner

UNITS = UnitSystem.US_IN_KIP
SPAN, HEIGHT = 240.0, 144.0


def _portal(ndm: int = 2, size: float = 16.0) -> tuple[Project, dict]:
    column = CompositeColumn(
        name="CC1",
        box=SteelBox(h=size, b=size, t=0.5),
        fy=50.0,
        fc=5.0,
        wc=0.145 / 1728.0,
        seismic=ColumnSeismic(),
    )
    fixed = (True,) * 6
    beam = ElasticSection(
        id=2, name="W18X50", E=29000.0, A=14.7, Iz=40.1 if ndm == 3 else 800.0,
        Iy=800.0, G=11200.0, J=1.24,
    )  # fmt: skip
    project = Project(
        meta=ProjectMeta(units=UNITS),
        ndm=ndm,
        ndf=6 if ndm == 3 else 3,
        nodes=[
            Node(id=1, coords=(0.0, 0.0, 0.0), restraint=fixed),
            Node(id=2, coords=(0.0, 0.0, HEIGHT)),
            Node(id=3, coords=(SPAN, 0.0, HEIGHT)),
            Node(id=4, coords=(SPAN, 0.0, 0.0), restraint=fixed),
        ],
        sections=[analysis_section(column, section_id=1, units=UNITS, ndm=ndm), beam],
        elements=[
            ElasticBeamColumn(id=1, nodes=(1, 2), section_id=1),
            ElasticBeamColumn(id=2, nodes=(2, 3), section_id=2),
            ElasticBeamColumn(id=3, nodes=(4, 3), section_id=1),
        ],
        time_series=[LinearTimeSeries(id=1)],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                time_series_id=1,
                nodal_loads=[NodalLoad(node_id=2, forces=(30.0, 0.0, -100.0, 0.0, 0.0, 0.0))],
                element_loads=[
                    UniformElementLoad(element_id=2, **{"wz" if ndm == 3 else "wy": -0.1})
                ],
            )
        ],
        analyses=[StaticCase(id=1, name="DEAD", pattern_ids=[1])],
        design=DesignSettings(
            load_sets=[DesignLoadSet(source="case", ref_id=1)],
            p_delta=False,
            composite_columns=CompositeColumnSettings(columns=[column]),
        ),
    )
    return project, {1: OpenSeesRunner(project).run(project.analyses[0])}


@pytest.mark.parametrize("ndm", [2, 3])
def test_moment_ratio_of_a_portal_by_hand(ndm: int) -> None:
    project, results = _portal(ndm)
    report = composite_column_check(project, results)
    assert [j.node_id for j in report.joints] == [2, 3]
    joint = report.joints[0]
    # W18X50, Zx = 101; hinges on the faces of the 16 in. columns.
    hinge = 1.1 * 1.1 * 50.0 * 101.0
    sway = 2.0 * hinge / (SPAN - 16.0) * 8.0
    gravity = joint.beam_moment - hinge - sway
    # 1.2 times the shear of 0.1 kip/in at the joint, about 12 kip less the sway of the load.
    assert 1.2 * 5.0 * 8.0 < gravity < 1.2 * 14.0 * 8.0
    nominal = report.rows[0].strengths.major.nominal  # type: ignore[union-attr]
    assert joint.column_moment == pytest.approx(nominal, rel=1e-3)  # little axial force
    assert joint.status == "OK"
    assert "2 joint(s) for G3-1, 0 not satisfied" in report.seismic_summary()


def test_a_weak_column_fails_and_a_slab_makes_the_beam_stronger() -> None:
    project, results = _portal(size=10.0)
    before = composite_column_check(project, results)
    assert before.joints[0].status == "NG"
    assert project.design is not None
    composite = CompositeSettings(
        decks=[CompositeDeck(name="SLAB", tc=5.0, fc=4.0, wc=0.145 / 1728.0)],
        beams=[
            CompositeBeam(
                element_id=2,
                deck="SLAB",
                orientation="solid",
                spacing_left=120.0,
                spacing_right=120.0,
            )
        ],
    )
    settings = project.design.model_copy(update={"composite": composite})
    after = composite_column_check(project, results, settings)
    assert after.joints[0].beam_moment > 1.2 * before.joints[0].beam_moment


def test_the_joints_are_in_the_calculation_memory() -> None:
    project, results = _portal()

    class _Report:
        composite_columns = composite_column_check(project, results)

    from opensees_studio.services.memory_tables import Ids

    tables = dict(MEMORY_SECTIONS)["aisc360_composite_columns"](_Report(), Ids(project))
    assert any(table.odt_name == "CompositeJoints" for table in tables)
