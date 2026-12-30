"""Design → Composite Columns: AISC 360-22 Chapter I over the analysis results.

A column of ``DesignSettings.composite_columns`` is a section with a name; every frame
member whose section (or shape override) carries that name is checked with
:mod:`core.design.composite_column` at the stations of the steel check, under its load
sets, with the unbraced lengths of its physical member and its ``K``.

* **Analysis section** (:func:`analysis_section`). An elastic section named after the
  column: ``E`` of the steel, ``A`` that gives ``Es As + Es Asr + Ec Ac`` (I1.5(b)), and
  inertias that give ``(EI)eff`` (I2-5, I2-12), which I1.5 asks for in the direct
  analysis and the Commentary recommends for drift. It is linked to no material, because
  a link would rewrite its weight. Its ``tau_b = 0.8`` (I1.5(d)) multiplies those
  inertias, besides the 0.8 of every member, in a case of the direct analysis method
  (:func:`core.design.direct_analysis.analysis_model`).
* **Proposal** (:func:`propose_steel`). The lightest steel shape of the same kind that
  passes in every member with that section, with the forces of the present analysis: the
  stiffness changes with the shape, so the analysis has to be run again.

The members stay out of the steel frame check, whose rows say who checks them. No Qt.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import numpy as np

from opensees_studio.core.aisc import load_shapes
from opensees_studio.core.design.aisc360 import IShape, Steel
from opensees_studio.core.design.aisc360_shapes import RectHSS, RoundHSS
from opensees_studio.core.design.composite_column import (
    TAU_B,
    ColumnCheck,
    ColumnDemand,
    ColumnSection,
    ColumnStrengths,
    Requirement,
    check_column,
    column_section,
    demand_ratios,
    member_strengths,
    plate_box,
    requirements,
)
from opensees_studio.core.design.composite_column_model import (
    CompositeColumn,
    Encasement,
    SteelBox,
)
from opensees_studio.core.design.composite_seismic import SeismicDemand, seismic_requirements
from opensees_studio.core.design.second_order import missing_second_order_note
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.labels import element_label
from opensees_studio.core.number_format import format_number
from opensees_studio.core.sections import ElasticSection, PipeShape, RectShape, TubeShape
from opensees_studio.services.composite_beams import _Fields, code_units, unit_weight_pcf
from opensees_studio.services.composite_seismic import SeismicJointRow, seismic_joints
from opensees_studio.services.load_transfer import TransferRow, transfer_rows
from opensees_studio.services.steel_demands import STATIONS
from opensees_studio.services.steel_design import (
    UnsupportedLoadSetError,
    _design_members,
    _length,
    _unbraced,
    default_load_sets,
    expand,
    load_set_label,
    shape_in_units,
)

#: The steel frame check's note on a member with a composite section.
COLUMN_NOTE = "Composite column: checked by Design → Composite Columns (AISC 360-22 Chapter I)."

STEEL_PCF = 490.0
#: Plate thicknesses tried for a box, inches.
_PLATES = (0.25, 0.3125, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)


# ──────────────────────────── the section ────────────────────────────
def steel_modulus(units: Any) -> float:
    return 29000.0 * code_units(units)[1]


def section_of(column: CompositeColumn, units: Any) -> ColumnSection:
    """The section the strengths are computed with.

    Raises:
        ValueError: an unknown shape, or one that cannot be filled or encased.
    """
    inch, ksi = code_units(units)
    shape: Any
    if column.box is not None:
        shape = plate_box(column.name, column.box.h, column.box.b, column.box.t)
    else:
        try:
            shape = shape_in_units(column.steel, units)
        except KeyError as exc:
            raise ValueError(f"{column.name}: {exc.args[0] if exc.args else exc}") from None
    if not isinstance(shape, IShape | RectHSS | RoundHSS):
        raise ValueError(f"{column.name}: {shape.name} cannot be filled or encased.")
    steel = Steel(Fy=column.fy, E=29000.0 * ksi, G=11200.0 * ksi)
    return column_section(
        column.name,
        shape,
        steel,
        fc=column.fc,
        wc_pcf=unit_weight_pcf(column.wc, units),
        encasement=column.encasement,
        lightweight=column.lightweight,
        inch=inch,
        ksi=ksi,
    )


def steel_text(column: CompositeColumn) -> str:
    """``HSS10X6X3/8`` or ``Box 30 x 30 x 0.5``."""
    if column.box is None:
        return column.steel.replace("_", "/")  # the table's spelling of a fraction
    box = column.box
    return f"Box {format_number(box.h)} x {format_number(box.b)} x {format_number(box.t)}"


def _rectangle_torsion(a: float, b: float) -> float:
    a, b = max(a, b), min(a, b)
    return a * b**3 * (1.0 / 3.0 - 0.21 * b / a * (1.0 - b**4 / (12.0 * a**4)))


def _concrete_torsion(section: ColumnSection) -> float:
    shape, enc = section.shape, section.encasement
    if enc is not None:
        return _rectangle_torsion(enc.h, enc.b)
    if isinstance(shape, RoundHSS):
        return math.pi * (shape.D - 2.0 * shape.t) ** 4 / 32.0
    assert isinstance(shape, RectHSS)
    return _rectangle_torsion(shape.H - 2.0 * shape.t, shape.B - 2.0 * shape.t)


def _unit_weight(column: CompositeColumn, section: ColumnSection, units: Any) -> float:
    """Weight per volume that gives the member's own weight over the section's ``A``."""
    inch, ksi = code_units(units)
    steel = STEEL_PCF * 0.001 * ksi * inch**2 / (12.0 * inch) ** 3
    weight = steel * (section.As + section.Asr) + column.wc * section.Ac
    return weight * section.steel.E / section.axial_rigidity


def analysis_section(
    column: CompositeColumn, *, section_id: int, units: Any, ndm: int
) -> ElasticSection:
    """The elastic section of ``column``, oriented as a rolled shape's (major axis in Iy in 3D)."""
    section = section_of(column, units)
    e, g = section.steel.E, section.steel.G
    major, minor = section.rigidity(True) / e, section.rigidity(False) / e
    iz, iy = (minor, major) if ndm == 3 else (major, minor)
    share = section.rigidity_factor * section.Ec / e
    shape = section.shape
    hint: Any
    if column.encasement is not None:
        hint = RectShape(d=column.encasement.h, b=column.encasement.b)
    elif isinstance(shape, RoundHSS):
        hint = PipeShape(od=shape.D, t=shape.t)
    else:
        assert isinstance(shape, RectHSS)
        hint = TubeShape(d=shape.H, b=shape.B, t=shape.t)
    return ElasticSection(
        id=section_id,
        name=column.name,
        E=e,
        G=g,
        A=section.axial_rigidity / e,
        Iz=iz,
        Iy=iy,
        J=shape.J + share * _concrete_torsion(section),
        shape=hint,
        tau_b=TAU_B,
        unit_weight=_unit_weight(column, section, units),
    )


