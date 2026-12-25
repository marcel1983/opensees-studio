"""Larger sections for the concrete members no layout of bars can carry.

:func:`enlarge_sections` designs the reinforcement (``services.concrete_reinforcement``)
and, while a member has none that works, makes its section one step larger and designs
again with the same forces. A section is one size for every member that has it, so the
whole group grows. When the project keeps the settings of the deflection check
(``ConcreteDesign.serviceability``), a beam section whose spans deflect too much grows too.

* A **beam** gains depth up to ``MAX_SLIMNESS`` times its width, or to the largest depth
  the user allows, and then width. The flange of a T or an L keeps its size. In a special
  moment frame it never gets wider than its columns allow (18.6.2.1(c)): it gains more
  depth instead, or stays as it is.
* A **rectangular column** gains the same on both sides, a **circular** one its diameter.

The cover stays, and the fibre section, its elastic twins and the size in their names
follow. The forces are those of the old sections: the new stiffness and weight change them,
so the cases have to run again and the design with them. No Qt.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from opensees_studio.core.building import rectangle_torsion_constant
from opensees_studio.core.design.aci318_ch18 import projection_factor
from opensees_studio.core.design.rc_shapes import CircGeometry, RcGeometry, RectGeometry
from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
from opensees_studio.core.sections import (
    ElasticSection,
    FiberSection,
    QuadPatch,
    RectangularPatch,
    RectShape,
)
from opensees_studio.core.sections.geometry import CircleRegion, rectangle, section_properties
from opensees_studio.core.units import UnitSystem, length_scale
from opensees_studio.core.warehouse import portable
from opensees_studio.services.concrete_design import design_fibre_section, load_set_demands
from opensees_studio.services.concrete_reinforcement import (
    RcDesignReport,
    apply_design,
    design_reinforcement,
)
from opensees_studio.services.concrete_serviceability import (
    ServiceFields,
    concrete_service_check,
    service_fields,
)
from opensees_studio.services.rc_detail_sections import section_geometry
from opensees_studio.services.rc_frame_geometry import rc_frame

#: Depth over width a beam grows to before it gets wider.
MAX_SLIMNESS = 2.5
#: Sizes tried before giving up.
MAX_ROUNDS = 40
#: A section never grows past this many times its size.
MAX_GROWTH = 2.0


@dataclass
class SectionResize:
    """One section that has to grow."""

    section_id: int
    """The fibre section's id."""
    name: str
    new_name: str
    old: RcGeometry
    new: RcGeometry
    element_ids: list[int]
    reason: str = "no layout of bars works"


@dataclass
class AutosizeResult:
    """The new sections, the project that has them, and its reinforcement."""

    project: Any
    report: RcDesignReport
    changes: list[SectionResize] = field(default_factory=list)
    stuck: list[str] = field(default_factory=list)
    """Names of the sections that fail at any size tried; they keep theirs."""
    wide: list[str] = field(default_factory=list)
    """Names of the beam sections their columns do not let grow (18.6.2.1(c))."""
    notes: list[str] = field(default_factory=list)

    def sections(self) -> list[Any]:
        """The fibre sections and elastic twins that changed, with their ids."""
        ids = {c.section_id for c in self.changes}
        fibres = {s.id for s in self.project.sections if s.id in ids}
        return [
            s
            for s in self.project.sections
            if s.id in fibres
            or (
                isinstance(s, ElasticSection)
                and (found := design_fibre_section(self.project, s)) is not None
                and found.id in fibres
            )
        ]


# ── one section ──────────────────────────────────────────────────────
def size_step(units: UnitSystem) -> float:
    """50 mm, or 2 in. in US units."""
    if units in (UnitSystem.US_IN_KIP, UnitSystem.US_FT_KIP):
        return 2.0 * length_scale(UnitSystem.US_IN_KIP, units)
    return 50.0 * length_scale(UnitSystem.SI_MM_N, units)


def grown(
    geometry: RcGeometry,
    kind: str,
    step: float,
    max_depth: float | None = None,
    max_width: float | None = None,
) -> RcGeometry:
    """``geometry`` one step larger, as a ``beam`` or a ``column``.

    A beam that may get neither deeper (``max_depth``) nor wider (``max_width``) comes back
    as it is.
    """
    if isinstance(geometry, CircGeometry):
        return replace(geometry, diameter=portable(geometry.diameter + step))
    deeper = portable(geometry.h + step)
    if kind == "column":
        return _widened(replace(geometry, h=deeper), step)
    allowed = max_depth is None or deeper <= max_depth * (1.0 + 1e-9)
    if allowed and deeper <= MAX_SLIMNESS * geometry.b * (1.0 + 1e-9):
        return replace(geometry, h=deeper)
    if max_width is None or geometry.b + step <= max_width * (1.0 + 1e-9):
        return _widened(geometry, step)
    return replace(geometry, h=deeper) if allowed else geometry


