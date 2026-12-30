"""Design → Composite Plate Walls: AISC 360-22 Chapter I and AISC 341-22 H7, H8 over the results.

A wall or a coupling beam of ``DesignSettings.composite_walls`` is a section with a name;
every frame member whose section (or shape override) carries it is checked with
:mod:`core.design.composite_wall`. A wall is one line of members at its centroid, and a
coupling beam joins two lines, with rigid offsets, a rigid link or a stiff member over
the half length of each wall.

* **Analysis section** (:func:`analysis_section`): ``E`` of the steel and the areas and
  inertias that give ``(EA)eff``, ``(EI)eff`` and ``(GA)eff`` of I1.5(e); ``tau_b`` of a wall
  is 1.0 and that of a beam 0.8. With the shear areas the members deform in shear.
* **Which end is which.** The web wall lies along the local axis the member bends
  towards about its larger inertia (local z in 3D, local y in 2D); its start, where an L
  has its flange, is the negative end. A positive M2 compresses the +z side, a positive
  M3 the -y side.
* **Coupled walls** (:func:`coupled_systems`): two lines of coupled walls with coupling
  beams between them. The seismic part of each load set (the cases an earthquake name
  gives the role E) is replaced at the base by the mechanism of H8.3c; the rest of the
  load set stays as it is.

The members stay out of the steel frame check, whose rows say who checks them. No Qt.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np

from opensees_studio.core.analysis import ResponseSpectrumCase
from opensees_studio.core.design.calc import CalcStep
from opensees_studio.core.design.composite_column import TAU_B, Requirement
from opensees_studio.core.design.composite_seismic import RC
from opensees_studio.core.design.composite_wall import (
    SHEAR_AMPLIFICATION,
    BeamCheck,
    BeamSection,
    CoupledDemand,
    CouplingHinge,
    WallCheck,
    WallDemand,
    WallSection,
    beam_requirements,
    beam_section,
    check_beam,
    check_wall,
    coupled_demand,
    cracked_rigidity,
    foundation_moment,
    nominal_moment,
    requirements,
    seismic_requirements,
    slender_enough,
    wall_ratios,
    wall_section,
)
from opensees_studio.core.design.composite_wall_model import (
    CompositeWall,
    FilledCouplingBeam,
    WallShape,
    WallTies,
)
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.labels import element_label
from opensees_studio.core.number_format import format_number
from opensees_studio.core.plane import VERTICAL_AXIS
from opensees_studio.core.sections import (
    AngleShape,
    ChannelShape,
    ElasticSection,
    RectShape,
    WideFlangeShape,
)
from opensees_studio.services.composite_beams import code_units, unit_weight_pcf
from opensees_studio.services.composite_columns import STEEL_PCF, _bending_axes, _Reader
from opensees_studio.services.steel_demands import STATIONS
from opensees_studio.services.steel_design import _case_role, _length, _unbraced

#: The steel frame check's note on a member with one of these sections.
WALL_NOTE = "Composite plate wall: checked by Design → Composite Plate Walls (AISC 360-22, 341-22)."

Item = CompositeWall | FilledCouplingBeam
Section = WallSection | BeamSection


# ──────────────────────────── sections ────────────────────────────
def section_of(item: Item, units: Any) -> Section:
    """The section the strengths of a wall or of a coupling beam are computed with."""
    inch, ksi = code_units(units)
    pcf = unit_weight_pcf(item.wc, units)
    if isinstance(item, FilledCouplingBeam):
        return beam_section(item, wc_pcf=pcf, inch=inch, ksi=ksi)
    return wall_section(item, wc_pcf=pcf, inch=inch, ksi=ksi)


def item_text(item: Item) -> str:
    """``C wall 240 x 24, plates 0.5`` or ``Coupling beam 24 x 16``."""
    if isinstance(item, FilledCouplingBeam):
        return f"Coupling beam {format_number(item.h)} x {format_number(item.b)}"
    kind = "Straight" if item.shape == "planar" else item.shape
    return (
        f"{kind} wall {format_number(item.length)} x {format_number(item.thickness)}, "
        f"plates {format_number(item.plate)}"
    )


def _torsion(item: Item, section: Section) -> float:
    """``J`` in steel: each leg as a closed cell of its plates, the concrete left out."""
    if isinstance(item, FilledCouplingBeam):
        a, b = item.h - item.tf, item.b - item.tw
        return 4.0 * (a * b) ** 2 / (2.0 * a / item.tw + 2.0 * b / item.tf)
    legs = [(item.length, item.thickness)]
    count = {"planar": 0, "L": 1, "C": 2, "I": 2}[item.shape]
    legs += [(item.flange, item.flange_width)] * count
    return sum(
        4.0
        * ((a - item.end_plate) * (b - item.plate)) ** 2
        / (2.0 * (a - item.end_plate) / item.plate + 2.0 * (b - item.plate) / item.end_plate)
        for a, b in legs
    )


def _drawn(item: Item) -> Any:
    if isinstance(item, FilledCouplingBeam):
        return RectShape(d=item.h, b=item.b)
    if item.shape == "planar":
        return RectShape(d=item.length, b=item.thickness)
    if item.shape == "L":
        return AngleShape(d=item.length, b=item.flange, t=item.thickness)
    shape = ChannelShape if item.shape == "C" else WideFlangeShape
    return shape(d=item.length, bf=item.flange, tw=item.thickness, tf=item.flange_width)


def analysis_section(item: Item, *, section_id: int, units: Any, ndm: int) -> ElasticSection:
    """The elastic section of ``item``, its larger inertia in Iy in 3D and in Iz in 2D."""
    inch, ksi = code_units(units)
    section = section_of(item, units)
    e, g = section.steel.E, section.steel.G
    if isinstance(section, BeamSection):
        shear = (section.shear_rigidity / g, 0.0)
    else:
        shear = (section.shear_rigidity(True) / g, section.shear_rigidity(False) / g)
    major, minor = section.rigidity(True) / e, section.rigidity(False) / e
    iz, iy = (minor, major) if ndm == 3 else (major, minor)
    along_y, along_z = (shear[1], shear[0]) if ndm == 3 else shear
    steel = STEEL_PCF * 0.001 * ksi * inch**2 / (12.0 * inch) ** 3
    weight = steel * section.As + item.wc * section.Ac
    return ElasticSection(
        id=section_id,
        name=item.name,
        E=e,
        G=g,
        A=section.axial_rigidity / e,
        Iz=iz,
        Iy=iy,
        J=_torsion(item, section),
        As2=along_y,
        As3=along_z,
        shape=_drawn(item),
        tau_b=TAU_B if isinstance(item, FilledCouplingBeam) else 1.0,
        unit_weight=weight * e / section.axial_rigidity,
    )


def same_section(a: ElasticSection, b: ElasticSection) -> bool:
    """Equal but for the last digits, which differ between processors."""
    numbers = ("E", "G", "A", "Iz", "Iy", "J", "As2", "As3", "unit_weight", "tau_b")
    return a.shape == b.shape and all(
        math.isclose(getattr(a, n) or 0.0, getattr(b, n) or 0.0, rel_tol=1e-9) for n in numbers
    )


def default_item(name: str, kind: str, units: Any) -> Item:
    """What the dialog adds: a wall of ``kind`` (``planar``, ``C``, ``I``, ``L``) or a ``beam``."""
    inch, ksi = code_units(units)
    common: dict[str, Any] = dict(
        name=name, fy=50.0 * ksi, fc=6.0 * ksi, wc=145.0 * 0.001 * ksi * inch**2 / (12 * inch) ** 3
    )
    if kind == "beam":
        return FilledCouplingBeam(h=24 * inch, b=18 * inch, tf=0.5 * inch, tw=0.5 * inch, **common)
    ties = WallTies(
        diameter=0.75 * inch,
        fy=50.0 * ksi,
        vertical=12.0 * inch,
        horizontal=12.0 * inch,
    )
    return CompositeWall(
        shape=cast(WallShape, kind),
        length=144.0 * inch,
        thickness=18.0 * inch,
        plate=0.5 * inch,
        end_plate=0.5 * inch,
        flange=0.0 if kind == "planar" else 72.0 * inch,
        ties=ties,
        **common,
    )


def used_by(project: Any, settings: DesignSettings | None) -> dict[int, Item]:
    """Element id → its wall or coupling beam: the shape override's name, else the section's."""
    found = settings.composite_walls if settings is not None else None
    if settings is None or found is None:
        return {}
    items = found.by_name()
    names = {s.id: (s.name or "") for s in project.sections}
    out: dict[int, Item] = {}
    for element in project.elements:
        if not isinstance(element, FRAME_ELEMENT_CLASSES):
            continue
        name = settings.member(element.id).shape or names.get(
            getattr(element, "section_id", -1), ""
        )
        item = items.get(name.strip().upper())
        if item is not None:
            out[element.id] = item
    return out


# ──────────────────────────── the report ────────────────────────────
@dataclass
class WallRow:
    """One member with a wall section."""

    element_id: int
    label: str
    wall: str
    kind: str = ""
    section: WallSection | None = None
    check: WallCheck | None = None
    requirements: list[Requirement] = field(default_factory=list)
    seismic: list[Requirement] = field(default_factory=list)
    length: float = 0.0
    ratio_limit: float = 1.0
    load_set: str = ""
    station: float = 0.0
    foundation: float = 0.0
    """The moment of the connection to the foundation (H7.7c, H8.9a); 0 above the base."""
    notes: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        return self.check.ratio if self.check is not None else 0.0

    @property
    def status(self) -> str:
        if self.check is None:
            return "not checked"
        met = all(r.met for r in (*self.requirements, *self.seismic))
        return "OK" if met and self.ratio <= self.ratio_limit else "NG"


@dataclass
class BeamRow:
    """One coupling beam."""

    element_id: int
    label: str
    beam: str
    kind: str = ""
    span: float = 0.0
    section: BeamSection | None = None
    check: BeamCheck | None = None
    requirements: list[Requirement] = field(default_factory=list)
    ratio_limit: float = 1.0
    load_set: str = ""
    moment: float = 0.0
    shear: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        return self.check.ratio if self.check is not None else 0.0

    @property
    def status(self) -> str:
        if self.check is None:
            return "not checked"
        met = all(r.met for r in self.requirements)
        return "OK" if met and self.ratio <= self.ratio_limit else "NG"


@dataclass
class SystemRow:
    """Two coupled walls at their base with the forces of the mechanism (H8.3c)."""

    label: str
    element_ids: tuple[int, int]
    """The base members: the wall in tension and the one in compression."""
    beams: int = 0
    demand: CoupledDemand | None = None
    tension: WallCheck | None = None
    compression: WallCheck | None = None
    foundation: tuple[float, float] = (0.0, 0.0)
    """``1.2 Mp,exp`` of the wall in tension and of the one in compression (H8.9a)."""
    requirements: list[Requirement] = field(default_factory=list)
    ratio_limit: float = 1.0
    load_set: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        return max(
            (c.ratio for c in (self.tension, self.compression) if c is not None), default=0.0
        )

    @property
    def status(self) -> str:
        if self.demand is None:
            return "not checked"
        met = all(r.met for r in self.requirements)
        return "OK" if met and self.ratio <= self.ratio_limit else "NG"

    @property
    def steps(self) -> tuple[CalcStep, ...]:
        return self.demand.steps if self.demand is not None else ()


@dataclass
class WallReport:
    walls: list[WallRow] = field(default_factory=list)
    beams: list[BeamRow] = field(default_factory=list)
    systems: list[SystemRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def rows(self) -> list[WallRow | BeamRow]:
        return [*self.walls, *self.beams]

    @property
    def failing(self) -> list[WallRow | BeamRow]:
        return [r for r in self.rows if r.status == "NG"]

    @property
    def failing_systems(self) -> list[SystemRow]:
        return [r for r in self.systems if r.status == "NG"]

    def summary(self) -> str:
        checked = [r for r in self.rows if r.check is not None]
        if not checked:
            return "No composite wall was checked."
        worst = max(checked, key=lambda r: r.ratio)
        return (
            f"{len(checked)} member(s) of composite walls checked, {len(self.failing)} not "
            f"satisfied; largest ratio {worst.ratio:.3f} ({worst.label})."
        )

    def system_summary(self) -> str:
        """One line on the coupled walls, empty when there are none."""
        checked = [r for r in self.systems if r.demand is not None]
        if not checked:
            return ""
        return (
            f"Coupled walls (H8.3c): {len(checked)} pair(s) checked, "
            f"{len(self.failing_systems)} not satisfied."
        )


# ──────────────────────────── demands ────────────────────────────
@dataclass
class _Forces:
    """The forces of one member, a row per load alternative and a column per station."""

    axial: np.ndarray
    moment: np.ndarray
    """In plane; positive compresses the positive end of :attr:`towards`."""
    shear: np.ndarray
    across: np.ndarray
    shear_across: np.ndarray
    towards: np.ndarray
    """The direction of the wall's length, from its start, in global axes."""
    sideways: np.ndarray
    """The direction across it, towards the flanges of a C or an L."""


