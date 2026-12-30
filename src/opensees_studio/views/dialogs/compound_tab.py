"""The tabs of Design → Built-Up Shapes for boxes, cover plates and pairs of shapes.

One table per kind, a row per section. The properties and what the Specification
asks of the connectors follow as you type; the dialog around them owns OK, the
names and the analysis sections.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.design.compound import CoveredShape, PairShape
from opensees_studio.core.design.compound_model import (
    CompoundSection,
    CoverPlatedShape,
    DoubleSection,
    PlateBox,
)
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.units import labels_for
from opensees_studio.services.compound_sections import default_section, shape_choices
from opensees_studio.services.steel_design import compound_shape
from opensees_studio.views.float_field import format_float
from opensees_studio.views.i18n import tr
from opensees_studio.views.table_copy import enable_full_copy, rounded, table_item

_MODELS: dict[str, type[PlateBox] | type[CoverPlatedShape] | type[DoubleSection]] = {
    "box": PlateBox,
    "cover_plated": CoverPlatedShape,
    "double": DoubleSection,
}
_PREFIX = {"box": "BOX", "cover_plated": "CP", "double": "2X"}
#: Field and header of what the user gives, after the name.
_INPUTS: dict[str, tuple[tuple[str, str], ...]] = {
    "box": (("d", "d"), ("b", "b"), ("tf", "tf"), ("tw", "tw")),
    "cover_plated": (("shape", "Shape"), ("plate_width", "bp"), ("plate_thickness", "tp")),
    "double": (
        ("shape", "Shape"),
        ("facing", "Channels"),
        ("gap", "s"),
        ("connectors", "Connectors"),
        ("connector_spacing", "a"),
        ("batten_length", "Batten length"),
        ("batten_thickness", "Batten t"),
    ),
}
_OPTIONAL = ("batten_length", "batten_thickness")


def _choices(field: str) -> list[tuple[str, str]]:
    """(text, value) of the fields picked from a list, in the interface's language."""
    if field == "facing":
        return [(tr("Back to back"), "backs"), (tr("Toe to toe"), "toes")]
    return [
        (tr("Welded or pretensioned bolts"), "welded"),
        (tr("Snug-tight bolts"), "snug"),
    ]