def _width_limits(
    project: Any, concrete: ConcreteDesign, fibres: Mapping[int, int]
) -> dict[int, float]:
    """Per beam section of a special frame, the widest its columns allow (18.6.2.1(c))."""
    if concrete.frame_system != "special":
        return {}
    frame = rc_frame(project, concrete)
    factor = projection_factor(concrete.latest_edition)
    out: dict[int, float] = {}
    for eid, member in frame.members.items():
        column = frame.beam_width_limit(eid, factor) if member.kind == "beam" else None
        if column is not None and eid in fibres:
            widest = column[0] + 2.0 * column[1]
            out[fibres[eid]] = min(out.get(fibres[eid], widest), widest)
    return out


def _widened(geometry: RectGeometry, step: float) -> RectGeometry:
    """The web ``step`` wider about its centre; the edges of a flange stay where they are."""
    left, right = (max(0.0, portable(o - step / 2.0)) for o in geometry.overhangs)
    return replace(geometry, b=portable(geometry.b + step), overhangs=(left, right))


def resized_name(name: str, old: RcGeometry, new: RcGeometry) -> str:
    """``name`` with its size (``25x60``, ``D50``) changed, or as it is without one."""

    def text(value: float) -> str:
        return f"{round(value, 6):g}"

    if isinstance(old, CircGeometry):
        for found in re.finditer(r"(?<=[DdØφ])\d+(?:\.\d+)?", name):
            scale = float(found[0]) / old.diameter
            if _round_unit(scale):
                return name[: found.start()] + text(new.h * scale) + name[found.end() :]
        return name
    assert isinstance(new, RectGeometry)  # it grows from one
    for found in re.finditer(r"(\d+(?:\.\d+)?)(\s*[x×X]\s*)(\d+(?:\.\d+)?)", name):
        first, second = float(found[1]), float(found[3])
        for before, after in (
            ((old.b, old.h), (new.b, new.h)),
            ((old.h, old.b), (new.h, new.b)),
            ((old.bf, old.h), (new.bf, new.h)),
        ):
            scale = first / before[0]
            if _round_unit(scale) and math.isclose(second / before[1], scale, rel_tol=1e-3):
                size = text(after[0] * scale) + found[2] + text(after[1] * scale)
                return name[: found.start()] + size + name[found.end() :]
    return name


def _round_unit(scale: float) -> bool:
    """Whether a number in a name over the length is a change of unit (cm, mm, in)."""
    units = (0.001, 0.01, 0.1, 1.0, 10.0, 100.0, 1000.0, 12.0, 1.0 / 12.0, 39.37007874)
    return any(math.isclose(scale, u, rel_tol=1e-3) for u in units)


def resize_fibre(fibre: FiberSection, old: RcGeometry, new: RcGeometry, name: str) -> FiberSection:
    """``fibre`` with the outline of ``new``: same cover, same bars, moved with the faces."""
    dy, dz = (new.h - old.h) / 2.0, (new.b - old.b) / 2.0
    reach_y = max(abs(y - old.yc) for la in fibre.layers for y in (la.y_start, la.y_end))
    inside = [
        abs(z - old.zc)
        for la in fibre.layers
        for z in (la.z_start, la.z_end)
        if abs(z - old.zc) < old.b / 2.0
    ]
    reach_z = max(inside, default=0.0)

    def stretched(value: float, centre: float, reach: float, grow: float) -> float:
        """A bar: in proportion between the outermost ones."""
        if reach <= 0.0 or abs(value - centre) > reach * (1.0 + 1e-9):
            return value  # in the flange
        return portable(centre + (value - centre) * (reach + grow) / reach)

    layers = [
        la.model_copy(
            update={
                "y_start": stretched(la.y_start, old.yc, reach_y, dy),
                "y_end": stretched(la.y_end, old.yc, reach_y, dy),
                "z_start": stretched(la.z_start, old.zc, reach_z, dz),
                "z_end": stretched(la.z_end, old.zc, reach_z, dz),
            }
        )
        for la in fibre.layers
    ]
    patches: list[Any] = []
    for patch in fibre.patches:
        if isinstance(patch, RectangularPatch):
            patches.append(_resize_patch(patch, old, dy, dz))
            continue
        if isinstance(patch, QuadPatch):
            patches.append(_resize_quad(patch, old, dy, dz))
            continue
        inner = patch.r_inner + dy if patch.r_inner > 0.0 else 0.0
        patches.append(
            patch.model_copy(
                update={"r_inner": portable(inner), "r_outer": portable(patch.r_outer + dy)}
            )
        )
    gj = fibre.GJ
    if gj is not None:
        gj = portable(gj * _torsion(new) / _torsion(old))
    return fibre.model_copy(update={"name": name, "patches": patches, "layers": layers, "GJ": gj})


