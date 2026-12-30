"""Whether the designed bars of beams and columns develop where they are needed (ACI 318).

Only a member with designed bars is checked: a section alone does not say where its bars end.
The bars end where the drawings and the bending schedule put them
(:mod:`services.bar_schedule`):

* a beam's bars that go through end hooked in the column at the end of the run;
* the bars added over a support or in the middle are cut at least ``ld`` past the section
  that needs them, so there is nothing to check;
* the bars that go through pass the points of inflection (9.7.3.8.3);
* a column's bars end hooked in its roof joint and, in a special moment frame, hold their
  bond over the clear height (18.7.4.3).

A hook is checked for the whole ``fy`` (25.4.10.2) when its bar is in tension at the face of
the joint under some load set, and always in a special moment frame (18.8.2.2).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

from opensees_studio.core.design.aci318 import Check
from opensees_studio.core.design.aci318_ch18 import moment_strengths
from opensees_studio.core.design.rc_detail_model import RcBeamDetail, RcColumnDetail
from opensees_studio.core.design.rc_development import (
    bond_splitting_ratio,
    hook_length,
    inflection_room,
    lap_length,
    straight_length,
    transverse_index,
)
from opensees_studio.core.design.rc_flanged import flanged_gaps
from opensees_studio.core.design.rc_round import round_bar_gap
from opensees_studio.core.design.rc_shapes import CircGeometry
from opensees_studio.core.design.settings import ConcreteDesign
from opensees_studio.core.units import UnitSystem, length_scale
from opensees_studio.services.rc_detail_sections import bar, detail_sections
from opensees_studio.services.rc_frame_geometry import RcFrame, RcMember
from opensees_studio.services.steel_demands import _GRID

Values = Sequence[dict[str, np.ndarray]]

#: A moment under this part of the largest of its span is taken as zero.
_NOISE = 1e-3


class DevelopmentChecks:
    """The development of the bars of the members of ``frame``."""

    def __init__(self, project: Any, concrete: ConcreteDesign, frame: RcFrame) -> None:
        self.project = project
        self.concrete = concrete
        self.frame = frame
        self.units: UnitSystem = project.meta.units
        self.mm = length_scale(UnitSystem.SI_MM_N, self.units)
        self.special = concrete.frame_system == "special"

    def member_checks(
        self, detail: RcBeamDetail | RcColumnDetail, values: Values
    ) -> tuple[list[Check], list[str]]:
        """The checks of one member with the bars of ``detail`` and its forces in every load
        set, and what to say of its laps."""
        member = self.frame.members.get(detail.element_id)
        if member is None or not values:
            return [], []
        if isinstance(detail, RcBeamDetail):
            if member.kind != "beam":
                return [], []
            return self._beam(member, detail, values), []
        if member.kind != "column":
            return [], []
        return self._column(member, detail, values)

    # ── lengths, in mm ──
    def _size(self, name: str) -> float:
        return bar(name, self.units).diameter / self.mm

    def _straight(self, member: RcMember, db: float, **options: Any) -> float:
        rc = member.rc
        return straight_length(db, rc.fc / rc.mpa, rc.fy / rc.mpa, lam=self.concrete.lam, **options)

    def _hook(self, member: RcMember, db: float, side: float, tail: float, gap: float) -> float:
        rc = member.rc
        return hook_length(
            db,
            rc.fc / rc.mpa,
            rc.fy / rc.mpa,
            code=self.concrete.code,
            special=self.special,
            side_cover=side,
            tail_cover=tail,
            spacing=gap,
            lam=self.concrete.lam,
        )

    @property
    def _hook_clause(self) -> str:
        return "18.8.5.1" if self.special else "25.4.3.1"

    # ── beams ──
    def _end_column(self, member: RcMember, node: int) -> RcMember | None:
        """The column in which the bars of a beam end at ``node``; None where they go on."""
        joint = self.frame.joints.get(node)
        if joint is None or len(joint.beams[member.direction]) > 1:
            return None
        columns = joint.below + joint.above
        return self.frame.members[columns[0]] if columns else None

    def _half_column(self, member: RcMember, node: int) -> float:
        joint = self.frame.joints.get(node)
        ids = joint.below + joint.above if joint else []
        widths = [self.frame.members[c].depth_along(member.axis) for c in ids]
        return max(widths, default=0.0) / 2.0 / self.mm

    def _beam(self, member: RcMember, detail: RcBeamDetail, values: Values) -> list[Check]:
        mm, geometry = self.mm, member.geometry
        b, cover = geometry.b / mm, detail.cover / mm
        up = 1.0 if detail.top_is_positive_y else -1.0
        nodes = member.element.nodes[:2]
        halves = [self._half_column(member, n) for n in nodes]
        # Compression on +y is positive: a sagging moment has it on the top face.
        moments = [-up * np.asarray(v["M3"], dtype=float) for v in values]
        out: list[Check] = []

        for face, groups in (("top", detail.top), ("bottom", detail.bottom)):
            is_top = face == "top"
            for zone, end in ((0, 0), (2, -1)):
                node = nodes[0 if zone == 0 else 1]
                group = groups[zone]
                column = self._end_column(member, node)
                if group.n == 0 or column is None:
                    continue
                pull = max(float(-m[end] if is_top else m[end]) for m in moments)
                scale = max(float(np.abs(m).max()) for m in moments)
                if not self.special and pull <= _NOISE * scale:
                    continue
                across = column.joint_width(member.axis) / mm
                db = self._size(group.bar)
                gap = (b - 2.0 * cover - db) / (group.n - 1) if group.n > 1 else math.inf
                if isinstance(geometry, CircGeometry) and detail.n_round is not None:
                    gap = round_bar_gap(geometry, db * mm, detail.n_round) / mm
                need = self._hook(member, db, cover + max(0.0, across - b) / 2.0, cover, gap)
                room = column.joint_depth(member.axis) / mm - cover
                out.append(
                    Check(
                        "Development: hook in the end column",
                        need / room if room > 0 else math.inf,
                        self._hook_clause,
                        f"ldh / (hc - cover), {group.bar} {face}",
                    )
                )
        out += self._inflection(member, detail, values, moments, halves)
        return _worst(out)

    def _inflection(
        self,
        member: RcMember,
        detail: RcBeamDetail,
        values: Values,
        moments: list[np.ndarray],
        halves: list[float],
    ) -> list[Check]:
        """9.7.3.8.3 for the bottom bars that go through, at each point of inflection."""
        mm, geometry = self.mm, member.geometry
        sections = detail_sections(member.rc, geometry, detail, self.units)
        strengths = []
        for section in (sections[0], sections[-1]):
            pair = moment_strengths(section)
            strengths.append(pair[0] if detail.top_is_positive_y else pair[1])
        length = member.length / mm
        ld = {g.bar: self._straight(member, self._size(g.bar)) for g in detail.bottom if g.n}
        worst: Check | None = None
        for v, sag in zip(values, moments, strict=True):
            scale = float(np.abs(sag).max())
            if scale <= 0.0 or float(sag.max()) <= _NOISE * scale:
                continue
            shear = np.abs(np.asarray(v["V2"], dtype=float))
            for k in range(len(sag) - 1):
                one, two = float(sag[k]), float(sag[k + 1])
                if one * two >= 0.0:
                    continue
                share = one / (one - two)
                x = float(_GRID[k] + share * (_GRID[k + 1] - _GRID[k]))
                if not halves[0] < x * length < length - halves[1]:
                    continue  # inside a column
                side = 0 if x <= 0.5 else 1
                group = detail.bottom[0 if side == 0 else 2]
                if group.n == 0:
                    continue
                db = self._size(group.bar)
                vu = float(shear[k] + share * (shear[k + 1] - shear[k]))
                # Mn / Vu is a length of the project: in mm.
                room = inflection_room(
                    strengths[side] / mm, vu, (geometry.h - detail.cover) / mm - db / 2.0, db
                )
                ratio = ld[group.bar] / room
                if worst is None or ratio > worst.ratio:
                    worst = Check(
                        "Development: bottom bars at the inflection point",
                        ratio,
                        "9.7.3.8.3",
                        f"ld / (Mn/Vu + la), {group.bar}",
                    )
        return [worst] if worst is not None else []

    # ── columns ──
    def _column(
        self, member: RcMember, detail: RcColumnDetail, values: Values
    ) -> tuple[list[Check], list[str]]:
        mm, geometry = self.mm, member.geometry
        db, cover = self._size(detail.bar), detail.cover / mm
        tie = bar(detail.tie, self.units).area / mm**2
        spacing = detail.spacing / mm
        if isinstance(geometry, CircGeometry):
            gap = round_bar_gap(geometry, db * mm, detail.bar_count) / mm
            ktr = transverse_index(tie, spacing, 1)  # each splitting plane crosses one bar
        elif detail.n_flange is not None:
            # The simplification of 25.4.2.4: without the ties.
            gap = min(flanged_gaps(geometry, db * mm, detail.n_side, detail.n_flange)) / mm
            ktr = 0.0
        else:
            faces = (
                (geometry.b / mm, detail.n_top, detail.legs),
                (geometry.h / mm, detail.n_side + 2, detail.legs_z or detail.legs),
            )
            gap = min((side - 2.0 * cover - db) / (n - 1) for side, n, _legs in faces)
            ktr = min(transverse_index(legs * tie, spacing, n) for _side, n, legs in faces)
        cb = min(cover + db / 2.0, gap / 2.0)
        ld = self._straight(member, db, confinement=(cb + ktr) / db)
        clear = self.frame.column_clear_height(member.element.id) / mm
        lap = lap_length(ld)
        out: list[Check] = []
        notes: list[str] = []
        if self.special:
            ratio = bond_splitting_ratio(ld, clear, db, ktr)
            detail_text = "1.25 ld / (lu / 2), or 1.2 db / Ktr"
            out.append(Check("SMF column: bond splitting", ratio, "18.7.4.3", detail_text))
            if lap > clear / 2.0:
                notes.append(
                    "A lap does not fit in the middle half of the clear height (18.7.4.4): "
                    "run the bars through or use couplers."
                )
        elif lap > clear:
            notes.append("A lap does not fit in the clear height: run the bars through.")
        out += self._roof(member, detail, values, db, gap)
        return out, notes

    def _roof(
        self, member: RcMember, detail: RcColumnDetail, values: Values, db: float, gap: float
    ) -> list[Check]:
        """The hooks of the column bars in a joint with no column above."""
        mm = self.mm
        eid = member.element.id
        top = self.frame.column_ends(eid)[1]
        joint = self.frame.joints.get(top)
        beams = [b for ids in joint.beams.values() for b in ids] if joint else []
        if joint is None or joint.above or not beams:
            return []
        end = -1 if member.element.nodes[1] == top else 0
        if not self.special and not any(self._in_tension(member, v, end) for v in values):
            return []
        cover = detail.cover / mm
        room = max(self.frame.members[b].geometry.h for b in beams) / mm - cover
        return [
            Check(
                "Development: column bars in the roof joint",
                self._hook(member, db, cover, cover, gap) / room if room > 0 else math.inf,
                self._hook_clause,
                f"ldh / (beam depth - cover), {detail.bar}",
            )
        ]

    def _in_tension(self, member: RcMember, values: dict[str, np.ndarray], end: int) -> bool:
        """Whether some bar is in tension on the uncracked section."""
        rc = member.rc
        y, z, area = rc.concrete.T
        y0, z0 = float(y @ area) / area.sum(), float(z @ area) / area.sum()
        iz, iy = float((y - y0) ** 2 @ area), float((z - z0) ** 2 @ area)
        n, m3, m2 = (abs(float(values[c][end])) for c in ("N", "M3", "M2"))
        if float(values["N"][end]) > 0.0:  # the diagrams' N is tension positive
            return True
        ys, zs = np.abs(rc.bars[:, 0] - y0), np.abs(rc.bars[:, 1] - z0)
        pull = float((m3 * ys / iz + m2 * zs / iy).max()) if iz > 0 and iy > 0 else 0.0
        return pull > n / float(area.sum())


def _worst(checks: list[Check]) -> list[Check]:
    """The governing check of each name."""
    out: dict[str, Check] = {}
    for check in checks:
        if check.name not in out or check.ratio > out[check.name].ratio:
            out[check.name] = check
    return list(out.values())


__all__ = ["DevelopmentChecks"]