class _WallReader(_Reader):
    """The composite column reader, with the earthquake apart from the rest."""

    def __init__(self, project: Any, results: Mapping[int, Any], settings: DesignSettings) -> None:
        super().__init__(project, results, settings)
        cases = {c.id: c for c in project.analyses}
        self.coords = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
        self.quakes = {cid for cid, case in cases.items() if _case_role(case) == "E"}
        self.spectra = {cid for cid in self.quakes if isinstance(cases[cid], ResponseSpectrumCase)}
        self.every = list(self.alternatives)
        self.seismic = [
            (label, {c: f for c, f in alt.items() if c in self.quakes}) for label, alt in self.every
        ]

    def forces(self, element: Any, section: Section, notes: list[str]) -> _Forces | None:
        """The forces in the axes of the wall, for the alternatives now in the reader."""
        own = self.sections.get(getattr(element, "section_id", -1))
        if not isinstance(own, ElasticSection):
            notes.append(
                "Not checked: its section is not elastic. Assign the analysis section of the wall."
            )
            return None
        major, v_major, minor, v_minor = _bending_axes(self.project, own, section)  # type: ignore[arg-type]
        axes = frame_local_axes(
            self.project.ndm,
            self.coords[element.nodes[0]].tolist(),
            self.coords[element.nodes[1]].tolist(),
            float(getattr(element, "local_axis_angle", 0.0) or 0.0),
        )
        if axes is None:
            notes.append("Not checked: the member has no length.")
            return None
        if not major:
            notes.append("The plane model bends this wall about its weak axis.")
        else:
            inertia = own.Iy if major == "M2" else own.Iz
            wanted = section.rigidity(True)
            if inertia and abs(own.E * inertia - wanted) > 0.02 * wanted:
                notes.append(
                    "The analysis section's stiffness is not (EI)eff of this wall: update its "
                    "analysis section in Design → Composite Plate Walls and run again."
                )

        def sign(component: str) -> float:
            return 1.0 if component == "M2" else -1.0

        eid = element.id
        return _Forces(
            self._values(eid, "N"),
            sign(major) * self._values(eid, major),
            self._values(eid, v_major),
            sign(minor) * self._values(eid, minor),
            self._values(eid, v_minor),
            axes[2] if major == "M2" else axes[1],
            axes[1] if major == "M2" else axes[2],
        )

    def split(self, element: Any, section: Section) -> tuple[_Forces, _Forces]:
        """``(all, earthquake)`` of a member already read once."""
        whole = self.forces(element, section, [])
        self.alternatives = self.seismic
        try:
            quake = self.forces(element, section, [])
        finally:
            self.alternatives = self.every
        assert whole is not None and quake is not None
        return whole, quake

    def unsupported(self, element: Any) -> float:
        """The height between floors, across the wall."""
        over = self.settings.member(element.id)
        major, minor = ("M2", "M3") if self.project.ndm == 3 else ("M3", "")
        auto = _unbraced(
            self.physical.get(element.id), element, major, minor, _length(self.project, element)
        )[1]
        return (1.0 if self.direct else over.k_minor) * (over.length_minor or auto)


