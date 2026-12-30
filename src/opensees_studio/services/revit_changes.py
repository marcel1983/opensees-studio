"""What changed here since the last file from Revit, to take it back to Revit.

The project is compared with the file it was last brought up to (``project.revit``):
a member with another section, one that is not Revit's, one that moved or is not here any
more. Loads, supports and shells stay here: Revit is where the building is drawn, not
where it is analysed.

No Qt, no OpenSees. The project is not changed.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from opensees_studio.core import Project
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.geometry.local_axes import frame_local_axes
from opensees_studio.core.labels import element_label
from opensees_studio.core.revit_changes import ChangedSection, RevitChanges, SectionChange
from opensees_studio.core.revit_exchange import Release, RevitMember, RevitReleases, RevitShape
from opensees_studio.core.revit_link import RevitLink
from opensees_studio.core.sections import (
    AngleShape,
    ChannelShape,
    PipeShape,
    RectShape,
    TeeShape,
    TubeShape,
    WideFlangeShape,
)
from opensees_studio.core.units import UnitSystem, length_scale
from opensees_studio.services.import_common import Vec
from opensees_studio.services.revit_import import (
    JOIN_TOLERANCE,
    ModelBuilder,
    RevitImportError,
    RevitImportOptions,
)

_SECTION_FIELDS = ("name", "A", "Iy", "Iz", "J")


def changes_for_revit(project: Project) -> RevitChanges:
    """The changes of ``project`` since its last import or update from Revit.

    Raises:
        RevitImportError: the project does not come from Revit.
    """
    if project.revit is None:
        raise RevitImportError(
            "This project was not imported from Revit, so there is nothing to compare it with."
        )
    return _Comparison(project, project.revit).run()


def exchange_shape(shape: Any, metre: float) -> RevitShape | None:
    """The dimensions of a section's shape in metres; None for a kind Revit's file has not.

    ``metre`` is one unit of length of the shape, in metres.
    """

    def record(kind: Any, d: float, *rest: float) -> RevitShape:
        names = ("b", "tw", "tf")
        return RevitShape(
            kind=kind,
            d=d * metre,
            **{name: v * metre for name, v in zip(names, rest, strict=False) if v},
        )

    if isinstance(shape, WideFlangeShape):
        return record("I", shape.d, shape.bf, shape.tw, shape.tf)
    if isinstance(shape, ChannelShape):
        return record("channel", shape.d, shape.bf, shape.tw, shape.tf)
    if isinstance(shape, TeeShape):
        return record("tee", shape.d, shape.bf, shape.tw, shape.tf)
    if isinstance(shape, AngleShape):
        return record("angle", shape.d, shape.b, shape.t, shape.t)
    if isinstance(shape, TubeShape):
        return record("tube", shape.d, shape.b, shape.t)
    if isinstance(shape, PipeShape):
        solid = shape.t >= shape.od / 2.0 * (1.0 - 1e-9)
        return record("round" if solid else "pipe", shape.od, 0.0, 0.0 if solid else shape.t)
    if isinstance(shape, RectShape):
        return record("rectangle", shape.d, shape.b)
    return None


class _Comparison:
    def __init__(self, project: Project, link: RevitLink) -> None:
        self.p = project
        self.link = link
        self.file = link.last_exchange()
        units = project.meta.units
        self.base = ModelBuilder(
            self.file,
            RevitImportOptions(units=units, include_panels=False, include_loads=False),
        )
        self.base.build_geometry()
        self.metre = length_scale(units, UnitSystem.SI_M_N)
        self.tol = JOIN_TOLERANCE / self.metre
        self.coords = {n.id: np.asarray(n.coords, dtype=float) for n in project.nodes}
        self.elements = {e.id: e for e in project.elements}
        self.p_sections = {s.id: s for s in project.sections}
        self.used: dict[int, ChangedSection] = {}
        # A type of Revit that is still what Revit sent, by its section here.
        self.types: dict[int, tuple[str, str]] = {}
        revit = {s.id: s for s in self.file.sections}
        for member in self.file.members:
            pieces = self.base.members.get(member.id)
            if not pieces or member.section not in revit:
                continue
            number = self._linked(pieces[0].section_id)
            if number is not None and self._as_sent(number, pieces[0].section_id):
                self.types[number] = (member.section, revit[member.section].name)

    def run(self) -> RevitChanges:
        changes: list[SectionChange] = []
        moved: list[str] = []
        deleted: list[str] = []
        lost: list[str] = []
        names = {s.id: s.name for s in self.file.sections}
        for member in self.file.members:
            old = self.base.members.get(member.id)
            if not old:
                continue  # too short to have been imported
            mine = [
                self.elements[i] for i in self.link.members.get(member.id, []) if i in self.elements
            ]
            if not mine:
                deleted.append(member.mark or f"Revit {member.id}")
                continue
            label = member.mark or element_label(mine[0])
            if self._has_moved(mine, old):
                moved.append(label)
            number = getattr(mine[0], "section_id", None)
            if number is None or any(getattr(e, "section_id", None) != number for e in mine):
                lost.append(label)
                continue
            before = old[0].section_id
            if number == self._linked(before) and self._as_sent(number, before):
                continue
            was = names.get(member.section or "", "")
            if self.p_sections[number].name == was:
                lost.append(label)  # the same type with other properties: Revit has only names
                continue
            changes.append(
                SectionChange(
                    member=member.id,
                    label=label,
                    was=was,
                    section=self._section(number),
                )
            )
        new = self._new_members(lost)
        return RevitChanges(
            document=self.link.document,
            sections=list(self.used.values()),
            section_changes=changes,
            new_members=new,
            moved=moved,
            deleted=deleted,
            not_written=lost,
        )

    # ── sections ──
    def _linked(self, base_section: int) -> int | None:
        """The project's section for one of the last file."""
        key = next(k for k, n in self.base.section_ids().items() if n == base_section)
        return self.link.sections.get(key)

    def _as_sent(self, number: int | None, base_section: int) -> bool:
        """Whether a section is still what Revit sent. Its material is no matter here."""
        mine, sent = self.p_sections.get(number or 0), self.base.sections[base_section - 1]
        if type(mine) is not type(sent):
            return False
        for name in _SECTION_FIELDS:
            a, b = getattr(mine, name), getattr(sent, name)
            if a != b and not (isinstance(a, float) and np.isclose(a, b, rtol=1e-6, atol=0.0)):
                return False
        return True

    def _section(self, number: int) -> str:
        """The id in the file of a section of the project, writing it the first time."""
        if number not in self.used:
            section = self.p_sections[number]
            type_id, name = self.types.get(number, (None, section.name))
            self.used[number] = ChangedSection(
                id=str(number),
                name=name or f"Section {number}",
                type_id=type_id,
                shape=exchange_shape(getattr(section, "shape", None), self.metre),
            )
        return str(number)

    # ── geometry ──
    def _has_moved(self, mine: list[Any], old: list[Any]) -> bool:
        """Whether an end of the member is not where Revit had it, whatever divides it."""
        ends = [self.base.nodes.coords[old[0].nodes[0]], self.base.nodes.coords[old[-1].nodes[1]]]
        points = [self.coords[n] for e in mine for n in e.nodes[:2]]
        length = sum(self._length(e) for e in mine)
        sent = sum(
            float(np.linalg.norm(np.subtract(*(self.base.nodes.coords[n] for n in e.nodes))))
            for e in old
        )
        return abs(length - sent) > 2.0 * self.tol or any(
            min(float(np.linalg.norm(p - end)) for p in points) > self.tol for end in ends
        )

    def _length(self, element: Any) -> float:
        i, j = (self.coords[n] for n in element.nodes[:2])
        return float(np.linalg.norm(j - i))

    # ── members added here ──
    def _new_members(self, lost: list[str]) -> list[RevitMember]:
        owned = {i for ids in self.link.members.values() for i in ids}
        rest = [e for e in self.p.elements if e.id not in owned and len(e.nodes) == 2]
        frames = [e for e in rest if isinstance(e, FRAME_ELEMENT_CLASSES)]
        # A truss, a link or a spring has no section Revit would know.
        lost += [element_label(e) for e in rest if e not in frames and self._length(e) > self.tol]
        materials = {number: key for key, number in self.link.materials.items() if key}
        out = []
        for chain in self._chains(frames):
            first, last = chain[0], chain[-1]
            i, j = self.coords[first.nodes[0]], self.coords[last.nodes[1]]
            axes = frame_local_axes(
                3, i.tolist(), j.tolist(), getattr(first, "local_axis_angle", 0.0)
            )
            if axes is None:
                continue
            x, _, (dx, dy, dz) = (np.round(a, 9) + 0.0 for a in axes)
            section = self.p_sections[first.section_id]
            out.append(
                RevitMember(
                    id=f"new-{first.id}",
                    mark=first.name,
                    role="column" if abs(x[2]) > 0.999 else "beam" if abs(x[2]) < 0.2 else "brace",
                    axis=[self._metres(i), self._metres(j)],
                    section=self._section(first.section_id),
                    material=materials.get(getattr(section, "material_id", None) or 0),
                    depth_direction=(float(dx), float(dy), float(dz)),
                    releases=RevitReleases(
                        start=self._released(first, "i"), end=self._released(last, "j")
                    ),
                )
            )
        return out

    def _metres(self, p: Vec) -> tuple[float, float, float]:
        x, y, z = (round(float(c) * self.metre, 9) + 0.0 for c in p)  # no "-0.0"
        return x, y, z

    @staticmethod
    def _released(element: Any, end: str) -> tuple[Release, ...]:
        names: dict[str, Release] = {"T": "torsion", "M2": "strong", "M3": "weak"}
        releases = getattr(element, "releases", None)
        released = getattr(releases, end).released if releases is not None else ()
        return tuple(names[r] for r in released if r in names)

    def _chains(self, frames: list[Any]) -> list[list[Any]]:
        """The members the elements were before a run divided them.

        Two elements in line, the second starting where the first ends, with the same
        section and turn and nothing released between them, are one member; a column is
        still one per storey.
        """
        starting: dict[int, list[Any]] = {}
        for element in frames:
            starting.setdefault(element.nodes[0], []).append(element)
        floors = [s.elevation for s in self.p.storeys]
        after: dict[int, Any] = {}
        for a in frames:
            for b in starting.get(a.nodes[1], []):
                if b.id != a.id and self._continues(a, b, floors):
                    after[a.id] = b
                    break
        follows = {b.id for b in after.values()}
        chains = []
        for element in frames:
            if element.id in follows:
                continue
            chain = [element]
            while chain[-1].id in after:
                chain.append(after[chain[-1].id])
            chains.append(chain)
        return chains

    def _continues(self, a: Any, b: Any, floors: list[float]) -> bool:
        if a.section_id != b.section_id or a.name != b.name:
            return False
        if getattr(a, "local_axis_angle", 0.0) != getattr(b, "local_axis_angle", 0.0):
            return False
        if self._released(a, "j") or self._released(b, "i"):
            return False
        u, v = (self.coords[e.nodes[1]] - self.coords[e.nodes[0]] for e in (a, b))
        u, v = u / np.linalg.norm(u), v / np.linalg.norm(v)
        if float(u @ v) < 1.0 - 1e-9:
            return False
        z = float(self.coords[a.nodes[1]][2])
        return not (abs(u[2]) > 0.999 and any(abs(z - f) <= self.tol for f in floors))
