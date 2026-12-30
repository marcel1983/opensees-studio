"""Bring a project up to a new export of the Revit model it was imported from.

Three models are compared: the last file (B, kept in ``project.revit``), the new one (N)
and the project as it is (P). What is the same in B and N is not touched, whatever the
project did with it. What changed in Revit is written to P, except where P no longer has
the value of B: then the user changed it too, theirs stays, and the report says so. An
element, load or case that is in P and in neither file was added here and stays.

Geometry is the exception: a member that moved in Revit is put where Revit says even if
it had been moved here, because half of each is no structure.

Members keep their element id, so whatever hangs from it (design lengths, groups, loads
added here, connections) stays with them; a joint that all its members left is moved
with them, with its springs and constraints. A panel whose shells change is meshed
again: a surface load or a group that covered all of its shells covers the new ones.
The supports and loads of B and N are worked out on the joints and elements P has, which
is what makes them comparable after Run has divided the members.

No Qt, no OpenSees. The project given is not changed.
"""

from __future__ import annotations

import itertools
import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from opensees_studio.core import LinearTimeSeries, Node, PlainLoadPattern, Project, StaticCase
from opensees_studio.core.diaphragms import constraints_without_nodes
from opensees_studio.core.geometry.elements import FRAME_ELEMENT_CLASSES
from opensees_studio.core.geometry.frame_options import FrameReleases
from opensees_studio.core.groups import prune_groups
from opensees_studio.core.joint_patterns import prune_joint_patterns
from opensees_studio.core.labels import element_label, node_label
from opensees_studio.core.revit_exchange import (
    RevitAreaLoad,
    RevitExchange,
    RevitLineLoad,
    RevitPointLoad,
)
from opensees_studio.core.revit_link import RevitLink, pack_exchange
from opensees_studio.core.section_materials import sync_material_links
from opensees_studio.core.support_springs import prune_support_springs
from opensees_studio.services.import_common import NodePool, Vec
from opensees_studio.services.revit_import import (
    ModelBuilder,
    RevitImportError,
    RevitImportOptions,
)

#: What the report counts, in the order it is shown.
KINDS = (
    "Materials",
    "Sections",
    "Members",
    "Floors and walls",
    "Joints with supports",
    "Storeys",
    "Load cases",
    "Loads",
    "Combinations",
)

_LOAD_FIELDS = (
    "nodal_loads",
    "element_loads",
    "distributed_loads",
    "point_loads",
    "surface_loads",
)
_ON_ELEMENTS = (
    "element_loads",
    "distributed_loads",
    "point_loads",
    "temperature_loads",
    "tendon_loads",
    "surface_loads",
)
_ON_NODES = ("nodal_loads", "imposed_displacements")

_RevitLoad = RevitPointLoad | RevitLineLoad | RevitAreaLoad
_Image = list[tuple[str, Any]]
"""What one Revit load is in a pattern: the pattern's field and the load, for each part."""


@dataclass
class Changes:
    """How many of one kind came, changed and went."""

    added: int = 0
    changed: int = 0
    removed: int = 0


@dataclass
class RevitUpdate:
    """The updated project, and what is different in it."""

    project: Project
    changes: dict[str, Changes]
    kept: list[str]
    """What changed in Revit and was left as the user has it."""
    notes: list[str]
    adopted: int = 0
    """Members added here that Revit has now too."""

    @property
    def is_empty(self) -> bool:
        return (
            not self.kept
            and not self.adopted
            and not any(c.added or c.changed or c.removed for c in self.changes.values())
        )

    def summary(self) -> str:
        parts = []
        for kind, c in self.changes.items():
            counts = [
                f"{n} {what}"
                for n, what in ((c.added, "new"), (c.changed, "changed"), (c.removed, "removed"))
                if n
            ]
            if counts:
                parts.append(f"{kind.lower()}: {', '.join(counts)}")
        return ("; ".join(parts) or "no changes") + "."


def update_from_revit(project: Project, exchange: RevitExchange) -> RevitUpdate:
    """``project`` as Revit has it now, with what was added to it here.

    Raises:
        RevitImportError: the project was not imported from Revit, the file is of another
            model, or the result is not a valid project.
    """
    if project.revit is None:
        raise RevitImportError(
            "This project was not imported from Revit, so there is nothing to compare the "
            "file with. Use File → Import → Revit Model."
        )
    return _Updater(project.model_copy(deep=True), project.revit, exchange).run()


# ── comparing ────────────────────────────────────────────────────────────


def _same(a: Any, b: Any) -> bool:
    """Equal, or a number equal but for its last digits."""
    if isinstance(a, float) and isinstance(b, float | int):
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def _same_object(a: Any, b: Any) -> bool:
    return type(a) is type(b) and all(
        _same(getattr(a, name), getattr(b, name)) for name in type(a).model_fields
    )