# ──────────────────────────── the coupled walls ────────────────────────────
@dataclass
class WallLine:
    """The members of one wall, from its base up."""

    elements: list[Any]
    base: np.ndarray
    height: float


@dataclass
class CoupledPair:
    """Two wall lines and the coupling beams between them."""

    lines: tuple[int, int]
    beams: list[Any]


def wall_lines(project: Any, used: Mapping[int, Item]) -> list[WallLine]:
    """The vertical members of each wall that share joints, from the base up."""
    coords = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
    at: dict[int, list[Any]] = defaultdict(list)
    walls: list[Any] = []
    for element in project.elements:
        if not isinstance(used.get(element.id), CompositeWall):
            continue
        run = coords[element.nodes[1]] - coords[element.nodes[0]]
        if abs(run[VERTICAL_AXIS]) < 0.98 * float(np.linalg.norm(run)):
            continue
        walls.append(element)
        for node in element.nodes[:2]:
            at[node].append(element)
    seen: set[int] = set()
    out: list[WallLine] = []
    for first in walls:
        if first.id in seen:
            continue
        seen.add(first.id)
        found, queue = [], [first]
        while queue:
            element = queue.pop()
            found.append(element)
            for node in element.nodes[:2]:
                for other in at[node]:
                    if other.id not in seen:
                        seen.add(other.id)
                        queue.append(other)
        levels = [coords[n] for e in found for n in e.nodes[:2]]
        base = min(levels, key=lambda p: float(p[VERTICAL_AXIS]))
        top = max(float(p[VERTICAL_AXIS]) for p in levels)
        found.sort(key=lambda e: min(float(coords[n][VERTICAL_AXIS]) for n in e.nodes[:2]))
        out.append(WallLine(found, base, top - float(base[VERTICAL_AXIS])))
    return out


