"""Build a project from Revit's analytical model (an ``.osrevit`` file).

The file (:mod:`opensees_studio.core.revit_exchange`) is written by the add-in
inside Revit and says everything in SI and global axes; this module turns it
into joints, members, shells, supports and loads in the project's units:

- **Members** are one elastic beam-column per chord of their axis, their ends
  joined within :data:`JOIN_TOLERANCE`. A beam that lands in the middle of
  another is left as it is: Run divides the other one there (auto-mesh). The
  section stands along the direction Revit gives, whatever our default axes are.
- **Sections** named after an AISC v16 shape take the library's properties; any
  other takes Revit's own A, I and J where the family has them, and the
  dimensions of its shape for the rest. Each is linked to its material.
- **Panels** become shells meshed together (:mod:`core.panel_mesh`), so a floor
  is connected to its walls and beams, openings included.
- **Loads** keep their case: a line load goes to every member along it, or to
  the shell joints under it; an area load to the shells it covers.

What the file has and a model cannot carry is counted in ``dropped`` or said in
``notes``. No Qt, no OpenSees.
"""

from __future__ import annotations

import itertools
import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np
from pydantic import ValidationError

from opensees_studio.core import (
    ElasticBeamColumn,
    ElasticMembranePlateSection,
    ElasticSection,
    LinearTimeSeries,
    NodalLoad,
    Node,
    PlainLoadPattern,
    PointElementLoad,
    Project,
    ShellMITC4Element,
    StaticCase,
    SurfaceLoad,
    TrapezoidalElementLoad,
    UniformElementLoad,
)
from opensees_studio.core.combinations import CombinationTerm, LoadCombination
from opensees_studio.core.geometry import default_global_system
from opensees_studio.core.geometry.elements import SHELL_ELEMENT_CLASSES, ShellDKGTElement
from opensees_studio.core.geometry.frame_options import EndRelease, FrameReleases
from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.materials import ElasticIsotropic
from opensees_studio.core.panel_mesh import (
    Panel,
    PanelCells,
    mesh_panels,
    panel_contains,
    panel_normal,
)
from opensees_studio.core.project import ProjectMeta
from opensees_studio.core.revit_exchange import (
    EXCHANGE_FORMAT,
    EXCHANGE_VERSION,
    RevitAreaLoad,
    RevitExchange,
    RevitLineLoad,
    RevitMember,
    RevitPointLoad,
    RevitReleases,
    RevitSection,
    RevitShape,
)
from opensees_studio.core.revit_link import RevitLink, pack_exchange
from opensees_studio.core.section_outline import hint_regions
from opensees_studio.core.sections import (
    AngleShape,
    ChannelShape,
    PipeShape,
    RectShape,
    SectionShape,
    TeeShape,
    TubeShape,
    WideFlangeShape,
)
from opensees_studio.core.sections.geometry import section_properties
from opensees_studio.core.storeys import Storey
from opensees_studio.core.units import (
    UnitSystem,
    density_scale,
    force_scale,
    length_scale,
    moment_scale,
    stress_scale,
)
from opensees_studio.services.import_common import (
    CONCRETE_DEFAULTS,
    STEEL_DEFAULTS,
    NodePool,
    Vec,
    aisc_shape,
    thin_wall_torsion,
)

#: Ends closer than this are one joint, in metres: more than what a model drawn
#: by hand leaves between two axes meant to meet, less than any real offset.
JOIN_TOLERANCE = 0.005

#: Default largest side of the shells a panel is meshed into, in metres.
MESH_METRES = 1.0

#: What a panel without a thickness, or a member without a section, gets (metres).
DEFAULT_THICKNESS = 0.2
DEFAULT_SIDE = 0.3

_SI = UnitSystem.SI_M_N
_SYMMETRIC = (WideFlangeShape, TubeShape, PipeShape, RectShape)


class RevitImportError(RuntimeError):
    """The file cannot be read, or does not make a model."""


@dataclass
class RevitImportOptions:
    """What to take from the file, and how."""

    units: UnitSystem = UnitSystem.SI_M_KN
    include_panels: bool = True
    include_loads: bool = True
    self_weight: bool = True
    """Add the members' and shells' own weight to the first dead load case.

    Revit's load cases do not carry it: a dead case holds only what was drawn."""
    mesh_size: float = MESH_METRES
    """Largest side of the shells a panel is meshed into, in metres."""


@dataclass
class RevitImport:
    """The project an import produced, and what it could not carry."""

    project: Project
    exchange: RevitExchange
    notes: list[str] = field(default_factory=list)
    dropped: Counter[str] = field(default_factory=Counter)

    def summary(self) -> str:
        project = self.project
        shells = sum(isinstance(e, SHELL_ELEMENT_CLASSES) for e in project.elements)
        text = (
            f"{len(project.nodes)} node(s), {len(project.elements) - shells} member(s), "
            f"{shells} shell(s), {len(project.sections)} section(s), "
            f"{len(project.load_patterns)} load pattern(s), "
            f"{len(project.combinations)} combination(s)."
        )
        if self.dropped:
            left = "; ".join(f"{count} × {what}" for what, count in sorted(self.dropped.items()))
            text += f" Not imported: {left}."
        return text