class CompoundTab(QWidget):
    """The sections of one kind: ``box``, ``cover_plated`` or ``double``."""

    changed = Signal()

    def __init__(
        self, project: Any, settings: DesignSettings | None = None, kind: str = "box"
    ) -> None:
        super().__init__()
        self._kind = kind
        self._units = project.meta.units
        self._fields = [field for field, _ in _INPUTS[kind]]
        length = labels_for(self._units).length
        texts = {
            "box": (
                tr("Plate boxes"),
                tr(
                    "Boxes welded from four plates: overall depth d and width b, flanges tf as "
                    "wide as the box and webs tw. Checked to E3 and E7, F7 and G4."
                ),
            ),
            "cover_plated": (
                tr("Cover plates"),
                tr(
                    "A rolled I-shape with an equal plate bp × tp welded on each flange over the "
                    "whole member. Q/I times the shear is the force per length the welds of one "
                    "plate carry (F13.3)."
                ),
            ),
            "double": (
                tr("Pairs of shapes"),
                tr(
                    "Two equal channels, I-shapes or HSS with a clear gap s, joined every a. "
                    "The slenderness about y is modified for the connectors (E6). Battens go on "
                    "both sides; 0 = none."
                ),
            ),
        }
        self.title, text = texts[kind]
        layout = QVBoxLayout(self)
        intro = QLabel(text)
        intro.setWordWrap(True)
        layout.addWidget(intro)
        words = {"shape", "facing", "connectors"}
        headers = [tr("Name")]
        headers += [tr(h) if f in words else f"{tr(h)} [{length}]" for f, h in _INPUTS[kind]]
        headers += [f"A [{length}²]", f"Ix [{length}⁴]", f"Iy [{length}⁴]"]
        headers += [f"rx [{length}]", f"ry [{length}]"]
        if kind == "cover_plated":
            headers.append(f"Q/I [1/{length}]")
        elif kind == "double":
            headers += ["a/ri", tr("Notes")]
        self._table = QTableWidget(0, len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        enable_full_copy(self._table)
        self._table.itemChanged.connect(self._on_item)
        layout.addWidget(self._table)
        row = QHBoxLayout()
        add = QPushButton("Add")
        add.clicked.connect(lambda: self.add_section())
        remove = QPushButton("Remove")
        remove.clicked.connect(self.remove_selected)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout.addLayout(row)
        for section in (settings or DesignSettings()).compound_sections:
            if section.kind == kind:
                self.add_section(section)

    # ── rows ─────────────────────────────────────────────────────────
    def add_section(self, section: CompoundSection | None = None) -> None:
        """Append ``section``, or one to start from."""
        r = self._table.rowCount()
        if section is None:
            section = default_section(self._kind, f"{_PREFIX[self._kind]}{r + 1}", self._units)
        self._table.blockSignals(True)
        self._table.insertRow(r)
        self._table.setItem(r, 0, QTableWidgetItem(section.name))
        for column, field in enumerate(self._fields, start=1):
            value = getattr(section, field)
            if field in ("shape", "facing", "connectors"):
                self._table.setCellWidget(r, column, self._combo(field, value))
            else:
                self._table.setItem(r, column, QTableWidgetItem(format_float(value or 0.0)))
        self._table.blockSignals(False)
        self._refresh(r)

    def _combo(self, field: str, value: str) -> QComboBox:
        combo = QComboBox()
        if field == "shape":
            for name in shape_choices(self._kind):
                combo.addItem(name, name)
            if combo.findData(value) < 0:  # written another way, or not in the table
                combo.addItem(value, value)
        else:
            for text, data in _choices(field):
                combo.addItem(text, data)
        combo.setCurrentIndex(combo.findData(value))
        combo.currentIndexChanged.connect(lambda _i, c=combo: self._on_combo(c))
        return combo

    def remove_selected(self) -> None:
        for r in sorted({i.row() for i in self._table.selectedIndexes()}, reverse=True):
            self._table.removeRow(r)
        self.changed.emit()

    def _on_combo(self, combo: QComboBox) -> None:
        for r in range(self._table.rowCount()):
            for column in range(1, len(self._fields) + 1):
                if self._table.cellWidget(r, column) is combo:
                    self._refresh(r)
                    return

    def _on_item(self, item: QTableWidgetItem) -> None:
        if item.column() <= len(self._fields):
            self._refresh(item.row())

    def section_at(self, r: int) -> CompoundSection:
        """The section of row ``r``. Raises ValueError when it is incomplete or impossible."""
        name = self._table.item(r, 0)
        values: dict[str, Any] = {"name": (name.text() if name is not None else "").strip()}
        for column, field in enumerate(self._fields, start=1):
            widget = self._table.cellWidget(r, column)
            if isinstance(widget, QComboBox):
                values[field] = widget.currentData()
                continue
            item = self._table.item(r, column)
            text = item.text().strip() if item is not None else ""
            number = float(text) if text else 0.0
            values[field] = None if field in _OPTIONAL and number == 0.0 else number
        return _MODELS[self._kind](**values)

    def _refresh(self, r: int) -> None:
        count = self._table.columnCount() - 1 - len(self._fields)
        try:
            shape = compound_shape(self.section_at(r), self._units)
            texts: list[str] = [
                rounded("{}", v) for v in (shape.A, shape.Ix, shape.Iy, shape.rx, shape.ry)
            ]
            if isinstance(shape, CoveredShape):
                texts.append(rounded("{}", shape.shear_flow))
            elif isinstance(shape, PairShape):
                texts += [rounded("{}", shape.a / shape.ri), " ".join(shape.batten_notes())]
        except (KeyError, ValueError, ZeroDivisionError):
            texts = ["-"] * count
        self._table.blockSignals(True)
        for k, text in enumerate(texts):
            cell = table_item(text)
            cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._table.setItem(r, 1 + len(self._fields) + k, cell)
        self._table.blockSignals(False)
        self.changed.emit()

    # ── results ──────────────────────────────────────────────────────
    def sections(self) -> list[CompoundSection]:
        """The sections in the table. Raises ValueError for a row that cannot be used."""
        out: list[CompoundSection] = []
        for r in range(self._table.rowCount()):
            try:
                section = self.section_at(r)
                compound_shape(section, self._units)
            except (KeyError, ValueError) as exc:
                reason = exc.args[0] if exc.args else exc
                raise ValueError(f"{self.title}, {r + 1}: {reason}") from None
            out.append(section)
        return out


__all__ = ["CompoundTab"]