def coupled_systems(
    project: Any, used: Mapping[int, Item], lines: list[WallLine]
) -> list[CoupledPair]:
    """The pairs of wall lines that coupling beams join, straight or over one rigid piece."""
    line_of = {n: k for k, line in enumerate(lines) for e in line.elements for n in e.nodes[:2]}
    next_to: dict[int, set[int]] = defaultdict(set)
    for link in project.rigid_links:
        next_to[link.retained_node].add(link.constrained_node)
        next_to[link.constrained_node].add(link.retained_node)
    for element in project.elements:
        nodes = tuple(getattr(element, "nodes", ()))
        if len(nodes) == 2 and element.id not in used:
            next_to[nodes[0]].add(nodes[1])
            next_to[nodes[1]].add(nodes[0])

    def line_at(node: int) -> int | None:
        if node in line_of:
            return line_of[node]
        return next((line_of[n] for n in sorted(next_to[node]) if n in line_of), None)

    pairs: dict[tuple[int, int], list[Any]] = defaultdict(list)
    for element in project.elements:
        if isinstance(used.get(element.id), FilledCouplingBeam):
            a, b = line_at(element.nodes[0]), line_at(element.nodes[1])
            if a is not None and b is not None and a != b:
                pairs[min(a, b), max(a, b)].append(element)
    return [CoupledPair(key, beams) for key, beams in sorted(pairs.items())]