def read_exchange(path: str | Path) -> RevitExchange:
    """Read and check the file, without building anything.

    Raises:
        RevitImportError: unreadable, not one of these files, or written by a
            newer add-in than this program understands.
    """
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RevitImportError(f"{path.name} could not be read: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != EXCHANGE_FORMAT:
        raise RevitImportError(
            f"{path.name} is not a file of the OpenSees Studio add-in for Revit."
        )
    version = data.get("version")
    if isinstance(version, int) and version > EXCHANGE_VERSION:
        raise RevitImportError(
            f"{path.name} was written by a newer add-in (format {version}, this program reads "
            f"up to {EXCHANGE_VERSION}). Update OpenSees Studio."
        )
    try:
        return RevitExchange.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise RevitImportError(f"{path.name} is not valid at {where}: {first['msg']}") from exc


def import_revit(path: str | Path, options: RevitImportOptions | None = None) -> RevitImport:
    """Read ``path`` and build a new project from Revit's analytical model.

    Raises:
        RevitImportError: see :func:`read_exchange`; also when the file has no
            member nor panel, or makes a model the project refuses.
    """
    path = Path(path)
    return build_project(read_exchange(path), options, name=path.stem)


def build_project(
    exchange: RevitExchange, options: RevitImportOptions | None = None, *, name: str = "Revit model"
) -> RevitImport:
    """The project an exchange file describes; see :func:`import_revit`."""
    return ModelBuilder(exchange, options or RevitImportOptions()).build(name)


def _vec(p: Sequence[float]) -> Vec:
    return np.asarray(p, dtype=float)


def _forces(force: Vec, moment: Vec) -> tuple[float, float, float, float, float, float]:
    return cast(
        "tuple[float, float, float, float, float, float]",
        tuple(float(v) for v in (*force, *moment)),
    )


class ModelBuilder:
    """Turns an exchange into the objects of a project.

    :meth:`build` makes a whole project. ``services.revit_update`` runs its parts: the
    members and panels as Revit has them, then the supports and the loads on the joints
    and elements a project already has (:meth:`attach`).
    """

    def __init__(self, exchange: RevitExchange, options: RevitImportOptions) -> None:
        if not (math.isfinite(options.mesh_size) and options.mesh_size > 0.0):
            raise RevitImportError("The shell size must be positive.")
        self.x = exchange
        self.o = options
        u = options.units
        self.length = length_scale(_SI, u)
        self.force = force_scale(_SI, u)
        self.moment = moment_scale(_SI, u)
        self.stress = stress_scale(_SI, u)
        self.density = density_scale(_SI, u)
        self.tol = JOIN_TOLERANCE * self.length
        self.nodes = NodePool(self.tol)
        self.materials: list[Any] = []
        self.sections: list[Any] = []
        self.elements: list[Any] = []
        self.members: dict[str, list[ElasticBeamColumn]] = {}
        self.panels: dict[str, tuple[Panel, list[Any]]] = {}
        self.notes = list(exchange.notes)
        self.dropped: Counter[str] = Counter()
        self._revit_materials = {m.id: m for m in exchange.materials}
        self._revit_sections = {s.id: s for s in exchange.sections}
        self._material_ids: dict[str | None, int] = {}
        self._section_ids: dict[tuple[Any, ...], int] = {}
        self.storey_ids: dict[str, int] = {}
        self._patterns: dict[str, PlainLoadPattern] = {}

    # ── the whole ──
    def build(self, name: str) -> RevitImport:
        if not self.x.members and not (self.x.panels and self.o.include_panels):
            raise RevitImportError(
                "The file has no analytical member nor panel. In Revit, create the analytical "
                "model first (Analyze → Analytical Automation) and export again."
            )
        self._build_members()
        if self.o.include_panels:
            self._build_panels()
        elif self.x.panels:
            self.dropped["floor or wall panel (left out by choice)"] += len(self.x.panels)
        self.build_supports()
        patterns, cases, combinations = (
            self._build_loads() if self.o.include_loads else ([], [], [])
        )
        used = {n for e in self.elements for n in e.nodes}
        try:
            project = Project(
                meta=ProjectMeta(
                    name=name,
                    description=self._description(),
                    units=self.o.units,
                ),
                ndm=3,
                ndf=6,
                coord_systems=[default_global_system()],
                nodes=[self._node(nid) for nid in sorted(used)],
                materials=self.materials,
                sections=self.sections,
                elements=self.elements,
                storeys=self.storeys(used),
                time_series=[LinearTimeSeries(id=1, name="Linear")] if patterns else [],
                load_patterns=[*patterns],
                analyses=[*cases],
                combinations=combinations,
                revit=self._link(),
            )
            project.validate_references()
        except (ValidationError, ValueError) as exc:
            detail = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
            raise RevitImportError(f"The file does not make a valid project: {detail}") from exc
        return RevitImport(project, self.x, self.notes, self.dropped)

    def build_geometry(self) -> None:
        """Materials, sections, members and panels, on joints of their own."""
        self._build_members()
        if self.o.include_panels:
            self._build_panels()

    def attach(
        self,
        nodes: NodePool,
        members: dict[str, list[Any]],
        panels: dict[str, list[Any]],
    ) -> None:
        """Take the joints and elements a project has for this file's members and panels."""
        self.nodes = nodes
        self.members = members
        self.elements = [e for pieces in members.values() for e in pieces]
        self.panels = {
            panel.id: (
                Panel(
                    [self._at(p) for p in panel.contour],
                    [[self._at(p) for p in ring] for ring in panel.openings],
                ),
                panels[panel.id],
            )
            for panel in self.x.panels
            if panel.id in panels
        }

    def material_ids(self) -> dict[str, int]:
        """Revit's material (empty for "none") to the one built for it."""
        return {ref or "": number for ref, number in self._material_ids.items()}

    def section_ids(self) -> dict[str, int]:
        """What a section was built from, as text, to the section."""
        return {json.dumps(key): number for key, number in self._section_ids.items()}

    def _link(self) -> RevitLink:
        numbers = {key: pattern.id for key, pattern in self._patterns.items()}
        return RevitLink(
            document=self.x.source.document,
            exported_at=self.x.source.exported_at,
            include_panels=self.o.include_panels,
            include_loads=self.o.include_loads,
            mesh_size=self.o.mesh_size,
            exchange=pack_exchange(self.x),
            materials=self.material_ids(),
            sections=self.section_ids(),
            members={key: [e.id for e in pieces] for key, pieces in self.members.items()},
            panels={key: [e.id for e in shells] for key, (_, shells) in self.panels.items()},
            storeys=self.storey_ids,
            patterns=numbers,
            cases=numbers,
            combinations={c.id: k for k, c in enumerate(self.x.combinations, start=1)}
            if self.o.include_loads
            else {},
        )

    def _description(self) -> str:
        source = self.x.source
        parts = [p for p in (source.document, source.application, source.exported_at) if p]
        return "Imported from Revit" + (f" ({', '.join(parts)})." if parts else ".")

    def _node(self, nid: int) -> Node:
        x, y, z = (float(c) for c in self.nodes.coords[nid])
        return Node(
            id=nid,
            coords=(x, y, z),
            restraint=tuple(self.nodes.restraint[nid]),  # type: ignore[arg-type]
            spring=tuple(self.nodes.spring[nid]),  # type: ignore[arg-type]
        )

    def storeys(self, used: set[int]) -> list[Storey]:
        """The levels above the lowest joint and not above the highest one."""
        if not used:
            return []
        heights = [float(self.nodes.coords[n][2]) for n in used]
        low, high = min(heights) + self.tol, max(heights) + self.tol
        storeys: list[Storey] = []
        for level in sorted(self.x.levels, key=lambda level: level.elevation):
            z = level.elevation * self.length
            if not low < z <= high or (storeys and z - storeys[-1].elevation <= self.tol):
                continue
            number = len(storeys) + 1
            storeys.append(Storey(id=number, name=level.name or f"Storey {number}", elevation=z))
            self.storey_ids[level.id] = number
        return storeys

    def _at(self, p: Sequence[float]) -> Vec:
        return self._clean(_vec(p) * self.length)

    @staticmethod
    def _clean(p: Vec) -> Vec:
        """A coordinate without the noise of a change of axes or units (2.9999999999996)."""
        clean: Vec = np.round(p, 9) + 0.0
        return clean

    # ── materials and sections ──
    def _material(self, ref: str | None) -> int:
        if ref in self._material_ids:
            return self._material_ids[ref]
        revit = self._revit_materials.get(ref) if ref is not None else None
        kind = revit.kind if revit is not None else "other"
        name = revit.name if revit is not None else "Default steel"
        defaults = CONCRETE_DEFAULTS if kind == "concrete" else STEEL_DEFAULTS
        e = revit.E if revit is not None else None
        nu = revit.nu if revit is not None else None
        if nu is None and revit is not None and revit.E and revit.G:
            nu = min(max(revit.E / (2.0 * revit.G) - 1.0, 0.0), 0.499)
        density = revit.density if revit is not None else None
        missing = [
            label
            for label, value in (("modulus", e), ("density", density))
            if value is None and revit is not None
        ]
        if missing:
            what = "concrete" if kind == "concrete" else "steel"
            self.notes.append(
                f"Material '{name}' gives no {' nor '.join(missing)}: {what} default used."
            )
        elif revit is None:
            self.notes.append("Some members or panels have no material in Revit: steel was used.")
        fy = revit.fy if revit is not None and kind == "steel" else None
        fu = revit.fu if revit is not None and kind == "steel" else None
        fc = revit.fc if revit is not None and kind == "concrete" else None
        material = ElasticIsotropic(
            id=len(self.materials) + 1,
            name=name,
            E=(e or defaults["E"]) * self.stress,
            nu=nu if nu is not None else defaults["nu"],
            rho=(density if density is not None else defaults["density"]) * self.density,
            Fy=fy * self.stress if fy else None,
            Fu=fu * self.stress if fu else None,
            fc=fc * self.stress if fc else None,
        )
        self.materials.append(material)
        self._material_ids[ref] = material.id
        return material.id

    def _shape(self, shape: RevitShape | None) -> SectionShape | None:
        """The drawing hint of a shape's dimensions, None when one it needs is missing."""
        if shape is None:
            return None
        d, b, tw, tf = (
            None if v is None else v * self.length for v in (shape.d, shape.b, shape.tw, shape.tf)
        )
        assert d is not None
        try:
            if shape.kind == "round":
                return PipeShape(od=d, t=d / 2.0)
            if shape.kind == "pipe" and tw:
                return PipeShape(od=d, t=tw)
            if shape.kind == "rectangle" and b:
                return RectShape(d=d, b=b)
            if shape.kind == "tube" and b and tw:
                return TubeShape(d=d, b=b, t=tw)
            if shape.kind == "angle" and (tf or tw):
                return AngleShape(d=d, b=b or d, t=tf or tw or 0.0)
            if b and tw and tf:
                if shape.kind == "I":
                    return WideFlangeShape(d=d, bf=b, tw=tw, tf=tf)
                if shape.kind == "channel":
                    return ChannelShape(d=d, bf=b, tw=tw, tf=tf)
                if shape.kind == "tee":
                    return TeeShape(d=d, bf=b, tw=tw, tf=tf)
        except ValidationError:
            return None
        return None

    def _properties(
        self, section: RevitSection | None
    ) -> tuple[float, float, float, float, SectionShape | None]:
        """``(A, I strong, I weak, J, shape)`` in the project's units."""
        k = self.length
        if section is not None:
            library = aisc_shape([section.name])
            if library is not None:
                from opensees_studio.core.aisc import SOURCE_UNITS, shape_hint

                f = length_scale(SOURCE_UNITS, self.o.units)
                return (
                    library.area * f**2,
                    library.ix * f**4,
                    (library.iy or library.ix) * f**4,
                    (library.j or 0.0) * f**4,
                    shape_hint(library, f),
                )
            shape = self._shape(section.shape)
            computed: tuple[float, float, float, float] | None = None
            if shape is not None:
                p = section_properties(hint_regions(shape, 2), plastic=False)
                computed = (p.A, p.Iz, p.Iy, thin_wall_torsion(shape))
            given = (
                section.A and section.A * k**2,
                section.I_strong and section.I_strong * k**4,
                section.I_weak and section.I_weak * k**4,
                section.J and section.J * k**4,
            )
            if computed is not None:
                a, strong, weak, j = (g or c for g, c in zip(given, computed, strict=True))
                return a, strong, weak, j, shape
            if given[0] and given[1] and given[2]:
                if given[3] is None:
                    self.notes.append(
                        f"Section '{section.name}' gives no torsion constant: a hundredth of its "
                        "smaller inertia was used."
                    )
                return given[0], given[1], given[2], given[3] or 0.01 * given[2], None
        side = DEFAULT_SIDE * k
        square = RectShape(d=side, b=side)
        self.notes.append(
            f"{'Members without a section' if section is None else f'Section {section.name!r}'}: "
            f"no properties nor dimensions in Revit, a {DEFAULT_SIDE * 1000:g} mm square stands in."
        )
        return side**2, side**4 / 12, side**4 / 12, thin_wall_torsion(square), square

    def _frame_section(self, member: RevitMember) -> int:
        section = self._revit_sections.get(member.section) if member.section else None
        key = ("frame", section.id if section else None, member.material)
        if key in self._section_ids:
            return self._section_ids[key]
        area, strong, weak, j, shape = self._properties(section)
        material_id = self._material(member.material)
        material = self.materials[material_id - 1]
        base = section.name if section else "Section"
        taken = {s.name for s in self.sections}
        name = base if base not in taken else f"{base} ({material.name})"
        from opensees_studio.core.section_materials import linked

        self.sections.append(
            linked(
                ElasticSection(
                    id=len(self.sections) + 1,
                    name=name,
                    E=material.E,
                    G=material.E / (2.0 * (1.0 + material.nu)),
                    A=area,
                    # A 3D shape stands with its depth along local z: strong bending is about y.
                    Iy=strong,
                    Iz=weak,
                    J=j,
                    shape=shape,
                ),
                material,
                self.o.units,
            )
        )
        self._section_ids[key] = len(self.sections)
        return len(self.sections)

    def _shell_section(self, thickness: float | None, material_ref: str | None) -> int:
        if thickness is None:
            thickness = DEFAULT_THICKNESS
            self.notes.append(
                f"A panel has no thickness in Revit: {DEFAULT_THICKNESS * 1000:g} mm was used."
            )
        h = thickness * self.length
        key = ("shell", round(thickness, 6), material_ref)
        if key in self._section_ids:
            return self._section_ids[key]
        material = self.materials[self._material(material_ref) - 1]
        from opensees_studio.core.units import gravity

        self.sections.append(
            ElasticMembranePlateSection(
                id=len(self.sections) + 1,
                name=f"{material.name} t={thickness * 1000:g} mm",
                E=material.E,
                nu=material.nu,
                h=h,
                rho=material.rho,
                unit_weight=material.rho * gravity(self.o.units),
            )
        )
        self._section_ids[key] = len(self.sections)
        return len(self.sections)

    # ── members ──
    def _build_members(self) -> None:
        marks = Counter(m.mark for m in self.x.members if m.mark)
        for member in self.x.members:
            ids: list[int] = []
            for p in member.axis:
                nid = self.nodes.add(self._at(p))
                if not ids or ids[-1] != nid:
                    ids.append(nid)
            if len(ids) < 2:
                self.dropped["member shorter than the joining tolerance"] += 1
                continue
            section_id = self._frame_section(member)
            shape = self.sections[section_id - 1].shape
            releases = member.releases
            if "torsion" in releases.start and "torsion" in releases.end:
                # Free to spin about its axis: a mechanism, and not what a pin means.
                kept = tuple(r for r in releases.end if r != "torsion")
                releases = releases.model_copy(update={"end": kept})
                self.dropped["torsion release at the second end of a member"] += 1
            pieces: list[ElasticBeamColumn] = []
            for k, (i, j) in enumerate(itertools.pairwise(ids)):
                named = member.mark if marks[member.mark] == 1 and len(ids) == 2 else ""
                pieces.append(
                    ElasticBeamColumn(
                        id=len(self.elements) + 1,
                        name=named,
                        nodes=(i, j),
                        section_id=section_id,
                        local_axis_angle=self._angle(member, i, j, shape),
                        releases=self._releases(releases, first=k == 0, last=k == len(ids) - 2),
                    )
                )
                self.elements.append(pieces[-1])
            self.members[member.id] = pieces

    def _angle(self, member: RevitMember, i: int, j: int, shape: Any) -> float:
        """The turn about the axis that puts local z along Revit's depth direction."""
        if member.depth_direction is None:
            return 0.0
        axes = frame_local_axes(
            3, self.nodes.coords[i].tolist(), self.nodes.coords[j].tolist(), 0.0
        )
        if axes is None:
            return 0.0
        _, y, z = axes
        depth = _vec(member.depth_direction)
        across, along = float(depth @ y), float(depth @ z)
        if math.hypot(across, along) < 1e-6 * max(float(np.linalg.norm(depth)), 1e-12):
            self.dropped["section direction along its own member"] += 1
            return 0.0
        # Turning z by a positive angle about x takes it towards -y.
        angle = math.degrees(math.atan2(-across, along))
        if shape is None or isinstance(shape, _SYMMETRIC):
            angle = (angle + 90.0) % 180.0 - 90.0  # upside down is the same section
        angle = round(angle, 6)
        return 0.0 if angle == 0.0 else angle

    def _releases(self, revit: RevitReleases, *, first: bool, last: bool) -> FrameReleases:
        names = {"torsion": "T", "strong": "M2", "weak": "M3"}

        def end(released: tuple[str, ...], here: bool) -> EndRelease:
            if not here:
                return EndRelease()
            lost = [r for r in released if r not in names]
            if lost:
                self.dropped["axial or shear end release"] += len(lost)
            return EndRelease(released=tuple(names[r] for r in released if r in names))  # type: ignore[misc]

        return FrameReleases(i=end(revit.start, first), j=end(revit.end, last))

    def _span(self, element: Any) -> tuple[Vec, Vec]:
        return self.nodes.coords[element.nodes[0]], self.nodes.coords[element.nodes[1]]

    # ── panels ──
    def _build_panels(self) -> None:
        panels = [
            Panel(
                [self._at(p) for p in panel.contour],
                [[self._at(p) for p in ring] for ring in panel.openings],
            )
            for panel in self.x.panels
        ]
        lines = [self._span(e) for e in self.elements]
        points = [self._at(s.points[0]) for s in self.x.supports if len(s.points) == 1]
        for support in self.x.supports:
            if len(support.points) == 2:
                lines.append((self._at(support.points[0]), self._at(support.points[1])))
        if self.o.include_loads:
            points += [self._at(load.point) for load in self.x.point_loads]
            lines += [(self._at(load.start), self._at(load.end)) for load in self.x.line_loads]
            for load in self.x.area_loads:
                for ring in ([load.contour] if load.contour else []) + load.openings:
                    corners = [self._at(p) for p in ring]
                    lines += [(corners[k - 1], corners[k]) for k in range(len(corners))]
        meshed = mesh_panels(
            panels,
            size=self.o.mesh_size * self.length,
            tolerance=self.tol,
            lines=lines,
            points=points,
        )
        for revit, panel, result in zip(self.x.panels, panels, meshed, strict=True):
            if result.problem:
                self.dropped["floor or wall panel that could not be meshed"] += 1
                self.notes.append(f"Panel {revit.mark or revit.id}: {result.problem}")
                continue
            section_id = self._shell_section(revit.thickness, revit.material)
            self.panels[revit.id] = (panel, self._shells(result, section_id))

    def _shells(self, result: PanelCells, section_id: int) -> list[Any]:
        shells: list[Any] = []
        for cell in result.cells:
            nodes: Any = tuple(self.nodes.add(self._clean(p)) for p in cell)
            if len(set(nodes)) != len(nodes):
                self.dropped["shell cell smaller than the joining tolerance"] += 1
                continue
            cls: Any = ShellMITC4Element if len(nodes) == 4 else ShellDKGTElement
            shells.append(cls(id=len(self.elements) + 1, nodes=nodes, section_id=section_id))
            self.elements.append(shells[-1])
        return shells

    # ── supports ──
    def build_supports(self) -> None:
        """Write the file's supports on the joints (``nodes.restraint`` and ``spring``)."""
        for support in self.x.supports:
            fixity: list[Any] = list(support.fixity)
            if support.axes is not None:
                turned = self._global_fixity(fixity, [_vec(a) for a in support.axes])
                if turned is None:
                    self.dropped["support inclined to the global axes"] += 1
                    continue
                fixity = turned
            line = len(support.points) == 2
            if line and any(not isinstance(f, str) for f in fixity):
                self.dropped["spring of a line support (its other directions were taken)"] += 1
                fixity = [f if isinstance(f, str) else "free" for f in fixity]
            ends = [self._at(p) for p in support.points]
            found = self._nodes_along(ends[0], ends[1]) if line else [self.nodes.find(ends[0])]
            nodes = [n for n in found if n is not None]
            if not nodes:
                self.dropped["support that no member or panel reaches"] += 1
            for nid in nodes:
                for slot, value in enumerate(fixity):
                    if value == "fixed":
                        self.nodes.restraint[nid][slot] = True
                    elif not isinstance(value, str):
                        k = self.force / self.length if slot < 3 else self.moment
                        self.nodes.spring[nid][slot] = value * k
        for nid, fixed in self.nodes.restraint.items():
            for slot in range(6):
                if fixed[slot]:
                    self.nodes.spring[nid][slot] = 0.0
        if not any(any(r) for r in self.nodes.restraint.values()) and not any(
            any(s) for s in self.nodes.spring.values()
        ):
            self.notes.append(
                "The file has no supports: assign them before running, or add boundary "
                "conditions in Revit and export again."
            )

    @staticmethod
    def _global_fixity(fixity: list[Any], axes: list[Vec]) -> list[Any] | None:
        """``fixity`` about the global axes, None when the axes are oblique and it matters."""
        out: list[Any] = [None] * 6
        for start in (0, 3):
            part = fixity[start : start + 3]
            if part[0] == part[1] == part[2]:
                out[start : start + 3] = part  # the same in every direction
                continue
            for value, axis in zip(part, axes, strict=True):
                k = int(np.argmax(np.abs(axis)))
                if abs(axis[k]) < (1.0 - 1e-6) * float(np.linalg.norm(axis)):
                    return None
                out[start + k] = value
        return out

    def _nodes_along(self, a: Vec, b: Vec) -> list[int]:
        """The joints on the segment ``a``-``b``, in order."""
        u = b - a
        length = float(np.linalg.norm(u))
        if length <= self.tol:
            nid = self.nodes.find(a)
            return [] if nid is None else [nid]
        ids = list(self.nodes.coords)
        if not ids:
            return []
        rel = np.array([self.nodes.coords[n] for n in ids]) - a
        t = rel @ u / length
        off = np.linalg.norm(rel - np.outer(t / length, u), axis=1)
        on = np.flatnonzero((off <= self.tol) & (t >= -self.tol) & (t <= length + self.tol))
        return [ids[int(k)] for k in sorted(on, key=lambda k: float(t[k]))]

    # ── loads ──
    def _build_loads(
        self,
    ) -> tuple[list[PlainLoadPattern], list[StaticCase], list[LoadCombination]]:
        patterns: list[PlainLoadPattern] = []
        cases: list[StaticCase] = []
        pattern_of = self._patterns
        for case in self.x.load_cases:
            pid = len(patterns) + 1
            name = case.name or f"Load case {pid}"
            pattern = PlainLoadPattern(id=pid, name=name, time_series_id=1)
            patterns.append(pattern)
            pattern_of[case.id] = pattern
            cases.append(StaticCase(id=pid, name=name, pattern_ids=[pid]))
        loads: list[RevitPointLoad | RevitLineLoad | RevitAreaLoad] = [
            *self.x.point_loads,
            *self.x.line_loads,
            *self.x.area_loads,
        ]
        for load in loads:
            target = pattern_of.get(load.case)
            if target is None:
                self.dropped["load whose load case is not in the file"] += 1
            else:
                self.put_load(target, load)
        if self.o.self_weight and patterns:
            dead = next((c for c in self.x.load_cases if c.nature == "dead"), None)
            if dead is None:
                self.notes.append("No dead load case in the file: the self weight was not added.")
            else:
                pattern_of[dead.id].self_weight = 1.0
                self.notes.append(
                    f"The self weight of the members and shells was added to '{dead.name}' "
                    "(Revit's cases do not carry it)."
                )
        numbers = {c.id: k for k, c in enumerate(self.x.combinations, start=1)}
        return patterns, cases, self.combinations({k: p.id for k, p in pattern_of.items()}, numbers)

    def put_load(
        self, pattern: PlainLoadPattern, load: RevitPointLoad | RevitLineLoad | RevitAreaLoad
    ) -> None:
        """Add one Revit load to ``pattern``, on whatever it acts."""
        if isinstance(load, RevitPointLoad):
            self._point_load(pattern, load)
        elif isinstance(load, RevitLineLoad):
            self._line_load(pattern, load)
        else:
            self._area_load(pattern, load)

    def combinations(
        self, case_ids: dict[str, int], numbers: dict[str, int]
    ) -> list[LoadCombination]:
        """The file's combinations that have a number in ``numbers``, over ``case_ids``."""
        out: list[LoadCombination] = []
        for combination in self.x.combinations:
            if combination.id not in numbers:
                continue
            terms: list[CombinationTerm] = []
            for term in combination.terms:
                source: Literal["case", "combination"]
                if term.ref in case_ids:
                    source, ref = "case", case_ids[term.ref]
                elif term.ref in numbers:
                    source, ref = "combination", numbers[term.ref]
                else:
                    self.dropped["combination term whose case is not in the file"] += 1
                    continue
                terms.append(CombinationTerm(source=source, ref_id=ref, factor=term.factor))
            out.append(
                LoadCombination(
                    id=numbers[combination.id],
                    name=combination.name or f"Combination {numbers[combination.id]}",
                    combination_type="Envelope" if combination.envelope else "LinearAdd",
                    terms=terms,
                )
            )
        return out

    def _local(self, element: Any, vector: Vec) -> Vec:
        i, j = self._span(element)
        axes = frame_local_axes(3, i.tolist(), j.tolist(), element.local_axis_angle)
        assert axes is not None  # its ends are two joints
        return np.array([float(vector @ axis) for axis in axes])

    def _bars(self, host: str | None) -> list[Any]:
        if host is not None and host in self.members:
            return list(self.members[host])
        return [e for pieces in self.members.values() for e in pieces]

    def _point_load(self, pattern: PlainLoadPattern, load: RevitPointLoad) -> None:
        point = self._at(load.point)
        force, moment = _vec(load.force) * self.force, _vec(load.moment) * self.moment
        nid = self.nodes.find(point)
        if nid is not None:
            pattern.nodal_loads.append(NodalLoad(node_id=nid, forces=_forces(force, moment)))
            return
        for element in self._bars(load.host):
            i, j = self._span(element)
            u = j - i
            t = float((point - i) @ u) / float(u @ u)
            if not 0.0 <= t <= 1.0 or float(np.linalg.norm(i + t * u - point)) > self.tol:
                continue
            if np.any(moment):
                self.dropped["moment applied between the ends of a member"] += 1
            if np.any(force):
                px, py, pz = (float(v) for v in self._local(element, force))
                pattern.point_loads.append(
                    PointElementLoad(element_id=element.id, px=px, py=py, pz=pz, x=t)
                )
            return
        self.dropped["point load on no member nor panel"] += 1

    def _line_load(self, pattern: PlainLoadPattern, load: RevitLineLoad) -> None:
        a, b = self._at(load.start), self._at(load.end)
        length = float(np.linalg.norm(b - a))
        if length <= self.tol:
            self.dropped["line load without a length"] += 1
            return
        if np.any(_vec(load.moment_start)) or np.any(_vec(load.moment_end)):
            self.dropped["moment per length of a line load"] += 1
        x = (b - a) / length
        k = self.force / self.length
        w0, w1 = _vec(load.force_start) * k, _vec(load.force_end) * k
        if load.projected:
            # Per length seen along each force component, so less per length of member.
            seen = np.sqrt(np.maximum(0.0, 1.0 - x**2))
            w0, w1 = w0 * seen, w1 * seen
        if not (np.any(w0) or np.any(w1)):
            return
        covered = self._load_bars(pattern, self._bars(load.host), a, x, length, w0, w1)
        if covered < length - self.tol and load.host in self.members:
            # Drawn on one member and running past it: the rest is on what continues it.
            others = [e for e in self._bars(None) if e not in self.members[load.host]]
            covered += self._load_bars(pattern, others, a, x, length, w0, w1)
        if covered > self.tol:
            if covered < length - 2.0 * self.tol:
                self.dropped["part of a line load beyond the members under it"] += 1
            return
        self._load_joints(pattern, self._nodes_along(a, b), a, x, length, w0, w1)

    def _load_bars(
        self,
        pattern: PlainLoadPattern,
        bars: list[Any],
        a: Vec,
        x: Vec,
        length: float,
        w0: Vec,
        w1: Vec,
    ) -> float:
        """Put the load on the members along its line; the length they cover."""
        covered = 0.0
        for element in bars:
            i, j = self._span(element)
            si, sj = float((i - a) @ x), float((j - a) @ x)
            if max(float(np.linalg.norm(p - a - s * x)) for p, s in ((i, si), (j, sj))) > self.tol:
                continue
            low, high = max(min(si, sj), 0.0), min(max(si, sj), length)
            if high - low <= self.tol:
                continue
            covered += high - low
            at = [min(max((s - si) / (sj - si), 0.0), 1.0) for s in (low, high)]
            w = [self._local(element, w0 + s / length * (w1 - w0)) for s in (low, high)]
            if at[0] > at[1]:
                at.reverse()
                w.reverse()
            edge = self.tol / abs(sj - si)
            at = [0.0 if at[0] <= edge else at[0], 1.0 if at[1] >= 1.0 - edge else at[1]]
            if at == [0.0, 1.0] and np.allclose(w[0], w[1], rtol=1e-9, atol=0.0):
                wx, wy, wz = (float(v) for v in w[0])
                pattern.element_loads.append(
                    UniformElementLoad(element_id=element.id, wx=wx, wy=wy, wz=wz)
                )
                continue
            pattern.distributed_loads.append(
                TrapezoidalElementLoad(
                    element_id=element.id,
                    x_start=at[0],
                    x_end=at[1],
                    wx_start=float(w[0][0]),
                    wy_start=float(w[0][1]),
                    wz_start=float(w[0][2]),
                    wx_end=float(w[1][0]),
                    wy_end=float(w[1][1]),
                    wz_end=float(w[1][2]),
                )
            )
        return covered

    def _load_joints(
        self,
        pattern: PlainLoadPattern,
        ids: list[int],
        a: Vec,
        x: Vec,
        length: float,
        w0: Vec,
        w1: Vec,
    ) -> None:
        """A line load over shells: linear between their joints, as forces on them."""
        s = [float((self.nodes.coords[n] - a) @ x) for n in ids]
        if len(ids) < 2 or s[0] > self.tol or s[-1] < length - self.tol:
            self.dropped["line load on no member nor panel"] += 1
            return
        total = {n: np.zeros(3) for n in ids}
        for (n, sn), (m, sm) in itertools.pairwise(zip(ids, s, strict=True)):
            wn, wm = (w0 + v / length * (w1 - w0) for v in (sn, sm))
            step = (sm - sn) / 6.0
            total[n] = total[n] + step * (2.0 * wn + wm)
            total[m] = total[m] + step * (wn + 2.0 * wm)
        for n, force in total.items():
            pattern.nodal_loads.append(NodalLoad(node_id=n, forces=_forces(force, np.zeros(3))))

    def _area_load(self, pattern: PlainLoadPattern, load: RevitAreaLoad) -> None:
        targets: list[tuple[Panel, list[Any]]]
        if load.host is not None and load.host in self.panels:
            targets = [self.panels[load.host]]
        elif load.contour is None:
            self.dropped["area load whose panel was not imported"] += 1
            return
        else:
            targets = list(self.panels.values())
        area = (
            Panel(
                [self._at(p) for p in load.contour],
                [[self._at(p) for p in ring] for ring in load.openings],
            )
            if load.contour
            else None
        )
        pressure = _vec(load.force) * self.force / self.length**2
        loaded = False
        for panel, shells in targets:
            normal = panel_normal(panel.contour)
            # Per area seen along each force component, so less per area of panel.
            value = pressure * np.abs(normal) if load.projected else pressure
            for shell in shells:
                centre = np.mean([self.nodes.coords[n] for n in shell.nodes], axis=0)
                if area is not None and not panel_contains(area, centre, self.tol):
                    continue
                loaded = True
                for direction, component in zip("XYZ", value, strict=True):
                    if component:
                        pattern.surface_loads.append(
                            SurfaceLoad(
                                element_id=shell.id,
                                value=float(component),
                                direction=cast("Literal['X', 'Y', 'Z']", direction),
                            )
                        )
        if not loaded:
            self.dropped["area load on no panel"] += 1