def same_section(a: ElasticSection, b: ElasticSection) -> bool:
    """Equal but for the last digits, which differ between processors."""
    numbers = ("E", "G", "A", "Iz", "Iy", "J", "unit_weight", "tau_b")
    return a.shape == b.shape and all(
        math.isclose(getattr(a, n) or 0.0, getattr(b, n) or 0.0, rel_tol=1e-9) for n in numbers
    )


def default_column(name: str, kind: str, units: Any) -> CompositeColumn:
    """What a column added in the dialog starts from: ``filled``, ``box`` or ``encased``."""
    inch, ksi = code_units(units)
    common: dict[str, Any] = dict(
        name=name,
        fy=50.0 * ksi,
        fc=5.0 * ksi,
        wc=145.0 * 0.001 * ksi * inch**2 / (12.0 * inch) ** 3,
    )
    if kind == "box":
        return CompositeColumn(box=SteelBox(h=20 * inch, b=20 * inch, t=0.5 * inch), **common)
    if kind == "encased":
        enc = Encasement(
            h=24.0 * inch,
            b=24.0 * inch,
            bar_diameter=1.0 * inch,
            bar_centre=2.5 * inch,
            fyr=60.0 * ksi,
            tie_diameter=0.375 * inch,
            tie_spacing=12.0 * inch,
        )
        return CompositeColumn(steel="W10X45", encasement=enc, **common)
    return CompositeColumn(steel="HSS10X10X3/8", **common)


