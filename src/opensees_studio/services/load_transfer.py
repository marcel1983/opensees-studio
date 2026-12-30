"""Design → Composite Columns, Load Transfer: AISC 360-22 Section I6 at the joints.

For each joint of a composite column whose section says how its load gets in
(``CompositeColumn.transfer``), the force of the joint is what the column's axial force
changes by there: the difference between the two pieces when the column goes on, all of it
where the column ends. Every load alternative of the check is tried and the one that sends
the most across the interface is kept.

Left out: the end that stands on a support or on springs (a base plate is not covered),
and the joints where nothing enters, such as those of a meshed column.

:func:`propose_transfer` gives the rows of studs, or the sets and thickness of the plates,
that pass at every joint of a section. No Qt.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from opensees_studio.core.design.composite_column import ColumnSection
from opensees_studio.core.design.composite_column_model import (
    BearingPlates,
    ColumnStuds,
    CompositeColumn,
    LoadTransfer,
)
from opensees_studio.core.design.load_transfer import TransferCheck, allocation, check_transfer
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.labels import element_label, node_label
from opensees_studio.services.composite_beams import code_units

#: A joint that changes the axial force by less than this share of it brings no load.
_NOTHING = 1e-3
#: Cosine from which two pieces are one straight column.
_STRAIGHT = 0.99
#: Plate thicknesses to choose from, inches.
_PLATES = (0.25, 0.3125, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
_MOST_ROWS = 60
_MOST_SETS = 6


@dataclass
class TransferRow:
    """One joint of one composite column."""

    node_id: int
    joint: str
    element_ids: tuple[int, ...]
    members: str
    column: str
    applied_to: str
    mechanism: str
    external: float = 0.0
    """``Pr``, the force the joint brings."""
    tension: bool = False
    through: bool = False
    """The composite column goes on at the other side."""
    section: ColumnSection | None = None
    check: TransferCheck | None = None
    load_set: str = ""
    ratio_limit: float = 1.0
    notes: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.check is None:
            return "not checked"
        ok = self.check.ratio <= self.ratio_limit and self.check.met
        return "OK" if ok else "NG"


@dataclass(frozen=True)
class _End:
    """One end of a member at a joint: where it goes and its axial force there."""

    element: Any
    direction: np.ndarray
    axial: np.ndarray


def _direction(project: Any, element: Any, end: int) -> np.ndarray:
    nodes = {n.id: n for n in project.nodes if n.id in element.nodes}
    here, there = (np.asarray(nodes[element.nodes[k]].coords, float) for k in (end, 1 - end))
    away = there - here
    length = float(np.linalg.norm(away))
    return np.asarray(away / length) if length > 0.0 else away


def _is_base(project: Any, node: Any, end: _End, others: int) -> bool:
    """The end stands on something: a support along the column, or nothing but springs."""
    along = np.abs(end.direction)
    if any(fixed and along[k] > 0.5 for k, fixed in enumerate(node.restraint[:3])):
        return True
    return others == 0 and bool(end.direction[2] > 0.5)


def transfer_rows(
    project: Any,
    settings: DesignSettings,
    used: dict[int, CompositeColumn],
    sections: dict[str, ColumnSection],
    labels: list[str],
    axial: dict[int, np.ndarray],
) -> list[TransferRow]:
    """Section I6 at every joint of the columns of ``used`` that have a transfer.

    ``axial``: element id → its axial force (tension positive), a row per load alternative
    named in ``labels``, a column per station.
    """
    ends: dict[int, list[_End]] = {}
    meeting: dict[int, int] = {}
    for element in project.elements:
        if element.id in used and element.id in axial:
            for end, node_id in enumerate(element.nodes):
                values = axial[element.id][:, 0 if end == 0 else -1]
                ends.setdefault(node_id, []).append(
                    _End(element, _direction(project, element, end), values)
                )
        elif len(getattr(element, "nodes", ())) > 1:
            for node_id in element.nodes:
                meeting[node_id] = meeting.get(node_id, 0) + 1
    rows: list[TransferRow] = []
    for node in project.nodes:
        left = list(ends.get(node.id, ()))
        while left:
            one = left.pop(0)
            other = next((e for e in left if float(e.direction @ one.direction) < -_STRAIGHT), None)
            if other is not None:
                left.remove(other)
                force = np.abs(one.axial - other.axial)
                tension = np.minimum(one.axial, other.axial) >= 0.0
                largest = np.maximum(np.abs(one.axial), np.abs(other.axial))
            else:
                if _is_base(project, node, one, meeting.get(node.id, 0) + len(ends[node.id]) - 1):
                    continue
                force, tension, largest = np.abs(one.axial), one.axial >= 0.0, np.abs(one.axial)
            if force.size == 0 or float(force.max()) <= _NOTHING * float(largest.max()):
                continue
            pieces = [one] if other is None else [one, other]
            seen: set[str] = set()
            for piece in pieces:
                column = used[piece.element.id]
                if column.transfer is None or column.name in seen or column.name not in sections:
                    continue
                seen.add(column.name)
                rows.append(
                    _row(
                        node, pieces, column, sections[column.name], settings, labels, force,
                        tension,
                    )
                )  # fmt: skip
    return rows


def _row(
    node: Any,
    pieces: list[_End],
    column: CompositeColumn,
    section: ColumnSection,
    settings: DesignSettings,
    labels: list[str],
    force: np.ndarray,
    tension: np.ndarray,
) -> TransferRow:
    transfer = column.transfer
    assert transfer is not None
    row = TransferRow(
        node.id,
        node_label(node),
        tuple(p.element.id for p in pieces),
        ", ".join(element_label(p.element) for p in pieces),
        column.name,
        transfer.applied_to,
        transfer.mechanism,
        ratio_limit=settings.ratio_limit,
        through=len(pieces) > 1,
        section=section,
    )
    pushed = allocation(section, transfer.applied_to, tension=False).fraction
    pulled = allocation(section, transfer.applied_to, tension=True).fraction
    crossing = force * np.where(tension, pulled, pushed)
    k = int(np.argmax(crossing if crossing.max() > 0.0 else force))
    row.external = float(force[k])
    row.load_set = labels[k]
    row.tension = bool(tension[k])
    try:
        row.check = check_transfer(
            section,
            transfer,
            settings.method,
            force=row.external,
            tension=row.tension,
            through=row.through,
        )
    except ValueError as exc:
        row.notes.append(str(exc))
        return row
    if row.tension:
        row.notes.append("The column is in tension here: the steel and the bars take it all.")
    if transfer.mechanism == "anchors" and column.encasement is not None:
        row.notes.append(
            "Outside the load introduction length an encased shape needs studs too, no farther "
            "apart than 32 diameters (I6.4a)."
        )
    return row


# ──────────────────────────── the proposal ────────────────────────────
def default_plates(units: Any) -> BearingPlates:
    inch, ksi = code_units(units)
    return BearingPlates(
        thickness=0.625 * inch, fy=50.0 * ksi, projection=1.0 * inch, clip=0.75 * inch
    )


def default_studs(units: Any) -> ColumnStuds:
    inch, ksi = code_units(units)
    return ColumnStuds(
        diameter=0.75 * inch,
        length=4.0 * inch,
        fu=65.0 * ksi,
        gage=4.0 * inch,
        spacing=8.0 * inch,
    )


def _candidates(
    transfer: LoadTransfer, rows: list[TransferRow], units: Any
) -> Iterable[LoadTransfer]:
    """From the least to the most, what the proposal may change."""
    inch, _ksi = code_units(units)
    if transfer.mechanism == "anchors" and transfer.studs is not None:
        studs = transfer.studs
        room = min(r.check.length for r in rows if r.check is not None)
        for count in range(1, _MOST_ROWS + 1):
            spacing = min(studs.spacing, room / (count - 1)) if count > 1 else studs.spacing
            if spacing < 4.0 * studs.diameter:
                return
            changed = studs.model_copy(update={"rows": count, "spacing": spacing})
            yield transfer.model_copy(update={"studs": changed})
    elif transfer.mechanism == "bearing" and transfer.plates is not None:
        for sets in range(1, _MOST_SETS + 1):
            for t in _PLATES:
                plates = transfer.plates.model_copy(update={"sets": sets, "thickness": t * inch})
                yield transfer.model_copy(update={"plates": plates})


def propose_transfer(
    column: CompositeColumn, rows: Iterable[TransferRow], settings: DesignSettings, units: Any
) -> LoadTransfer | None:
    """The fewest rows of studs, or sets of the thinnest plates, that pass at every joint.

    The rest of what the user gave stays as it is; the rows of studs come closer when they
    would leave the load introduction length. ``None`` when nothing of the kind passes, and
    for bond, which has nothing to change.
    """
    mine = [r for r in rows if r.column == column.name and r.check is not None]
    if column.transfer is None or not mine:
        return None

    def passes(candidate: LoadTransfer) -> bool:
        for row in mine:
            assert row.section is not None
            found = check_transfer(
                row.section,
                candidate,
                settings.method,
                force=row.external,
                tension=row.tension,
                through=row.through,
            )
            if found.ratio > settings.ratio_limit or not found.met:
                return False
        return True

    return next((c for c in _candidates(column.transfer, mine, units) if passes(c)), None)


__all__ = [
    "TransferRow",
    "default_plates",
    "default_studs",
    "propose_transfer",
    "transfer_rows",
]