def _merge(mine: Any, base: Any, new: Any) -> tuple[Any, bool, bool]:
    """``(result, changed, kept)`` of the fields that differ between ``base`` and ``new``."""
    changed = kept = False
    update: dict[str, Any] = {}
    for name in type(new).model_fields:
        if name == "id":
            continue
        b, n = getattr(base, name, None), getattr(new, name)
        if _same(b, n):
            continue
        m = getattr(mine, name, None)
        if _same(m, n):
            continue
        if _same(m, b) and type(mine) is type(new):
            update[name] = n
            changed = True
        else:
            kept = True
    return (mine.model_copy(update=update) if update else mine), changed, kept


def _target(load: Any) -> int:
    return int(getattr(load, "element_id", 0) or getattr(load, "node_id", 0))


class _Updater:
    def __init__(self, project: Project, link: RevitLink, exchange: RevitExchange) -> None:
        self.p = project
        self.link = link.model_copy(deep=True)
        self.old_x = link.last_exchange()
        self.new_x = exchange
        self.options = RevitImportOptions(
            units=project.meta.units,
            include_panels=link.include_panels,
            include_loads=link.include_loads,
            self_weight=False,
            mesh_size=link.mesh_size,
        )
        self.b = ModelBuilder(self.old_x, self.options)
        self.n = ModelBuilder(self.new_x, self.options)
        self.tol = self.n.tol
        self.changes = {kind: Changes() for kind in KINDS}
        self.kept: list[str] = []
        self.notes: list[str] = []
        self.elements: dict[int, Any] = {e.id: e for e in project.elements}
        self.next_element = max(self.elements, default=0) + 1
        self.next_node = max((n.id for n in project.nodes), default=0) + 1
        self.left: set[int] = set()  # joints an element of Revit no longer uses
        self.gone: set[int] = set()  # element ids removed
        self.new_nodes: set[int] = set()
        self.adopted = 0

    # ── the whole ──
    def run(self) -> RevitUpdate:
        old_ids, new_ids = (
            {m.id for m in x.members} | {p.id for p in x.panels} for x in (self.old_x, self.new_x)
        )
        if not new_ids:
            raise RevitImportError("The file has no analytical member nor panel.")
        if old_ids and not old_ids & new_ids:
            raise RevitImportError(
                "No element of the file is one this project was imported with: it is another "
                "Revit model. Use File → Import → Revit Model to open it as a new project."
            )
        self.b.build_geometry()
        self.n.build_geometry()
        self.pool = self._pool()
        images = self._old_images()
        fixity = self._fixity(self.old_x, self.b)

        self._update_materials()
        self._update_sections()
        self._move_joints()
        self._update_members()
        self._update_panels()
        self._clean_up()
        self._update_supports(fixity)
        self._update_storeys()
        if self.link.include_loads:
            self._update_loads(images)
            self._update_combinations()
        return self._finish()

    def _finish(self) -> RevitUpdate:
        source = self.new_x.source
        self.link.document = source.document
        self.link.exported_at = source.exported_at
        self.link.exchange = pack_exchange(self.new_x)
        self.p.revit = self.link
        sync_material_links(self.p)
        try:
            self.p.validate_references()
        except ValueError as exc:
            raise RevitImportError(f"The update does not make a valid project: {exc}") from exc
        if self.adopted:
            self.notes.append(f"{self.adopted} member(s) added here are in Revit now too.")
        before = set(self.b.notes)
        self.notes += [note for note in self.n.notes if note not in before]
        dropped = self.n.dropped - self.b.dropped
        self.notes += [f"Not imported: {count} × {what}." for what, count in dropped.items()]
        return RevitUpdate(self.p, self.changes, self.kept, self.notes, self.adopted)

    def _pool(self) -> NodePool:
        pool = NodePool(self.tol)
        for node in self.p.nodes:
            pool.put(node.id, np.asarray(node.coords, dtype=float))
        return pool

    # ── materials and sections ──
    def _update_materials(self) -> None:
        old = {key: self.b.materials[i - 1] for key, i in self.b.material_ids().items()}
        self._merge_library(
            "Materials",
            self.p.materials,
            self.link.materials,
            old,
            {key: self.n.materials[i - 1] for key, i in self.n.material_ids().items()},
        )

    def _update_sections(self) -> None:
        def mapped(builder: ModelBuilder) -> dict[str, Any]:
            """A section made of the project's material, not of the builder's."""
            keys = {number: key for key, number in builder.material_ids().items()}
            out: dict[str, Any] = {}
            for key, number in builder.section_ids().items():
                section = builder.sections[number - 1]
                ref = getattr(section, "material_id", None)
                if ref is not None:
                    section = section.model_copy(
                        update={"material_id": self.link.materials[keys[ref]]}
                    )
                out[key] = section
            return out

        self._merge_library(
            "Sections", self.p.sections, self.link.sections, mapped(self.b), mapped(self.n)
        )

    def _merge_library(
        self,
        kind: str,
        items: list[Any],
        ids: dict[str, int],
        old: dict[str, Any],
        new: dict[str, Any],
    ) -> None:
        """Materials or sections: one no longer used stays, it may be used here."""
        where = {item.id: k for k, item in enumerate(items)}
        for key, item in new.items():
            at = where.get(ids.get(key, 0))
            if at is None or key not in old:
                number = max((i.id for i in items), default=0) + 1
                items.append(item.model_copy(update={"id": number}))
                ids[key] = number
                self.changes[kind].added += 1
                continue
            items[at], changed, kept = _merge(items[at], old[key], item)
            self.changes[kind].changed += changed
            if kept:
                self.kept.append(f"{kind[:-1]} '{items[at].name}'")

    def _section_id(self, builder: ModelBuilder, element: Any) -> int:
        keys = {number: key for key, number in builder.section_ids().items()}
        return self.link.sections[keys[element.section_id]]

    # ── joints ──
    @staticmethod
    def _path(builder: ModelBuilder, pieces: Sequence[Any]) -> list[Vec]:
        """The points of a member's axis, as its file has them."""
        ids = [pieces[0].nodes[0], *(e.nodes[1] for e in pieces)]
        return [builder.nodes.coords[i] for i in ids]

    def _moved(self, a: list[Vec], b: list[Vec]) -> bool:
        return len(a) != len(b) or any(
            float(np.linalg.norm(p - q)) > self.tol for p, q in zip(a, b, strict=True)
        )

    def _move_joints(self) -> None:
        """Move with its members a joint that all of them left for the same place."""
        staying = NodePool(self.tol)  # where a member or an unchanged panel still has a joint
        elements = [e for pieces in self.n.members.values() for e in pieces]
        for key, (_, shells) in self.n.panels.items():
            if key in self.b.panels and not self._remeshed(key):
                elements += shells
        for element in elements:
            for corner in element.nodes:
                staying.add(self.n.nodes.coords[corner])
        to: dict[int, list[Vec]] = defaultdict(list)
        for key, old in self.b.members.items():
            new = self.n.members.get(key)
            if new is None:
                continue
            a, b = self._path(self.b, old), self._path(self.n, new)
            if len(a) == len(b):
                for p, q in zip(a, b, strict=True):
                    joint = self.b.nodes.find(p)
                    assert joint is not None  # it is one of its own
                    to[joint].append(q)
        moves: list[tuple[int, Vec]] = []
        for nid, targets in to.items():
            place, target = self.b.nodes.coords[nid], targets[0]
            if staying.find(place) is not None:
                continue  # something is still there
            if any(float(np.linalg.norm(t - target)) > self.tol for t in targets):
                continue
            mine = self.pool.find(place)
            if mine is not None:
                moves.append((mine, target))
        moving = {nid for nid, _ in moves}
        coords = {n.id: np.asarray(n.coords, dtype=float) for n in self.p.nodes}
        for nid, target in moves:
            other = self.pool.find(target)
            if other is None or other in moving:
                coords[nid] = target
        for k, node in enumerate(self.p.nodes):
            if node.id in moving:
                x, y, z = (float(c) for c in coords[node.id])
                self.p.nodes[k] = node.model_copy(update={"coords": (x, y, z)})
        self.pool = self._pool()

    def _joint(self, point: Vec) -> int:
        """The project's joint at ``point``, made when there is none."""
        found = self.pool.find(point)
        if found is not None:
            return found
        nid = self.next_node
        self.next_node += 1
        x, y, z = (float(c) for c in point)
        self.p.nodes.append(Node(id=nid, coords=(x, y, z)))
        self.pool.put(nid, point)
        self.new_nodes.add(nid)
        return nid

    # ── members ──
    def _update_members(self) -> None:
        for key, old in self.b.members.items():
            mine = self._in_order(key, self._path(self.b, old))
            new = self.n.members.get(key)
            if not mine:
                self.link.members.pop(key, None)  # deleted here: Revit does not bring it back
                if new is not None:
                    self._note_deleted(key)
            elif new is None:
                self._remove(mine)
                del self.link.members[key]
                self.changes["Members"].removed += 1
            else:
                self._update_member(key, mine, old, new)
        for key, new in self.n.members.items():
            if key not in self.b.members and not self._adopt(key, new):
                self.link.members[key] = [e.id for e in self._add_member(new)]
                self.changes["Members"].added += 1

    def _adopt(self, key: str, new: list[Any]) -> bool:
        """Take as the new member of Revit the one added here that is in its place.

        A member that went to Revit (``services.revit_changes``) comes back as a new one.
        """
        path = self._path(self.n, new)
        if len(path) != 2:
            return False
        a, b = path
        length = float(np.linalg.norm(b - a))
        x = (b - a) / length
        owned = {i for ids in self.link.members.values() for i in ids}

        def inside(p: Vec) -> bool:
            s = float((p - a) @ x)
            off = float(np.linalg.norm(p - a - s * x))
            return off <= self.tol and -self.tol <= s <= length + self.tol

        def size(element: Any) -> float:
            i, j = (self.pool.coords[n] for n in element.nodes)
            return float(np.linalg.norm(j - i))

        mine = [
            e
            for e in self.elements.values()
            if e.id not in owned
            and isinstance(e, FRAME_ELEMENT_CLASSES)
            and all(inside(self.pool.coords[n]) for n in e.nodes)
        ]
        if not mine or abs(sum(size(e) for e in mine) - length) > 2.0 * self.tol:
            return False
        self.link.members[key] = [e.id for e in mine]
        self.adopted += 1
        names = {s.id: s.name for s in self.p.sections}
        section = names[self._section_id(self.n, new[0])]
        if any(names.get(e.section_id or 0) != section for e in mine):
            self.kept.append(f"Section of member {element_label(mine[0])}, added here and in Revit")
        return True

    def _note_deleted(self, key: str) -> None:
        old = next((m for m in self.old_x.members if m.id == key), None)
        new = next((m for m in self.new_x.members if m.id == key), None)
        if old != new:
            mark = old.mark if old is not None and old.mark else key
            self.kept.append(f"Member '{mark}', deleted here")

    def _in_order(self, key: str, path: list[Vec]) -> list[Any]:
        """The elements a member is now, from its start to its end."""
        mine = [self.elements[i] for i in self.link.members.get(key, []) if i in self.elements]
        if len(mine) < 2:
            return mine
        points = np.array(path)

        def along(element: Any) -> float:
            centre = np.mean([self.pool.coords[n] for n in element.nodes[:2]], axis=0)
            total, best = 0.0, (math.inf, 0.0)
            for a, b in itertools.pairwise(points):
                u = b - a
                length = float(np.linalg.norm(u))
                t = min(max(float((centre - a) @ u) / length**2, 0.0), 1.0)
                best = min(best, (float(np.linalg.norm(a + t * u - centre)), total + t * length))
                total += length
            return best[1]

        return sorted(mine, key=along)

    def _update_member(self, key: str, mine: list[Any], old: list[Any], new: list[Any]) -> None:
        a, b = self._path(self.b, old), self._path(self.n, new)
        label = element_label(mine[0])
        was = self._attributes(self.b, old)
        now = self._attributes(self.n, new)
        changed = kept = False
        if self._moved(a, b):
            ends = [self.pool.coords[mine[0].nodes[0]], self.pool.coords[mine[-1].nodes[1]]]
            in_place = len(a) == len(b) == 2 and not self._moved(ends, b)
            if not in_place or len(mine) > 1:
                if self._moved(ends, [a[0], a[-1]]) and self._moved(ends, [b[0], b[-1]]):
                    self.notes.append(
                        f"{label} had been moved here and in Revit: it is where Revit has it."
                    )
                if len(a) == len(b) == 2:
                    mine = [self._whole(mine, self._joint(b[0]), self._joint(b[1]))]
                else:
                    mine = self._replace(mine, new)
            changed = True
        for name, value in now.items():
            if _same(was[name], value):
                continue
            did, left = self._set(mine, name, was[name], value)
            changed, kept = changed or did, kept or left
        self.link.members[key] = [e.id for e in mine]
        self.changes["Members"].changed += changed
        if kept:
            self.kept.append(f"Member {label}")

    def _attributes(self, builder: ModelBuilder, pieces: list[Any]) -> dict[str, Any]:
        return {
            "section_id": self._section_id(builder, pieces[0]),
            "local_axis_angle": pieces[0].local_axis_angle,
            "name": pieces[0].name,
            "i": pieces[0].releases.i,
            "j": pieces[-1].releases.j,
        }

    def _set(self, mine: list[Any], name: str, was: Any, value: Any) -> tuple[bool, bool]:
        """Write one attribute on the pieces that still have what Revit had."""
        changed = kept = False
        if name in ("i", "j"):
            at = 0 if name == "i" else len(mine) - 1
            releases = getattr(mine[at], "releases", None)
            if not isinstance(releases, FrameReleases):
                return False, True
            if _same(getattr(releases, name), value):
                return False, False
            if not _same(getattr(releases, name), was):
                return False, True
            self._write(mine, at, releases=releases.model_copy(update={name: value}))
            return True, False
        for at, element in enumerate(mine):
            if not hasattr(element, name):
                kept = True
            elif _same(getattr(element, name), value):
                continue
            elif _same(getattr(element, name), was):
                self._write(mine, at, **{name: value})
                changed = True
            elif name != "name":  # the pieces of a divided member have no name of theirs
                kept = True
        return changed, kept

    def _write(self, mine: list[Any], at: int, **update: Any) -> None:
        mine[at] = mine[at].model_copy(update=update)
        self.elements[mine[at].id] = mine[at]

    def _whole(self, mine: list[Any], i: int, j: int) -> Any:
        """One element from ``i`` to ``j`` in the place of the pieces of a member."""
        first, last = mine[0], mine[-1]
        for element in mine:
            self.left.update(element.nodes)
        update: dict[str, Any] = {"nodes": (i, j)}
        if len(mine) > 1:
            if hasattr(first, "releases") and hasattr(last, "releases"):
                update["releases"] = first.releases.model_copy(update={"j": last.releases.j})
            self._join_loads(mine)
            self._remove(mine[1:])
        whole = first.model_copy(update=update)
        self.elements[whole.id] = whole
        return whole

    def _join_loads(self, mine: list[Any]) -> None:
        """Leave on the first piece only the loads that every piece has."""
        ids = [e.id for e in mine]
        lost = 0
        for pattern in self._plain():
            for name in _ON_ELEMENTS:
                loads = getattr(pattern, name)
                on: dict[int, list[Any]] = {i: [] for i in ids}
                for load in loads:
                    if load.element_id in on:
                        on[load.element_id].append(load)
                if not any(on.values()):
                    continue
                even = name in ("element_loads", "temperature_loads")
                keep = [
                    load
                    for load in on[ids[0]]
                    if even
                    and all(
                        any(
                            _same_object(load, other.model_copy(update={"element_id": ids[0]}))
                            for other in on[i]
                        )
                        for i in ids[1:]
                    )
                ]
                lost += sum(
                    id(load) not in self.revit_loads for load in on[ids[0]] if load not in keep
                )
                kept_ids = {id(load) for load in keep}
                loads[:] = [
                    load for load in loads if load.element_id != ids[0] or id(load) in kept_ids
                ]
        if lost:
            self.notes.append(
                f"{element_label(mine[0])} moved in Revit: {lost} load(s) added here on a part "
                "of it were removed."
            )

    def _replace(self, mine: list[Any], new: list[Any]) -> list[Any]:
        """The chords of a curved member again, in the groups the old ones were in."""
        ids = {e.id for e in mine}
        groups = [g.id for g in self.p.groups if ids <= set(g.element_ids)]
        section = getattr(mine[0], "section_id", None)
        added = self._add_member(new)
        if section is not None:
            for k in range(len(added)):
                self._write(added, k, section_id=section)
        self._remove(mine)
        self._into_groups(groups, added)
        return added

    def _add_member(self, pieces: list[Any]) -> list[Any]:
        added = []
        for piece in pieces:
            i, j = (self._joint(self.n.nodes.coords[n]) for n in piece.nodes)
            added.append(self._new(piece, (i, j)))
        return added

    def _new(self, element: Any, nodes: tuple[int, ...]) -> Any:
        made = element.model_copy(
            update={
                "id": self.next_element,
                "nodes": nodes,
                "section_id": self._section_id(self.n, element),
            }
        )
        self.next_element += 1
        self.elements[made.id] = made
        return made

    def _remove(self, elements: Iterable[Any]) -> None:
        for element in elements:
            self.left.update(element.nodes)
            self.gone.add(element.id)
            self.elements.pop(element.id, None)

    def _into_groups(self, groups: list[int], elements: list[Any]) -> None:
        for k, group in enumerate(self.p.groups):
            if group.id in groups:
                ids = sorted({*group.element_ids, *(e.id for e in elements)})
                self.p.groups[k] = group.model_copy(update={"element_ids": ids})

    # ── panels ──
    def _remeshed(self, key: str) -> bool:
        """Whether a panel of both files is divided in other shells now."""

        def cells(builder: ModelBuilder) -> set[frozenset[tuple[float, ...]]]:
            return {
                frozenset(
                    tuple(round(float(c), 5) + 0.0 for c in builder.nodes.coords[n])
                    for n in shell.nodes
                )
                for shell in builder.panels[key][1]
            }

        return cells(self.b) != cells(self.n)

    def _update_panels(self) -> None:
        for key, (_, old) in self.b.panels.items():
            mine = [self.elements[i] for i in self.link.panels.get(key, []) if i in self.elements]
            if not mine:
                self.link.panels.pop(key, None)
                continue
            if key not in self.n.panels:
                self._remove(mine)
                del self.link.panels[key]
                self.changes["Floors and walls"].removed += 1
                continue
            new = self.n.panels[key][1]
            changed = False
            section = getattr(mine[0], "section_id", None)
            before, after = (
                self._section_id(b, s[0]) if s else None for b, s in ((self.b, old), (self.n, new))
            )
            if before != after and after is not None:
                if all(getattr(e, "section_id", None) == before for e in mine):
                    section = after
                    for k in range(len(mine)):
                        self._write(mine, k, section_id=after)
                    changed = True
                elif section != after:
                    self.kept.append(f"Section of the shells of {element_label(mine[0])}")
            if self._remeshed(key):
                mine = self._mesh_again(mine, new, section)
                changed = True
            self.link.panels[key] = [e.id for e in mine]
            self.changes["Floors and walls"].changed += changed
        for key, (_, new) in self.n.panels.items():
            if key not in self.b.panels:
                self.link.panels[key] = [e.id for e in self._add_shells(new)]
                self.changes["Floors and walls"].added += 1

    def _add_shells(self, shells: list[Any]) -> list[Any]:
        return [
            self._new(s, tuple(self._joint(self.n.nodes.coords[n]) for n in s.nodes))
            for s in shells
        ]

    def _mesh_again(self, mine: list[Any], new: list[Any], section: int | None) -> list[Any]:
        ids = {e.id for e in mine}
        groups = [g.id for g in self.p.groups if ids <= set(g.element_ids)]
        added = self._add_shells(new)
        if section is not None:
            for k in range(len(added)):
                self._write(added, k, section_id=section)
        self._into_groups(groups, added)
        for pattern in self._plain():
            own: dict[tuple[Any, ...], set[int]] = defaultdict(set)
            sample: dict[tuple[Any, ...], Any] = {}
            for load in pattern.surface_loads:
                if load.element_id in ids and id(load) not in self.revit_loads:
                    kind = tuple(sorted(load.model_dump(exclude={"element_id"}).items(), key=str))
                    own[kind].add(load.element_id)
                    sample[kind] = load
            for kind, covered in own.items():
                if covered == ids and sample[kind].joint_pattern_id is None:
                    pattern.surface_loads += [
                        sample[kind].model_copy(update={"element_id": e.id}) for e in added
                    ]
                else:
                    self.notes.append(
                        f"A pressure added here on some shells of {element_label(mine[0])} in "
                        f"'{pattern.name}' was removed: Revit changed that floor or wall."
                    )
            if own:
                pattern.surface_loads[:] = [
                    load
                    for load in pattern.surface_loads
                    if load.element_id not in ids or id(load) in self.revit_loads
                ]
        self._remove(mine)
        return added

    # ── what hung from what went ──
    def _plain(self) -> list[PlainLoadPattern]:
        return [p for p in self.p.load_patterns if isinstance(p, PlainLoadPattern)]

    def _clean_up(self) -> None:
        """Take out the elements that went, the joints left alone and what named them."""
        project = self.p
        order = {e.id: k for k, e in enumerate(project.elements)}
        project.elements[:] = sorted(
            self.elements.values(), key=lambda e: (order.get(e.id, len(order)), e.id)
        )
        used = {n for e in project.elements for n in e.nodes}
        alone = self.left - used
        lost = 0
        for pattern in self._plain():
            for names, gone in ((_ON_ELEMENTS, self.gone), (_ON_NODES, alone)):
                for name in names:
                    loads = getattr(pattern, name)
                    lost += sum(
                        _target(load) in gone and id(load) not in self.revit_loads for load in loads
                    )
                    if any(_target(load) in gone for load in loads):
                        loads[:] = [load for load in loads if _target(load) not in gone]
            floors = [load for load in pattern.floor_loads if alone & set(load.nodes)]
            if floors:
                lost += len(floors)
                pattern.floor_loads[:] = [f for f in pattern.floor_loads if f not in floors]
        if lost:
            self.notes.append(f"{lost} load(s) added here went with what Revit removed or moved.")
        if alone:
            equal, links, diaphragms = constraints_without_nodes(project, alone)
            project.mp_constraints[:] = equal
            project.rigid_links[:] = links
            project.diaphragms[:] = diaphragms
            project.nodes[:] = [n for n in project.nodes if n.id not in alone]
        self._drop_connections()
        prune_groups(project)
        prune_joint_patterns(project)
        prune_support_springs(project)
        self.pool = self._pool()

    def _drop_connections(self) -> None:
        """Connections designed here on a member that is not there any more."""
        ids = {e.id for e in self.p.elements}
        nodes = {n.id for n in self.p.nodes}
        lost = 0
        for name, refs in (
            ("connections", ("beam_element_id", "column_element_id")),
            ("moment_connections", ("beam_element_id", "column_element_id")),
            ("gussets", ("brace_element_id",)),
            ("column_splices", ("top_element_id", "bottom_element_id")),
        ):
            items = getattr(self.p, name)
            keep = [
                item
                for item in items
                if all(getattr(item, ref) in ids for ref in refs)
                and getattr(item, "node_id", None) in (None, *nodes)
            ]
            lost += len(items) - len(keep)
            items[:] = keep
        if lost:
            self.notes.append(f"{lost} connection(s) went with the members Revit removed.")

    # ── supports ──
    def _attached(self, exchange: RevitExchange, geometry: ModelBuilder) -> ModelBuilder:
        """A builder of ``exchange`` over the joints and elements the project has now."""
        builder = ModelBuilder(exchange, self.options)
        builder.attach(
            self._pool(),
            {
                key: [self.elements[i] for i in ids if i in self.elements]
                for key, ids in self.link.members.items()
                if key in geometry.members
            },
            {
                key: [self.elements[i] for i in ids if i in self.elements]
                for key, ids in self.link.panels.items()
                if key in geometry.panels
            },
        )
        return builder

    def _fixity(
        self, exchange: RevitExchange, geometry: ModelBuilder
    ) -> dict[int, tuple[tuple[bool, ...], tuple[float, ...]]]:
        builder = self._attached(exchange, geometry)
        builder.build_supports()
        return {
            nid: (tuple(builder.nodes.restraint[nid]), tuple(builder.nodes.spring[nid]))
            for nid in builder.nodes.coords
        }

    def _update_supports(self, old: dict[int, tuple[tuple[bool, ...], tuple[float, ...]]]) -> None:
        new = self._fixity(self.new_x, self.n)
        free = ((False,) * 6, (0.0,) * 6)
        for k, node in enumerate(self.p.nodes):
            was, now = old.get(node.id, free), new[node.id]
            if _same(was, now):
                continue
            mine = (tuple(node.restraint), tuple(node.spring))
            if _same(mine, now):
                continue
            if not _same(mine, was):
                self.kept.append(f"Support of {node_label(node)}")
                continue
            self.p.nodes[k] = node.model_copy(update={"restraint": now[0], "spring": now[1]})
            count = self.changes["Joints with supports"]
            if was == free:
                count.added += 1
            elif now == free:
                count.removed += 1
            else:
                count.changed += 1

    # ── storeys ──
    def _update_storeys(self) -> None:
        def built(builder: ModelBuilder) -> dict[str, Any]:
            used = {n for e in builder.elements for n in e.nodes}
            storeys = {s.id: s for s in builder.storeys(used)}
            return {key: storeys[number] for key, number in builder.storey_ids.items()}

        old, new = built(self.b), built(self.n)
        mine = {s.id: k for k, s in enumerate(self.p.storeys)}
        ids = self.link.storeys
        for key, storey in new.items():
            at = mine.get(ids.get(key, 0))
            if at is not None and key in old:
                self.p.storeys[at], changed, kept = _merge(self.p.storeys[at], old[key], storey)
                self.changes["Storeys"].changed += changed
                if kept:
                    self.kept.append(f"Storey '{self.p.storeys[at].name}'")
            elif key not in old:
                height = storey.elevation
                if any(abs(s.elevation - height) <= self.tol for s in self.p.storeys):
                    continue
                number = self.p.next_storey_id()
                names = {s.name for s in self.p.storeys}
                name = storey.name if storey.name not in names else f"{storey.name} ({number})"
                self.p.storeys.append(storey.model_copy(update={"id": number, "name": name}))
                ids[key] = number
                self.changes["Storeys"].added += 1
        self.p.storeys.sort(key=lambda s: s.elevation)

    # ── loads ──
    @staticmethod
    def _loads_of(exchange: RevitExchange) -> dict[str, _RevitLoad]:
        loads: list[_RevitLoad] = [
            *exchange.point_loads,
            *exchange.line_loads,
            *exchange.area_loads,
        ]
        return {load.id: load for load in loads}

    @staticmethod
    def _image(builder: ModelBuilder, load: _RevitLoad) -> _Image:
        pattern = PlainLoadPattern(id=1, time_series_id=1)
        builder.put_load(pattern, load)
        return [(name, part) for name in _LOAD_FIELDS for part in getattr(pattern, name)]

    def _old_images(self) -> dict[str, tuple[_Image, list[Any] | None]]:
        """Each load of the last file: what it is here, and the project's loads that are it.

        The second is None when they are not all there: the user changed or deleted it.
        """
        self.revit_loads: set[int] = set()
        images: dict[str, tuple[_Image, list[Any] | None]] = {}
        if not self.link.include_loads:
            return images
        builder = self._attached(self.old_x, self.b)
        patterns = {p.id: p for p in self._plain()}
        available: dict[tuple[int, str, int], list[Any]] = defaultdict(list)
        for number in set(self.link.patterns.values()) & set(patterns):
            for name in _LOAD_FIELDS:
                for load in getattr(patterns[number], name):
                    available[number, name, _target(load)].append(load)
        for key, load in self._loads_of(self.old_x).items():
            number = self.link.patterns.get(load.case, 0)
            image = self._image(builder, load)
            found: list[Any] | None = []
            for name, part in image:
                same = available[number, name, _target(part)]
                match = next((x for x in same if _same_object(x, part)), None)
                if match is None:
                    found = None
                    break
                same.remove(match)
                assert found is not None
                found.append(match)
            images[key] = (image, found)
            self.revit_loads.update(id(x) for x in found or [])
        # ``id`` is only good while the objects live; the patterns drop some on the way.
        self._alive = [x for _, found in images.values() for x in found or []]
        return images

    def _update_loads(self, images: dict[str, tuple[_Image, list[Any] | None]]) -> None:
        self._update_cases()
        builder = self._attached(self.new_x, self.n)
        patterns = {p.id: p for p in self._plain()}
        old, new = self._loads_of(self.old_x), self._loads_of(self.new_x)
        count = self.changes["Loads"]
        drop: set[int] = set()
        put: list[tuple[PlainLoadPattern, _Image]] = []
        for key, load in new.items():
            pattern = patterns.get(self.link.patterns.get(load.case, 0))
            if pattern is None:
                continue  # its case was deleted here
            image = self._image(builder, load)
            if key not in old:
                put.append((pattern, image))
                count.added += 1
                continue
            before, found = images[key]
            if found is None:
                if load != old[key]:
                    self.kept.append(f"Load of '{pattern.name}' changed or deleted here")
                continue
            if (
                load.case == old[key].case
                and len(image) == len(before)
                and all(
                    a == b and _same_object(x, y)
                    for (a, x), (b, y) in zip(image, before, strict=True)
                )
            ):
                continue
            drop.update(id(x) for x in found)
            put.append((pattern, image))
            count.changed += load != old[key]
        for key in old:
            if key not in new:
                found = images[key][1]
                if found is None:
                    self.kept.append("Load that Revit no longer has, changed here")
                else:
                    drop.update(id(x) for x in found)
                    count.removed += 1
        for pattern in patterns.values():
            for name in _LOAD_FIELDS:
                loads = getattr(pattern, name)
                if any(id(x) in drop for x in loads):
                    loads[:] = [x for x in loads if id(x) not in drop]
        for pattern, image in put:
            for name, part in image:
                getattr(pattern, name).append(part)

    def _update_cases(self) -> None:
        old = {c.id: c for c in self.old_x.load_cases}
        for case in self.new_x.load_cases:
            if case.id not in old:
                self._add_case(case.id, case.name)
                continue
            if case.name == old[case.id].name:
                continue
            for items, ids in (
                (self.p.load_patterns, self.link.patterns),
                (self.p.analyses, self.link.cases),
            ):
                item: Any = next((x for x in items if x.id == ids.get(case.id)), None)
                if item is not None and item.name == old[case.id].name:
                    item.name = case.name
            self.changes["Load cases"].changed += 1
        for key in old.keys() - {c.id for c in self.new_x.load_cases}:
            self.link.patterns.pop(key, None)
            self.link.cases.pop(key, None)
            self.changes["Load cases"].removed += 1
            self.notes.append(
                f"Load case '{old[key].name}' is no longer in Revit: its Revit loads were "
                "removed and the case stays, because a combination may use it."
            )

    def _add_case(self, key: str, name: str) -> None:
        project = self.p
        linear = next(
            (s for s in project.time_series if isinstance(s, LinearTimeSeries) and s.factor == 1.0),
            None,
        )
        if linear is None:
            linear = LinearTimeSeries(id=project.next_time_series_id(), name="Linear")
            project.time_series.append(linear)
        pattern = PlainLoadPattern(
            id=project.next_pattern_id(), name=name, time_series_id=linear.id
        )
        project.load_patterns.append(pattern)
        case = StaticCase(id=project.next_analysis_id(), name=name, pattern_ids=[pattern.id])
        project.analyses.append(case)
        self.link.patterns[key] = pattern.id
        self.link.cases[key] = case.id
        self.changes["Load cases"].added += 1

    # ── combinations ──
    def _update_combinations(self) -> None:
        numbers = dict(self.link.combinations)
        mine = {c.id: k for k, c in enumerate(self.p.combinations)}
        known = {c.id for c in self.old_x.combinations}
        top = max(mine, default=0)
        for combination in self.new_x.combinations:
            if combination.id not in known:
                top += 1
                numbers[combination.id] = top
        cases = self.link.cases
        old = {c.id: c for c in self.b.combinations(cases, self.link.combinations)}
        new = {c.id: c for c in self.n.combinations(cases, numbers)}
        count = self.changes["Combinations"]
        for key, number in numbers.items():
            at = mine.get(number)
            if number not in old and number in new:
                self.p.combinations.append(new[number])
                count.added += 1
            elif at is not None and number in new and number in old:
                self.p.combinations[at], changed, kept = _merge(
                    self.p.combinations[at], old[number], new[number]
                )
                count.changed += changed
                if kept:
                    self.kept.append(f"Combination '{self.p.combinations[at].name}'")
            elif number not in new:
                self.link.combinations.pop(key, None)
                if at is not None:
                    self.notes.append(
                        f"Combination '{self.p.combinations[at].name}' is no longer in Revit: it "
                        "stays here, delete it if you do not want it."
                    )
                continue
            self.link.combinations[key] = number