def _moved(value: float, centre: float, grow: float, edge: float) -> float:
    """A corner goes with the face it is nearest to; one of a flange's edge stays."""
    away = value - centre
    if away == 0.0 or abs(away) > edge * (1.0 + 1e-6):
        return value
    return portable(value + (grow if away > 0.0 else -grow))


def _resize_quad(patch: QuadPatch, old: RcGeometry, dy: float, dz: float) -> QuadPatch:
    """A quadrilateral patch: each corner moves as :func:`_resize_patch` moves them."""
    update: dict[str, Any] = {}
    for corner, (y, z) in zip("ijkl", patch.corners, strict=True):
        update[f"y_{corner}"] = _moved(y, old.yc, dy, old.h / 2.0)
        update[f"z_{corner}"] = _moved(z, old.zc, dz, old.b / 2.0)
    return patch.model_copy(update=update)


def _resize_patch(
    patch: RectangularPatch, old: RcGeometry, dy: float, dz: float
) -> RectangularPatch:
    """The corners go with the face they are nearest to; those of a flange's edge stay."""
    moved = _moved

    update: dict[str, Any] = {
        "y_i": moved(patch.y_i, old.yc, dy, old.h / 2.0),
        "y_j": moved(patch.y_j, old.yc, dy, old.h / 2.0),
        "z_i": moved(patch.z_i, old.zc, dz, old.b / 2.0),
        "z_j": moved(patch.z_j, old.zc, dz, old.b / 2.0),
    }
    # The fibres keep their size, so the capacity does not lose accuracy.
    for count, a, b in (("n_fib_y", "y_i", "y_j"), ("n_fib_z", "z_i", "z_j")):
        before = abs(getattr(patch, b) - getattr(patch, a))
        after = abs(update[b] - update[a])
        if before > 0.0:
            update[count] = max(
                getattr(patch, count), math.ceil(getattr(patch, count) * after / before - 1e-6)
            )
    return patch.model_copy(update=update)


def resize_elastic(
    section: ElasticSection, old: RcGeometry, new: RcGeometry, name: str
) -> ElasticSection:
    """The elastic twin, its properties in the proportion of the gross ones."""
    before, after = _gross(old), _gross(new)
    area = after.A / before.A
    update: dict[str, Any] = {
        "name": name,
        "A": portable(section.A * area),
        "Iz": portable(section.Iz * after.Iz / before.Iz),
    }
    if section.Iy is not None:
        update["Iy"] = portable(section.Iy * after.Iy / before.Iy)
    if section.J is not None:
        update["J"] = portable(section.J * _torsion(new) / _torsion(old))
    for shear in ("As2", "As3"):
        value = getattr(section, shear)
        if value is not None:
            update[shear] = portable(value * area)
    if isinstance(section.shape, RectShape):
        update["shape"] = section.shape.model_copy(update={"d": new.h, "b": new.b})
    return section.model_copy(update=update)


def _gross(geometry: RcGeometry) -> Any:
    if isinstance(geometry, CircGeometry):
        return section_properties([CircleRegion(0.0, 0.0, geometry.diameter / 2.0)])
    regions = [rectangle(geometry.b, geometry.h)]
    if geometry.flanged:
        y = geometry.flange_side * (geometry.h - geometry.hf) / 2.0
        for overhang, side in zip(geometry.overhangs, (-1.0, 1.0), strict=True):
            if overhang > 0.0:
                z = side * (geometry.b + overhang) / 2.0
                regions.append(rectangle(overhang, geometry.hf, y, z))
    return section_properties(regions)


def _torsion(geometry: RcGeometry) -> float:
    if isinstance(geometry, CircGeometry):
        return math.pi * geometry.diameter**4 / 32.0
    total = rectangle_torsion_constant(geometry.b, geometry.h)
    if geometry.flanged:
        total += rectangle_torsion_constant(geometry.bf - geometry.b, geometry.hf)
    return total


# ── the project ──────────────────────────────────────────────────────
def _with_sections(project: Any, changes: Mapping[int, SectionResize]) -> Any:
    """A copy of ``project`` with the fibre sections of ``changes`` and their twins resized."""
    out = []
    for section in project.sections:
        fibre = design_fibre_section(project, section)
        change = changes.get(fibre.id) if fibre is not None else None
        if change is None:
            out.append(section)
        elif isinstance(section, FiberSection):
            out.append(resize_fibre(section, change.old, change.new, change.new_name))
        else:
            tail = (section.name or "")[len(change.name) :]
            out.append(resize_elastic(section, change.old, change.new, change.new_name + tail))
    return project.model_copy(update={"sections": out})