def _clear_span(project: Any, element: Any, beam: FilledCouplingBeam) -> float:
    if beam.clear_span > 0.0:
        return beam.clear_span
    offsets = element.end_offsets
    return max(float(_length(project, element) - offsets.length_i - offsets.length_j), 1e-9)


# ──────────────────────────── the check ────────────────────────────
@dataclass
class _Base:
    """The lowest member of a wall line at its lower end: a value per load alternative."""

    element_id: int
    section: WallSection
    length: float
    in_plane: bool
    """The pair leans along the web wall; else across it, as two C facing each other."""
    towards: np.ndarray
    """The direction that a positive moment compresses."""
    quake_axial: np.ndarray
    quake_moment: np.ndarray
    quake_shear: np.ndarray
    axial: np.ndarray
    """Without the earthquake, as the two that follow."""
    moment: np.ndarray
    shear: np.ndarray


def _amplified(whole: np.ndarray, quake: np.ndarray) -> np.ndarray:
    """The shear of a coupled wall with its earthquake part times 4 (H8.3c)."""
    return np.asarray(np.abs(whole - quake) + SHEAR_AMPLIFICATION * np.abs(quake))


class _Check:
    """One run of the check: what the walls, the beams and the pairs share."""

    def __init__(self, project: Any, results: Mapping[int, Any], settings: DesignSettings) -> None:
        self.project = project
        self.settings = settings
        self.used = used_by(project, settings)
        self.reader = _WallReader(project, results, settings)
        self.report = WallReport(notes=list(self.reader.notes))
        self.sections = {
            item.name: section_of(item, project.meta.units) for item in self.used.values()
        }
        self.lines = wall_lines(project, self.used)
        self.pairs = coupled_systems(project, self.used, self.lines)
        self.heights = {e.id: line.height for line in self.lines for e in line.elements}
        self.bases = {line.elements[0].id for line in self.lines}

    def run(self) -> WallReport:
        thickness: dict[int, float] = {}
        for pair in self.pairs:
            widest = max(self._wall(self.lines[k].elements[0]).wall.thickness for k in pair.lines)
            thickness.update({e.id: widest for e in pair.beams})
        for element in self.project.elements:
            item = self.used.get(element.id)
            if isinstance(item, CompositeWall):
                self._wall_row(element, item)
            elif isinstance(item, FilledCouplingBeam):
                self._beam_row(element, item, thickness.get(element.id, 0.0))
        coupled = [self._pair_row(pair) for pair in self.pairs if self._is_coupled(pair)]
        self.report.systems = coupled
        self._notes()
        return self.report

    def _wall(self, element: Any) -> WallSection:
        found = self.sections[self.used[element.id].name]
        assert isinstance(found, WallSection)
        return found

    def _is_coupled(self, pair: CoupledPair) -> bool:
        return all(
            self._wall(self.lines[k].elements[0]).wall.system == "coupled" for k in pair.lines
        )

    def _notes(self) -> None:
        seismic = [
            i for i in self.used.values() if isinstance(i, CompositeWall) and i.system != "none"
        ]
        if not seismic:
            return
        if self.reader.every and not any(alt for _, alt in self.reader.seismic):
            self.report.notes.append(
                "No load set has an earthquake case of its own (EX, EQ Y…), so the shear of the "
                "walls is not amplified and the mechanism of H8.3c is not checked."
            )
        joined = {k for pair in self.pairs for k in pair.lines}
        alone = [
            line
            for k, line in enumerate(self.lines)
            if k not in joined and self._wall(line.elements[0]).wall.system == "coupled"
        ]
        if alone:
            self.report.notes.append(
                f"{len(alone)} wall(s) set as coupled (H8) have no coupling beam in the model."
            )

    # ── walls ───────────────────────────────────────────────────────
    def _wall_row(self, element: Any, wall: CompositeWall) -> None:
        section, method = self._wall(element), self.settings.method
        row = WallRow(
            element.id,
            element_label(element),
            wall.name,
            item_text(wall),
            section,
            ratio_limit=self.settings.ratio_limit,
        )
        self.report.walls.append(row)
        row.requirements = requirements(section)
        height = wall.height or self.heights.get(element.id, 0.0)
        if wall.system != "none" and height <= 0.0:
            row.notes.append("Not a vertical member: its height hw is not known.")
        elif wall.system != "none":
            row.seismic = seismic_requirements(
                section, height=height, ry=self.settings.ry, method=method
            )
        found = self.reader.forces(element, section, row.notes)
        if found is None:
            return
        row.length = self.reader.unsupported(element)
        if not self.reader.every:
            row.notes.append("No load set with results.")
            return
        shear, shear_across = found.shear, found.shear_across
        if wall.system == "coupled":
            whole, quake = self.reader.split(element, section)
            shear = _amplified(whole.shear, quake.shear)
            shear_across = _amplified(whole.shear_across, quake.shear_across)
        ratios = wall_ratios(
            section, found.axial, found.moment, shear, found.across, shear_across, method,
            length=row.length,
        )  # fmt: skip
        a, k = np.unravel_index(int(np.argmax(ratios)), ratios.shape)
        demand = WallDemand(
            float(found.axial[a, k]),
            float(found.moment[a, k]),
            float(shear[a, k]),
            float(found.across[a, k]),
            float(shear_across[a, k]),
        )
        row.check = check_wall(section, demand, method, length=row.length)
        row.load_set, row.station = self.reader.every[int(a)][0], float(k) / (STATIONS - 1)
        if wall.shape == "planar" and float(np.abs(found.shear_across).max()) > 0.0:
            row.notes.append(
                "The shear across a straight wall is not checked: I4.4 is for the shear in its plane."
            )
        if wall.system == "uncoupled" and element.id in self.bases:
            self._flexure_governs(row, section, found)

    def _flexure_governs(self, row: WallRow, section: WallSection, found: _Forces) -> None:
        """H7.2: at its plastic moment the wall has less shear than its strength (H7.7c too)."""
        assert row.check is not None
        start = self._base_station(self.project, row.element_id)
        moment, shear = found.moment[:, start], np.abs(found.shear[:, start])
        needed, largest = 0.0, 0.0
        for a in range(len(moment)):
            axial, positive = float(found.axial[a, start]), bool(moment[a] >= 0.0)
            if abs(moment[a]) > 0.0:
                mn = nominal_moment(section, axial, positive=positive)
                needed = max(needed, float(shear[a]) * mn / abs(float(moment[a])))
            largest = max(
                largest,
                foundation_moment(section, axial, positive=positive, ry=self.settings.ry),
            )
        vn = row.check.shear.nominal
        row.seismic.append(
            Requirement(
                "H7.2 Vn ≥ shear with the plastic moment",
                vn >= needed,
                f"{format_number(vn)} ≥ {format_number(needed)}",
            )
        )
        row.foundation = largest

    @staticmethod
    def _base_station(project: Any, element_id: int) -> int:
        """The station at the lower end of a member."""
        element = next(e for e in project.elements if e.id == element_id)
        low = {n.id: n.coords[VERTICAL_AXIS] for n in project.nodes if n.id in element.nodes[:2]}
        return 0 if low[element.nodes[0]] <= low[element.nodes[1]] else STATIONS - 1

    # ── coupling beams ──────────────────────────────────────────────
    def _beam_row(self, element: Any, beam: FilledCouplingBeam, thickness: float) -> None:
        section = self.sections[beam.name]
        assert isinstance(section, BeamSection)
        span = _clear_span(self.project, element, beam)
        row = BeamRow(
            element.id,
            element_label(element),
            beam.name,
            item_text(beam),
            span,
            section,
            ratio_limit=self.settings.ratio_limit,
        )
        self.report.beams.append(row)
        row.requirements = beam_requirements(
            section, span=span, wall_thickness=thickness, ry=self.settings.ry
        )
        if thickness <= 0.0:
            row.notes.append("It does not join two walls of the model.")
        found = self.reader.forces(element, section, row.notes)
        if found is None:
            return
        if not self.reader.every:
            row.notes.append("No load set with results.")
            return
        moment, shear = np.abs(found.moment).max(axis=1), np.abs(found.shear).max(axis=1)
        checks = [
            check_beam(
                section,
                moment=float(m),
                shear=float(v),
                span=span,
                ry=self.settings.ry,
                method=self.settings.method,
            )
            for m, v in zip(moment, shear, strict=True)
        ]
        k = max(range(len(checks)), key=lambda i: checks[i].ratio)
        row.check, row.load_set = checks[k], self.reader.every[k][0]
        row.moment, row.shear = float(moment[k]), float(shear[k])

    # ── the mechanism ───────────────────────────────────────────────
    def _pair_row(self, pair: CoupledPair) -> SystemRow:
        first, second = (self.lines[k] for k in pair.lines)
        members = (first.elements[0], second.elements[0])
        row = SystemRow(
            f"{element_label(members[0])} - {element_label(members[1])}",
            (members[0].id, members[1].id),
            len(pair.beams),
            ratio_limit=self.settings.ratio_limit,
        )
        self._proportions(row, pair)
        shared = [k for k in pair.lines if sum(k in p.lines for p in self.pairs) > 1]
        if shared:
            row.notes.append(
                "A wall of this pair is coupled on both sides: only the beams of this pair are in "
                "its forces."
            )
        run = second.base - first.base
        run[VERTICAL_AXIS] = 0.0
        distance = float(np.linalg.norm(run))
        if distance <= 0.0 or not self.reader.every:
            return row
        direction = run / distance
        hinges_of = self._hinges(pair)
        base = [self._base(e, direction) for e in members]
        for a, (label, quake) in enumerate(self.reader.seismic):
            if not quake:
                continue
            spectrum = any(c in self.reader.spectra for c in quake)
            hinges = [
                CouplingHinge(expected, span, float(demand[a]))
                for expected, span, demand in hinges_of
            ]
            sides = [float(np.sign(b.towards @ direction)) or 1.0 for b in base]
            own = [side * float(b.quake_moment[a]) for side, b in zip(sides, base, strict=True)]
            pull = [float(b.quake_axial[a]) for b in base]
            senses: tuple[float, ...] = (1.0, -1.0)
            if spectrum:  # peaks without sign: the largest sum, in both directions
                total = sum(abs(m) for m in own) + max(abs(p) for p in pull) * distance
            else:
                signed = sum(own) + 0.5 * (pull[0] - pull[1]) * distance
                total, senses = abs(signed), (1.0 if signed >= 0.0 else -1.0,)
            if total <= 0.0:
                continue
            for sense in senses:
                self._mechanism(row, label, a, base, sides, sense, hinges, total, distance)
        if row.demand is not None and row.demand.moment <= 0.0:
            row.notes.append(
                "The coupling beams carry more than the amplified overturning moment: the walls "
                "are left with the axial forces of the mechanism only."
            )
        if row.demand is None:
            row.notes.append("No load set has an earthquake that turns this pair over.")
        return row

    def _proportions(self, row: SystemRow, pair: CoupledPair) -> None:
        """``3 ≤ L/d ≤ 5`` in 90 % of the storeys (H8.1)."""
        coords = self.reader.coords
        good: dict[float, bool] = {}
        for element in pair.beams:
            beam = self.used[element.id]
            section = self.sections[beam.name]
            assert isinstance(beam, FilledCouplingBeam) and isinstance(section, BeamSection)
            level = round(float(coords[element.nodes[0]][VERTICAL_AXIS]), 3)
            fits = slender_enough(section, _clear_span(self.project, element, beam))
            good[level] = good.get(level, True) and fits
        share = 100.0 * sum(good.values()) / len(good)
        row.requirements.append(
            Requirement(
                "H8.1 storeys with 3 ≤ L/d ≤ 5, %", share >= 90.0, f"{format_number(share)} ≥ 90"
            )
        )

    def _hinges(self, pair: CoupledPair) -> list[tuple[float, float, np.ndarray]]:
        """``(Mp,exp, Lcb, seismic moment of each alternative)`` of every coupling beam."""
        out: list[tuple[float, float, np.ndarray]] = []
        for element in pair.beams:
            beam = self.used[element.id]
            section = self.sections[beam.name]
            assert isinstance(beam, FilledCouplingBeam) and isinstance(section, BeamSection)
            _, quake = self.reader.split(element, section)
            out.append(
                (
                    section.plastic_moment(ry=self.settings.ry, rc=RC),
                    _clear_span(self.project, element, beam),
                    np.abs(quake.moment).max(axis=1),
                )
            )
        return out

    def _base(self, element: Any, direction: np.ndarray) -> _Base:
        section = self._wall(element)
        whole, quake = self.reader.split(element, section)
        k = self._base_station(self.project, element.id)
        in_plane = abs(float(whole.towards @ direction)) >= abs(float(whole.sideways @ direction))
        moment, shear = ("moment", "shear") if in_plane else ("across", "shear_across")
        quake_moment, quake_shear = getattr(quake, moment)[:, k], getattr(quake, shear)[:, k]
        return _Base(
            element.id,
            section,
            self.reader.unsupported(element),
            in_plane,
            whole.towards if in_plane else whole.sideways,
            quake.axial[:, k],
            quake_moment,
            quake_shear,
            whole.axial[:, k] - quake.axial[:, k],
            getattr(whole, moment)[:, k] - quake_moment,
            getattr(whole, shear)[:, k] - quake_shear,
        )

    def _mechanism(
        self,
        row: SystemRow,
        label: str,
        a: int,
        base: list[_Base],
        sides: list[float],
        sense: float,
        hinges: list[CouplingHinge],
        overturning: float,
        distance: float,
    ) -> None:
        """Check both bases with the mechanism that leans towards ``sense`` and keep the worst."""
        method, ry = self.settings.method, self.settings.ry
        order = (0, 1) if sense > 0.0 else (1, 0)  # the wall in tension first
        axial = coupled_demand(hinges, overturning=overturning, distance=distance).axial
        forces = [float(base[order[0]].axial[a]) + axial, float(base[order[1]].axial[a]) - axial]
        positive = [sense * sides[k] >= 0.0 for k in order]
        stiffness = [
            cracked_rigidity(base[k].section, force, positive=up, in_plane=base[k].in_plane)
            for k, force, up in zip(order, forces, positive, strict=True)
        ]
        demand = coupled_demand(
            hinges,
            overturning=overturning,
            distance=distance,
            share_tension=stiffness[0] / sum(stiffness),
        )
        total_shear = sum(abs(float(b.quake_shear[a])) for b in base)
        checks: list[WallCheck] = []
        for i, k in enumerate(order):
            wall = base[k]
            seismic = (demand.tension_wall, demand.compression_wall)[i]
            moment = (seismic if positive[i] else -seismic) + float(wall.moment[a])
            shear = SHEAR_AMPLIFICATION * total_shear * stiffness[i] / sum(stiffness)
            shear += abs(float(wall.shear[a]))
            checks.append(
                check_wall(
                    wall.section,
                    WallDemand(forces[i], moment, shear)
                    if wall.in_plane
                    else WallDemand(forces[i], moment_across=moment, shear_across=shear),
                    method,
                    length=wall.length,
                )
            )
        if row.demand is not None and max(c.ratio for c in checks) <= row.ratio:
            return
        row.element_ids = (base[order[0]].element_id, base[order[1]].element_id)
        row.demand, row.load_set = demand, label
        row.tension, row.compression = checks
        row.foundation = tuple(  # type: ignore[assignment]
            foundation_moment(base[k].section, force, positive=up, ry=ry, in_plane=base[k].in_plane)
            for k, force, up in zip(order, forces, positive, strict=True)
        )


