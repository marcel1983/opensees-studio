"""Composite columns on a solved model: the beam-column of AISC Design Example I.6.

A pinned HSS10x6x3/8 filled with 5 ksi concrete, 14 ft long, under 129 kip and a lateral
load whose midspan moment is 120 kip-ft.
"""

from __future__ import annotations

import pytest

pytest.importorskip("openseespy")

from opensees_studio.core import (
    ElasticBeamColumn,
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
    CompositeColumn,
    CompositeColumnSettings,
)
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.services.composite_columns import (
    COLUMN_NOTE,
    analysis_section,
    composite_column_check,
    propose_steel,
    section_of,
)
from opensees_studio.services.material_quantities import material_quantities
from opensees_studio.services.opensees_runner import OpenSeesRunner
from opensees_studio.services.steel_design import steel_frame_check

LENGTH = 168.0
UNITS = UnitSystem.US_IN_KIP
COLUMN = CompositeColumn(name="CC1", steel="HSS10X6X3/8", fy=50.0, fc=5.0, wc=0.145 / 1728.0)


def _model(ndm: int = 3, *, stability: str = "effective_length") -> tuple[Project, dict]:
    section = analysis_section(COLUMN, section_id=1, units=UNITS, ndm=ndm)
    pin = (True, True, True, False, False, True)
    roller = (True, True, False, False, False, False)
    if ndm == 2:
        pin, roller = (True, True, True, True, False, True), (True, True, False, True, False, True)
    w = 8.0 * 120.0 * 12.0 / LENGTH**2
    load = {"wy": w} if ndm == 2 else {"wz": w}
    settings = DesignSettings(
        load_sets=[DesignLoadSet(source="case", ref_id=1)],
        p_delta=False,
        composite_columns=CompositeColumnSettings(columns=[COLUMN]),
        stability_method=stability,  # type: ignore[arg-type]
    )
    project = Project(
        meta=ProjectMeta(units=UNITS),
        ndm=ndm,
        ndf=6 if ndm == 3 else 3,
        nodes=[
            Node(id=1, coords=(0.0, 0.0, 0.0), restraint=pin),
            Node(id=2, coords=(0.0, 0.0, LENGTH), restraint=roller),
        ],
        sections=[section],
        elements=[ElasticBeamColumn(id=1, nodes=(1, 2), section_id=1)],
        time_series=[LinearTimeSeries(id=1)],
        load_patterns=[
            PlainLoadPattern(
                id=1,
                time_series_id=1,
                nodal_loads=[NodalLoad(node_id=2, forces=(0.0, 0.0, -129.0, 0.0, 0.0, 0.0))],
                element_loads=[UniformElementLoad(element_id=1, **load)],
            )
        ],
        analyses=[StaticCase(id=1, name="1.2D+1.6L", pattern_ids=[1])],
        design=settings,
    )
    return project, {1: OpenSeesRunner(project).run(project.analyses[0])}


@pytest.mark.parametrize("ndm", [2, 3])
def test_beam_column_of_example_i6(ndm: int) -> None:
    project, results = _model(ndm)
    row = composite_column_check(project, results).rows[0]
    assert row.check is not None, row.notes
    assert row.status == "OK"
    assert row.check.ratios["Interaction"] == pytest.approx(0.948, rel=0.01)
    assert row.station == pytest.approx(0.5)
    assert row.lengths == (LENGTH, LENGTH)


def test_steel_check_leaves_the_column_to_this_check() -> None:
    project, results = _model()
    report = steel_frame_check(project, results, project.design)
    assert report.members[0].status == "not designed"
    assert COLUMN_NOTE in report.members[0].notes
    assert report.composite_columns.rows[0].status == "OK"


def test_deflection_is_that_of_the_effective_rigidity() -> None:
    _, results = _model()
    ei = section_of(COLUMN, UNITS).rigidity(True)
    w = 8.0 * 120.0 * 12.0 / LENGTH**2
    rotation = max(abs(v) for v in results[1].node_disp[1][-1][3:5])
    assert rotation == pytest.approx(w * LENGTH**3 / (24.0 * ei), rel=1e-6)


def test_quantities_and_weight() -> None:
    project, _ = _model()
    section = section_of(COLUMN, UNITS)
    rows = {r.kind: r for r in material_quantities(project).rows}
    assert set(rows) == {"Steel", "Concrete"}
    volume = section.Ac * LENGTH * 0.0254**3
    assert rows["Concrete"].volume == pytest.approx(volume)
    weight = project.sections[0].unit_weight * project.sections[0].A
    exact = 0.490 / 1728.0 * section.As + COLUMN.wc * section.Ac
    assert weight == pytest.approx(exact)


def test_direct_analysis_takes_tau_b_on_the_bending_stiffness() -> None:
    from opensees_studio.core.design.direct_analysis import analysis_model

    project, _ = _model()
    model, notes = analysis_model(project, p_delta=True, stiffness_factor=0.8)
    before, after = project.sections[0], model.sections[0]
    area, modulus = after.A / before.A, after.E / before.E
    assert (area, modulus) == pytest.approx((1.0, 0.8))
    assert after.Iy == pytest.approx(0.8 * before.Iy)
    assert any("tau_b" in n for n in notes)