def _too_large(change: SectionResize) -> bool:
    return change.new.h > MAX_GROWTH * change.old.h * (
        1.0 + 1e-9
    ) or change.new.b > MAX_GROWTH * change.old.b * (1.0 + 1e-9)


def enlarge_sections(
    project: Any,
    results: Mapping[int, Any],
    settings: DesignSettings | None = None,
    *,
    max_depth: float | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> AutosizeResult:
    """Design the reinforcement, enlarging the sections of the members that have no layout.

    ``max_depth`` is the deepest a beam may grow to. ``progress(done, total)`` is called
    before each design and may raise to stop.
    """
    settings = settings or DesignSettings()
    concrete = settings.concrete or ConcreteDesign()
    step = size_step(project.meta.units)
    sections = {s.id: s for s in project.sections}
    members: dict[int, list[int]] = {}
    fibre_of: dict[int, int] = {}
    for element in project.elements:
        fibre = design_fibre_section(project, sections.get(getattr(element, "section_id", -1)))
        if fibre is not None:
            members.setdefault(fibre.id, []).append(element.id)
            fibre_of[element.id] = fibre.id
    demands = load_set_demands(project, results, settings)
    fields: ServiceFields | None = None
    if concrete.serviceability is not None:
        fields = service_fields(project, results, concrete.serviceability)

    changes: dict[int, SectionResize] = {}
    stuck: set[int] = set()
    wide: set[int] = set()
    columns: set[int] = set()
    trial = project
    round_ = 0
    # A member with no layout is slow to design, for every layout is tried: while a section
    # grows only one of its members is designed, and all of them once that one works.
    probe: set[int] | None = None
    while True:
        if progress is not None:
            progress(round_, MAX_ROUNDS)
        report = design_reinforcement(trial, results, settings, demands=demands, only=probe)
        kinds = {row.element_id: row.kind for row in report.rows}
        first: dict[int, int] = {}
        for row in report.rows:
            if row.too_wide:
                wide.add(fibre_of[row.element_id])
            elif row.status == "NG":
                first.setdefault(fibre_of[row.element_id], row.element_id)
        failing = dict.fromkeys(first, "")
        if fields is not None and probe is None:
            designed = apply_design(settings, report)
            service = concrete_service_check(trial, results, designed, fields=fields)
            for span in service.spans:
                if max(span.live / span.live_limit, span.long_term / span.long_term_limit) > 1.0:
                    failing.setdefault(fibre_of[span.element_ids[0]], "deflection")
        failing = {fid: why for fid, why in failing.items() if fid not in stuck | wide}
        if (not failing or round_ >= MAX_ROUNDS) and probe is not None:
            probe = None
            continue
        if not failing or round_ >= MAX_ROUNDS:
            break
        round_ += 1
        probe = {first[fid] for fid in failing if fid in first} or None
        limits = _width_limits(trial, concrete, fibre_of)
        for fid, why in failing.items():
            fibre = sections[fid]
            geometry = section_geometry(fibre)
            assert geometry is not None  # it was designed or checked
            now = changes[fid].new if fid in changes else geometry
            if any(kinds.get(e) == "column" for e in members[fid]):
                columns.add(fid)
            kind = "column" if fid in columns else "beam"
            bigger = grown(now, kind, step, max_depth, limits.get(fid))
            if bigger == now:
                wide.add(fid)
                changes.pop(fid, None)
                continue
            change = SectionResize(
                fid,
                fibre.name or "",
                resized_name(fibre.name or "", geometry, bigger),
                geometry,
                bigger,
                members[fid],
                why or "no layout of bars works",
            )
            if fid in changes and not why:
                change.reason = changes[fid].reason
            if _too_large(change):
                # Larger does not cure it: a short special column gains more capacity
                # shear than ties can carry. It keeps its size, and the design says why.
                stuck.add(fid)
                changes.pop(fid, None)
                continue
            changes[fid] = change
        trial = _with_sections(project, changes)
    out = AutosizeResult(trial, report, sorted(changes.values(), key=lambda c: c.section_id))
    if wide:
        out.wide = [sections[fid].name or f"#{fid}" for fid in sorted(wide)]
        out.notes.append(
            f"{', '.join(out.wide)}: not enlarged, the columns do not allow a wider beam "
            "(18.6.2.1(c))."
        )
    if stuck:
        out.stuck = [sections[fid].name or f"#{fid}" for fid in sorted(stuck)]
        out.notes.append(
            f"{', '.join(out.stuck)}: not enlarged, a section twice as large does not work either."
        )
    if changes:
        out.notes.append(
            "The bars are designed with the forces of the old sections: run the cases again and "
            "repeat the design."
        )
    return out


__all__ = [
    "AutosizeResult",
    "SectionResize",
    "enlarge_sections",
    "grown",
    "resize_elastic",
    "resize_fibre",
    "resized_name",
    "size_step",
]