def composite_wall_check(
    project: Any, results: Mapping[int, Any], settings: DesignSettings | None = None
) -> WallReport:
    """Check every member with a wall or coupling beam section of ``settings``."""
    settings = settings or project.design or DesignSettings()
    if not used_by(project, settings):
        return WallReport(
            notes=[
                "No member has a composite wall section: name a frame section after one, or assign "
                "its analysis section."
            ]
        )
    return _Check(project, results, settings).run()


# ──────────────────────────── the proposal ────────────────────────────
#: Plate thicknesses to try, inches.
_PLATES = (0.1875, 0.25, 0.3125, 0.375, 0.4375, 0.5, 0.5625, 0.625, 0.75, 0.875, 1.0, 1.25, 1.5)


@dataclass
class PlateProposal:
    """The thinnest plates of one wall or coupling beam that pass, or none."""

    name: str
    current: str
    proposed: Item | None = None
    ratio: float = 0.0


def _with_plates(item: Item, t: float) -> Item | None:
    """``item`` with every plate of thickness ``t``; None when it is not possible."""
    fields = ("tf", "tw") if isinstance(item, FilledCouplingBeam) else ("plate", "end_plate")
    try:
        return type(item).model_validate({**item.model_dump(), **dict.fromkeys(fields, t)})
    except ValueError:
        return None