def used_by(project: Any, settings: DesignSettings | None) -> dict[int, CompositeColumn]:
    """Element id → its composite section: its shape override's name, else its section's."""
    found = settings.composite_columns if settings is not None else None
    if settings is None or found is None or not found.columns:
        return {}
    columns = found.by_name()
    names = {s.id: (s.name or "") for s in project.sections}
    out: dict[int, CompositeColumn] = {}
    for element in project.elements:
        if not isinstance(element, FRAME_ELEMENT_CLASSES):
            continue
        name = settings.member(element.id).shape or names.get(
            getattr(element, "section_id", -1), ""
        )
        column = columns.get(name.strip().upper())
        if column is not None:
            out[element.id] = column
    return out


# ──────────────────────────── the report ────────────────────────────
@dataclass
class ColumnRow:
    """One element of the report."""

    element_id: int
    label: str
    column: str
    steel: str = ""
    section: ColumnSection | None = None
    strengths: ColumnStrengths | None = None
    check: ColumnCheck | None = None
    requirements: list[Requirement] = field(default_factory=list)
    seismic: list[Requirement] = field(default_factory=list)
    """AISC 341-22 D1.1, D1.4b and F2.5b, when its section asks for them."""
    lengths: tuple[float, float] = (0.0, 0.0)
    """Effective lengths ``(Lcx, Lcy)``."""
    ratio_limit: float = 1.0
    load_set: str = ""
    station: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        return self.check.ratio if self.check is not None else 0.0

    @property
    def status(self) -> str:
        if self.check is None:
            return "not checked"
        ok = self.ratio <= self.ratio_limit and all(
            r.met for r in (*self.requirements, *self.seismic)
        )
        return "OK" if ok else "NG"