def test_proposal_is_the_lightest_that_passes() -> None:
    project, results = _model()
    found = propose_steel(project, results, project.design, "cc1", largest=10.0)
    assert found.proposed is not None
    assert found.ratio <= 1.0
    assert found.weight < 1.0
    changed = project.model_copy(
        update={
            "design": project.design.model_copy(
                update={"composite_columns": CompositeColumnSettings(columns=[found.proposed])}
            )
        }
    )
    row = composite_column_check(changed, results).rows[0]
    assert row.ratio == pytest.approx(found.ratio)
    assert any("(EI)eff" in n for n in row.notes)


@pytest.mark.parametrize(
    ("language", "words"),
    [
        ("en", ("Composite columns", "Composite section", "C-I5-1b", "Wall slenderness")),
        ("es", ("Columnas compuestas", "Sección compuesta", "C-I5-1b", "Esbeltez de la pared")),
    ],
)
def test_the_calculation_memory(language: str, words: tuple[str, ...]) -> None:
    from opensees_studio.services.calc_memory import build_member_memory

    project, results = _model()
    report = steel_frame_check(project, results, project.design)
    for form in ("html", "markdown", "latex"):
        text = build_member_memory(project, report, fmt=form, language=language)  # type: ignore[arg-type]
        assert all(word in text for word in words), form
    if language == "es":
        for english in ("Strength", "section's", "slenderness", "flexure", "largest", " area "):
            assert english not in text, english


def _two_storeys(**transfer: object) -> tuple[Project, dict]:
    """A column of two storeys: 50 kip on top and 129 kip from a beam at the middle."""
    from opensees_studio.core.design.composite_column_model import LoadTransfer

    project, _ = _model()
    column = COLUMN.model_copy(update={"transfer": LoadTransfer(**transfer)})  # type: ignore[arg-type]
    base = (True, True, True, True, True, True)
    project.nodes = [
        Node(id=1, coords=(0.0, 0.0, 0.0), restraint=base),
        Node(id=2, coords=(0.0, 0.0, LENGTH)),
        Node(id=3, coords=(0.0, 0.0, 2.0 * LENGTH)),
        Node(id=4, coords=(0.0, 0.0, 0.5 * LENGTH)),
    ]
    project.elements = [
        ElasticBeamColumn(id=1, nodes=(1, 4), section_id=1),
        ElasticBeamColumn(id=2, nodes=(3, 2), section_id=1),  # drawn downwards
        ElasticBeamColumn(id=3, nodes=(4, 2), section_id=1),
    ]
    project.load_patterns = [
        PlainLoadPattern(
            id=1,
            time_series_id=1,
            nodal_loads=[
                NodalLoad(node_id=2, forces=(0.0, 0.0, -129.0, 0.0, 0.0, 0.0)),
                NodalLoad(node_id=3, forces=(0.0, 0.0, -50.0, 0.0, 0.0, 0.0)),
            ],
        )
    ]
    project.design = project.design.model_copy(
        update={"composite_columns": CompositeColumnSettings(columns=[column])}
    )
    return project, {1: OpenSeesRunner(project).run(project.analyses[0])}


def test_load_transfer_at_the_joints() -> None:
    """The top takes 50 kip, the middle joint only what its beam brings; the base and the
    joint of the mesh have no row."""
    project, results = _two_storeys(connection_depth=9.0)
    report = composite_column_check(project, results)
    rows = {r.node_id: r for r in report.transfers}
    assert set(rows) == {2, 3}
    assert rows[2].external == pytest.approx(129.0)
    assert rows[3].external == pytest.approx(50.0)
    assert rows[2].check.length == pytest.approx(33.0)
    assert rows[3].check.length == pytest.approx(21.0)
    assert rows[2].check.force == pytest.approx(0.287 * 129.0, rel=0.005)
    assert rows[2].status == "NG"
    assert report.failing_transfers
    assert "2 joint(s) checked" in report.transfer_summary()


def test_load_transfer_by_internal_plates_and_its_memory() -> None:
    from opensees_studio.core.design.composite_column_model import BearingPlates
    from opensees_studio.services.calc_memory import build_member_memory

    ring = BearingPlates(thickness=0.625, fy=50.0, projection=1.0)
    project, results = _two_storeys(mechanism="bearing", plates=ring)
    report = steel_frame_check(project, results, project.design)
    assert [r.status for r in report.composite_columns.transfers] == ["OK", "OK"]
    english = build_member_memory(project, report, fmt="markdown", language="en")
    spanish = build_member_memory(project, report, fmt="markdown", language="es")
    assert "Load transfer" in english and "I6-3" in english
    assert "Transferencia de carga" in spanish and "Aplastamiento del concreto" in spanish
    for word in ("Bearing", "bearing plates", "Load transfer", "Yield lines"):
        assert word not in spanish, word


def test_proposal_of_studs_is_the_fewest_rows() -> None:
    from opensees_studio.core.design.composite_column_model import ColumnStuds
    from opensees_studio.services.load_transfer import propose_transfer

    studs = ColumnStuds(diameter=0.5, length=2.6, fu=65.0, per_face=1, gage=3.0, spacing=9.0)
    project, results = _two_storeys(mechanism="anchors", studs=studs)
    report = composite_column_check(project, results)
    column = project.design.composite_columns.columns[0]
    found = propose_transfer(column, report.transfers, project.design, UNITS)
    assert found is not None and found.studs is not None
    # 0.287 x 129 = 37 kip at 8.30 kip a stud: 5 studs, 3 rows of two.
    assert found.studs.rows == 3
    assert found.studs.spacing == pytest.approx(6.0)  # 12 in. of length, not 9 in. apart