def propose_plates(
    project: Any, results: Mapping[int, Any], settings: DesignSettings, name: str
) -> PlateProposal:
    """The thinnest plates with which every member of ``name`` and its pairs pass.

    The forces are those of the present analysis: the stiffness changes with the plates.
    """
    found = settings.composite_walls
    assert found is not None
    item = found.by_name()[name.strip().upper()]
    inch, _ksi = code_units(project.meta.units)
    out = PlateProposal(name, item_text(item))
    beam = isinstance(item, FilledCouplingBeam)
    for t in _PLATES:
        trial = _with_plates(item, t * inch)
        if trial is None:
            continue
        key = "beams" if beam else "walls"
        items = [trial if i.name == item.name else i for i in getattr(found, key)]
        report = composite_wall_check(
            project,
            results,
            settings.model_copy(update={"composite_walls": found.model_copy(update={key: items})}),
        )
        ids = {r.element_id for r in report.walls if r.wall == item.name}
        ids |= {r.element_id for r in report.beams if r.beam == item.name}
        rows: list[WallRow | BeamRow | SystemRow] = [r for r in report.rows if r.element_id in ids]
        if not beam:
            rows += [r for r in report.systems if ids.intersection(r.element_ids)]
        if rows and all(r.status == "OK" for r in rows if r.status != "not checked"):
            out.proposed, out.ratio = trial, max(r.ratio for r in rows)
            break
    return out