@dataclass
class ColumnReport:
    rows: list[ColumnRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    transfers: list[TransferRow] = field(default_factory=list)
    """Section I6 at the joints of the columns that say how their load gets in."""
    joints: list[SeismicJointRow] = field(default_factory=list)
    """Strong column and weak beam (AISC 341-22 G3-1) of the special moment frames."""

    @property
    def failing(self) -> list[ColumnRow]:
        return [r for r in self.rows if r.status == "NG"]

    @property
    def failing_transfers(self) -> list[TransferRow]:
        return [r for r in self.transfers if r.status == "NG"]

    @property
    def failing_joints(self) -> list[SeismicJointRow]:
        return [r for r in self.joints if r.status == "NG"]

    def seismic_summary(self) -> str:
        """One line on AISC 341, empty when no section asks for it."""
        checked = [r for r in self.rows if r.seismic]
        if not checked:
            return ""
        failing = sum(not all(q.met for q in r.seismic) for r in checked)
        return (
            f"AISC 341: {len(checked)} member(s) checked, {failing} not satisfied; "
            f"{len(self.joints)} joint(s) for G3-1, {len(self.failing_joints)} not satisfied."
        )

    def transfer_summary(self) -> str:
        """One line on the load transfer, empty when no joint was checked."""
        checked = [r for r in self.transfers if r.check is not None]
        if not checked:
            return ""
        return (
            f"Load transfer (I6): {len(checked)} joint(s) checked, "
            f"{len(self.failing_transfers)} not satisfied."
        )

    def summary(self) -> str:
        checked = [r for r in self.rows if r.check is not None]
        if not checked:
            return "No composite column was checked."
        worst = max(checked, key=lambda r: r.ratio)
        return (
            f"{len(checked)} composite column(s) checked, {len(self.failing)} not satisfied; "
            f"largest ratio {worst.ratio:.3f} ({worst.label})."
        )


# ──────────────────────────── demands ────────────────────────────
@dataclass
class _Demands:
    """One element: its lengths and its forces, a row per load alternative."""

    element: Any
    lengths: tuple[float, float]
    labels: list[str]
    axial: np.ndarray
    major: np.ndarray
    minor: np.ndarray
    shear_major: np.ndarray
    shear_minor: np.ndarray
    about: str = "M3"
    """The moment about the section's major axis."""


def _bending_axes(project: Any, section: ElasticSection, column: ColumnSection) -> tuple[str, ...]:
    """``(major moment, major shear, minor moment, minor shear)`` in the element's axes.

    The section's inertias are matched with ``(EI)eff`` of each axis; in 2D the member
    bends about the one that is nearer.
    """
    x, y = column.rigidity(True) / section.E, column.rigidity(False) / section.E
    iz, iy = section.Iz, section.Iy or 0.0
    if project.ndm == 2:
        return ("M3", "V2", "", "") if abs(iz - x) <= abs(iz - y) else ("", "", "M3", "V2")
    straight = abs(iy - x) + abs(iz - y)
    if straight <= abs(iz - x) + abs(iy - y):
        return "M2", "V3", "M3", "V2"
    return "M3", "V2", "M2", "V3"


class _Reader:
    """Everything the check reads from the model and the results, once."""

    def __init__(self, project: Any, results: Mapping[int, Any], settings: DesignSettings) -> None:
        from opensees_studio.services.live_load_reduction import reduction_note

        self.project = project
        self.settings = settings
        self.direct = settings.stability_method == "direct"
        self.p_delta = settings.p_delta or self.direct
        self.notes: list[str] = []
        self.sections = {s.id: s for s in project.sections}
        self.physical = _design_members(project, settings)
        self._fields = _Fields(project, results, settings)
        self.alternatives: list[tuple[str, dict[int, float]]] = []
        if not results:
            self.notes.append("No results: run the analysis to get the demands.")
            return
        load_sets = settings.load_sets or default_load_sets(project)
        if note := missing_second_order_note(project, load_sets):
            self.notes.append(note)
        if note := reduction_note(settings):
            self.notes.append(note)
        for load_set in load_sets:
            label = load_set_label(project, load_set)
            try:
                options = expand(project, load_set.source, load_set.ref_id)
            except UnsupportedLoadSetError as exc:
                self.notes.append(f"{label} not used: {exc}.")
                continue
            missing = {cid for alt in options for cid in alt if self._fields.get(cid) is None}
            if missing:
                self.notes.append(f"{label} not used: run its cases first.")
                continue
            self.alternatives += [(label, alt) for alt in options]

    def _values(self, element_id: int, component: str) -> np.ndarray:
        out = np.zeros((len(self.alternatives), STATIONS))
        if component:
            for row, (_label, alt) in zip(out, self.alternatives, strict=True):
                for cid, factor in alt.items():
                    found = (self._fields.get(cid) or {}).get(component, {}).get(element_id)
                    if found is not None:
                        row += factor * found
        return out

    def demands(self, element: Any, column: ColumnSection, notes: list[str]) -> _Demands | None:
        section = self.sections.get(getattr(element, "section_id", -1))
        if not isinstance(section, ElasticSection):
            notes.append(
                "Not checked: its section is not elastic, so its major axis is not known. "
                "Assign the analysis section of the composite column."
            )
            return None
        major, v_major, minor, v_minor = _bending_axes(self.project, section, column)
        own = (section.Iy, section.Iz) if major == "M2" else (section.Iz, section.Iy)
        for value, about in ((own[0], True), (own[1], False)):
            wanted = column.rigidity(about)
            if major and value and abs(section.E * value - wanted) > 0.02 * wanted:
                notes.append(
                    "The analysis section's stiffness is not (EI)eff of this column: update "
                    "its analysis section in Design → Composite Columns and run again."
                )
                break
        overrides = self.settings.member(element.id)
        auto_x, auto_y, _ = _unbraced(
            self.physical.get(element.id), element, major, minor, _length(self.project, element)
        )
        k_x, k_y = (1.0, 1.0) if self.direct else (overrides.k_major, overrides.k_minor)
        eid = element.id
        return _Demands(
            element=element,
            lengths=(
                k_x * (overrides.length_major or auto_x),
                k_y * (overrides.length_minor or auto_y),
            ),
            labels=[label for label, _ in self.alternatives],
            axial=self._values(eid, "N"),
            major=self._values(eid, major),
            minor=self._values(eid, minor),
            shear_major=self._values(eid, v_major),
            shear_minor=self._values(eid, v_minor),
            about=major,
        )


def _ratios(strengths: ColumnStrengths, demands: _Demands, p_delta: bool) -> np.ndarray:
    return demand_ratios(
        strengths,
        demands.axial,
        demands.major,
        demands.minor,
        demands.shear_major,
        demands.shear_minor,
        p_delta=p_delta,
    )


# ──────────────────────────── the check ────────────────────────────
def composite_column_check(
    project: Any, results: Mapping[int, Any], settings: DesignSettings | None = None
) -> ColumnReport:
    """Check every member with a composite section of ``settings`` (the project's when None)."""
    settings = settings or project.design or DesignSettings()
    report = ColumnReport()
    used = used_by(project, settings)
    found = settings.composite_columns
    if found is None or not used:
        report.notes.append(
            "No member has a composite section: name a frame section after one, or assign its "
            "analysis section."
        )
        return report
    reader = _Reader(project, results, settings)
    report.notes += reader.notes
    if settings.seismic_system != "none" and any(c.seismic is None for c in used.values()):
        report.notes.append(
            "AISC 341 is checked only for the sections that ask for it in the Seismic tab."
        )
    sections: dict[str, ColumnSection | str] = {}
    axial: dict[int, np.ndarray] = {}
    special: dict[int, ColumnStrengths] = {}
    major: dict[int, str] = {}
    for element in project.elements:
        column = used.get(element.id)
        if column is None:
            continue
        row = ColumnRow(
            element.id,
            element_label(element),
            column.name,
            steel_text(column),
            ratio_limit=settings.ratio_limit,
        )
        report.rows.append(row)
        if column.name not in sections:
            try:
                sections[column.name] = section_of(column, project.meta.units)
            except ValueError as exc:
                sections[column.name] = str(exc)
        section = sections[column.name]
        if isinstance(section, str):
            row.notes.append(section)
            continue
        row.section = section
        row.requirements = requirements(section)
        demands = reader.demands(element, section, row.notes)
        if demands is None:
            continue
        row.lengths = demands.lengths
        row.strengths = strengths = member_strengths(
            section,
            settings.method,
            length_x=demands.lengths[0],
            length_y=demands.lengths[1],
            interaction=found.interaction,
        )
        if column.seismic is not None:
            row.seismic = _seismic(strengths, column, demands, settings)
            if (column.seismic.ductility, column.seismic.frame) == ("high", "moment"):
                special[element.id], major[element.id] = strengths, demands.about
        if not demands.labels:
            row.notes.append("No load set with results.")
            continue
        axial[element.id] = demands.axial
        ratios = _ratios(strengths, demands, reader.p_delta)
        a, k = np.unravel_index(int(np.argmax(ratios)), ratios.shape)
        row.load_set = demands.labels[int(a)]
        row.station = float(k) / (STATIONS - 1)
        row.check = check_column(
            strengths,
            ColumnDemand(
                float(demands.axial[a, k]),
                float(demands.major[a, k]),
                float(demands.minor[a, k]),
                float(demands.shear_major[a, k]),
                float(demands.shear_minor[a, k]),
            ),
            p_delta=reader.p_delta,
        )
        row.notes += [n for c in row.check.checks for n in c.notes]
        row.notes += row.check.notes
    if axial:
        good = {name: s for name, s in sections.items() if isinstance(s, ColumnSection)}
        labels = [label for label, _ in reader.alternatives]
        report.transfers = transfer_rows(project, settings, used, good, labels, axial)
        if any(c.transfer is None for c in used.values()):
            report.notes.append(
                "Load transfer at the joints (I6) is checked only for the sections that define "
                "it in the Load Transfer tab."
            )
    if axial and special:
        report.joints, notes = seismic_joints(
            project,
            results,
            settings,
            special,
            axial,
            major,
            [label for label, _ in reader.alternatives],
            reader.physical,
        )
        report.notes += notes
    return report


def _seismic(
    strengths: ColumnStrengths, column: CompositeColumn, demands: _Demands, settings: DesignSettings
) -> list[Requirement]:
    """AISC 341-22 on one member, with the largest compression of its load sets."""
    assert column.seismic is not None
    shape = strengths.section.shape
    pressed = max(-float(demands.axial.min()), 0.0) if demands.axial.size else 0.0
    slender = max(
        length / math.sqrt(inertia / shape.A)
        for length, inertia in zip(demands.lengths, (shape.Ix, shape.Iy), strict=True)
    )
    return seismic_requirements(
        strengths,
        column.seismic,
        SeismicDemand(pressed, slender),
        ry=settings.ry,
        method=settings.method,
    )


# ──────────────────────────── the proposal ────────────────────────────
@dataclass
class SteelProposal:
    """The lightest steel of one composite column, or why there is none."""

    column: str
    current: str
    proposed: CompositeColumn | None = None
    ratio: float = 0.0
    weight: float = 0.0
    """Steel area of the proposed shape over the present one's."""
    tried: int = 0
    note: str = ""


@lru_cache(maxsize=1)
def _catalogue() -> tuple[tuple[str, str], ...]:
    """``(family, name)`` of every W, HSS and pipe, the lightest first."""
    rows = [
        (shape.area, shape.family, name)
        for name, shape in load_shapes().items()
        if shape.family in ("W", "HSS", "HSS_R", "PIPE")
    ]
    return tuple((family, name) for _area, family, name in sorted(rows))


def _candidates(column: CompositeColumn, units: Any, largest: float) -> list[CompositeColumn]:
    """The columns to try, the lightest steel first."""
    if column.box is not None:
        inch, _ksi = code_units(units)
        box = column.box
        return [
            column.model_copy(update={"box": box.model_copy(update={"t": t * inch})})
            for t in _PLATES
            if 2.0 * t * inch < min(box.h, box.b)
        ]
    present = shape_in_units(column.steel, units)
    out: list[CompositeColumn] = []
    for family, name in _catalogue():
        if (family == "W") != (column.encasement is not None):
            continue
        shape = shape_in_units(name, units)
        if isinstance(present, RoundHSS) != isinstance(shape, RoundHSS):
            continue
        if isinstance(shape, RectHSS) and isinstance(present, RectHSS):
            if (shape.H == shape.B) != (present.H == present.B):
                continue
            if largest > 0.0 and max(shape.H, shape.B) > largest * (1.0 + 1e-6):
                continue
        if isinstance(shape, RoundHSS) and 0.0 < largest * (1.0 + 1e-6) < shape.D:
            continue
        out.append(column.model_copy(update={"steel": shape.name}))
    return out


def propose_steel(
    project: Any,
    results: Mapping[int, Any],
    settings: DesignSettings,
    name: str,
    *,
    largest: float = 0.0,
) -> SteelProposal:
    """The lightest steel for the column called ``name`` that passes in every member with it.

    A filled column stays square, rectangular or round and no larger than ``largest``
    outside (0: any size); a box keeps its size and changes its plates; an encased column
    keeps its concrete, bars and ties. The requirements of the Specification on the
    section have to be met too.
    """
    found = settings.composite_columns
    column = found.by_name().get(name.strip().upper()) if found is not None else None
    if found is None or column is None:
        raise ValueError(f"No composite column is called {name}.")
    units = project.meta.units
    proposal = SteelProposal(column.name, steel_text(column))
    used = [eid for eid, c in used_by(project, settings).items() if c.name == column.name]
    reader = _Reader(project, results, settings)
    if not used or not reader.alternatives:
        proposal.note = "No member with this section has results: assign it and run the analysis."
        return proposal
    try:
        present = section_of(column, units)
    except ValueError as exc:
        proposal.note = str(exc)
        return proposal
    elements = {e.id: e for e in project.elements}
    demands = [d for eid in used if (d := reader.demands(elements[eid], present, [])) is not None]
    if not demands:
        proposal.note = "Its members do not have an elastic section."
        return proposal
    for candidate in _candidates(column, units, largest):
        try:
            section = section_of(candidate, units)
        except ValueError:
            continue
        if not all(r.met for r in requirements(section)):
            continue
        proposal.tried += 1
        known: dict[tuple[float, float], ColumnStrengths] = {}
        worst = 0.0
        for demand in demands:
            if demand.lengths not in known:
                known[demand.lengths] = member_strengths(
                    section,
                    settings.method,
                    length_x=demand.lengths[0],
                    length_y=demand.lengths[1],
                    interaction=found.interaction,
                )
            ratios = _ratios(known[demand.lengths], demand, reader.p_delta)
            worst = max(worst, float(np.max(ratios)))
            if candidate.seismic is not None and not all(
                r.met for r in _seismic(known[demand.lengths], candidate, demand, settings)
            ):
                worst = math.inf
            if worst > settings.ratio_limit:
                break
        if worst <= settings.ratio_limit:
            proposal.proposed = candidate
            proposal.ratio = worst
            proposal.weight = section.As / present.As
            proposal.note = "Forces of the present analysis: run it again with the new stiffness."
            return proposal
    proposal.note = "No shape of this kind passes: allow a larger size or change the concrete."
    return proposal


__all__ = [
    "COLUMN_NOTE",
    "ColumnReport",
    "ColumnRow",
    "SteelProposal",
    "analysis_section",
    "composite_column_check",
    "default_column",
    "propose_steel",
    "same_section",
    "section_of",
    "steel_text",
    "used_by",
]
