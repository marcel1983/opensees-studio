"""The Seismic tab of Design → Composite Columns (AISC 341-22 D1.4b, H2 and G3.4a).

One section at a time: the ductility its members need, the frame they are part of and the
ties of the end regions, with what each member has to meet and the joints where the columns
have to be stronger than the beams. The rules are in :mod:`core.design.composite_seismic`
and :mod:`services.composite_seismic`; the dialog keeps the sections and runs the check.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QTableWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.design.composite_column_model import ColumnSeismic, CompositeColumn
from opensees_studio.core.number_format import shown_number
from opensees_studio.core.units import labels_for
from opensees_studio.services.composite_beams import code_units
from opensees_studio.services.design_i18n import translate_design
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import current_language, tr
from opensees_studio.views.stored_values import edited
from opensees_studio.views.table_copy import table_item

_FAIL = QColor("#f8d7da")
_HEADERS = ("Joint", "Columns", "Beams", "ΣM*pcc", "ΣM*pbe", "Ratio", "Status")


class ColumnSeismicTab(QWidget):
    """The ductility and the seismic ties of each composite section."""

    #: The section shown, with its new seismic data (a ``CompositeColumn``).
    changed = Signal(object)

    def __init__(self, units: Any) -> None:
        super().__init__()
        self._units = units
        self._labels = labels_for(units)
        self._columns: list[CompositeColumn] = []
        self._report: Any = None
        self._typing = False
        layout = QHBoxLayout(self)
        layout.addWidget(self._build_form(), 2)
        right = QVBoxLayout()
        self.members = QTextBrowser()
        right.addWidget(self.members, 3)
        right.addWidget(QLabel(tr("Strong column and weak beam (G3-1):")))
        self.table = QTableWidget(0, len(_HEADERS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in _HEADERS])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        right.addWidget(self.table, 2)
        layout.addLayout(right, 3)

    # ── the form ────────────────────────────────────────────────────
    def _choice(
        self, form: QFormLayout, text: str, items: tuple[tuple[str, str], ...]
    ) -> QComboBox:
        box = QComboBox()
        for shown, data in items:
            box.addItem(tr(shown), data)
        box.currentIndexChanged.connect(self._changed)
        form.addRow(tr(text), box)
        return box

    def _number(self, form: QFormLayout, text: str, tip: str = "") -> FloatField:
        field = FloatField()
        field.setRange(0.0, 1e15)
        if tip:
            field.setToolTip(tr(tip))
        field.valueChanged.connect(self._changed)
        form.addRow(f"{tr(text)} [{self._labels.length}]:", field)
        return field

    def _legs(self, form: QFormLayout, text: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(2, 20)
        spin.valueChanged.connect(self._changed)
        form.addRow(tr(text), spin)
        return spin

    def _tick(self, form: QFormLayout, text: str, tip: str) -> QCheckBox:
        box = QCheckBox(tr(text))
        box.setToolTip(tr(tip))
        box.toggled.connect(self._changed)
        form.addRow("", box)
        return box

    def _build_form(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        pick = QFormLayout()
        self.section = QComboBox()
        self.section.currentIndexChanged.connect(self._load)
        pick.addRow(tr("Section:"), self.section)
        layout.addLayout(pick)
        self.active = QGroupBox(tr("Check AISC 341 in its members"))
        self.active.setCheckable(True)
        self.active.toggled.connect(self._changed)
        form = self._form = QFormLayout(self.active)
        self.ductility = self._choice(
            form,
            "Members:",
            (("Highly ductile", "high"), ("Moderately ductile", "moderate")),
        )
        self.ductility.setToolTip(
            tr(
                "Special frames (C-SMF, C-SCBF, C-EBF) need highly ductile columns; intermediate "
                "moment frames (C-IMF), moderately ductile ones."
            )
        )
        self.role = self._choice(form, "They are:", (("Columns", "column"), ("Braces", "brace")))
        self.frame = self._choice(
            form, "Of a:", (("Moment frame", "moment"), ("Braced frame", "braced"))
        )
        layout.addWidget(self.active)
        self.ties = QGroupBox(tr("Ties of the encased section"))
        form = QFormLayout(self.ties)
        self.clear_height = self._number(form, "Clear height of the column")
        self.end_spacing = self._number(
            form,
            "Tie spacing at the ends",
            "Next to the joints; the spacing of the Sections tab is the one between the ends.",
        )
        self.end_length = self._number(form, "Length of each end region")
        self.legs_h = self._legs(form, "Tie legs along the depth:")
        self.legs_b = self._legs(form, "Tie legs along the flanges:")
        self.discontinued = self._tick(
            form,
            "It holds a wall or a braced frame that stops above",
            "Then the close ties go over the full height when the axial force passes 0.1 Pn.",
        )
        self.steel_carries = self._tick(
            form,
            "The steel shape alone carries 1.0D + 0.5L",
            "Then the hoop area of D1-8 and the close ties over the full height are not required.",
        )
        layout.addWidget(self.ties)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        layout.addStretch(1)
        return page

    def _widgets(self) -> tuple[QWidget, ...]:
        return (
            self.active, self.ductility, self.role, self.frame, self.clear_height,
            self.end_spacing, self.end_length, self.legs_h, self.legs_b, self.discontinued,
            self.steel_carries,
        )  # fmt: skip

    # ── what the dialog shows ───────────────────────────────────────
    def show_columns(self, columns: list[CompositeColumn], report: Any) -> None:
        """Take the sections and the last check of the dialog."""
        same = [c.name for c in columns] == [
            self.section.itemText(k) for k in range(self.section.count())
        ]
        self._columns, self._report = list(columns), report
        if not same:
            current = self.section.currentText()
            with QSignalBlocker(self.section):
                self.section.clear()
                self.section.addItems([c.name for c in columns])
                self.section.setCurrentIndex(max(self.section.findText(current), 0))
        if self._typing:  # the form is where the change comes from: leave the cursor alone
            self._show_parts()
        else:
            self._load()
        self._show_results()

    def _column(self) -> CompositeColumn | None:
        k = self.section.currentIndex()
        return self._columns[k] if 0 <= k < len(self._columns) else None

    def _default(self, column: CompositeColumn) -> ColumnSeismic:
        """What the form starts with: the ties D1.4b asks of a storey of 10 ft."""
        enc = column.encasement
        if enc is None:
            return ColumnSeismic()
        inch, _ksi = code_units(self._units)
        height = 120.0 * inch
        return ColumnSeismic(
            clear_height=height,
            end_spacing=min(enc.h / 4.0, enc.b / 4.0, 6.0 * enc.bar_diameter, 4.0 * inch),
            end_length=max(height / 6.0, enc.h, enc.b, 18.0 * inch),
            legs_h=enc.bars_b,
            legs_b=enc.bars_h,
        )

    def _load(self, *_: object) -> None:
        column = self._column()
        self.setEnabled(column is not None)
        if column is None:
            return
        spec = column.seismic or self._default(column)
        blockers = [QSignalBlocker(w) for w in self._widgets()]
        self.active.setChecked(column.seismic is not None)
        for box, value in (
            (self.ductility, spec.ductility),
            (self.role, spec.role),
            (self.frame, spec.frame),
        ):
            box.setCurrentIndex(box.findData(value))
        self.clear_height.setValue(spec.clear_height)
        self.end_spacing.setValue(spec.end_spacing)
        self.end_length.setValue(spec.end_length)
        self.legs_h.setValue(spec.legs_h)
        self.legs_b.setValue(spec.legs_b)
        self.discontinued.setChecked(spec.discontinued)
        self.steel_carries.setChecked(spec.steel_carries_gravity)
        del blockers
        self.message.clear()
        self._show_parts()
        self._show_results()

    def _show_parts(self) -> None:
        column = self._column()
        encased = column is not None and column.encasement is not None
        self._form.setRowVisible(self.role, not encased)
        self._form.setRowVisible(self.frame, self.role.currentData() == "column")
        self.ties.setVisible(encased and self.active.isChecked())

    def _changed(self, *_: object) -> None:
        column = self._column()
        if column is None:
            return
        self._show_parts()
        spec: ColumnSeismic | None = None
        if self.active.isChecked():
            spec = edited(
                column.seismic or self._default(column),
                ductility=self.ductility.currentData(),
                role=self.role.currentData(),
                frame=self.frame.currentData(),
                clear_height=self.clear_height.value(),
                end_spacing=self.end_spacing.value(),
                end_length=self.end_length.value(),
                legs_h=self.legs_h.value(),
                legs_b=self.legs_b.value(),
                discontinued=self.discontinued.isChecked(),
                steel_carries_gravity=self.steel_carries.isChecked(),
            )
        try:
            changed = edited(column, seismic=spec)
        except ValueError:
            self.message.setText(tr("Give the clear height and the ties of the ends."))
            return
        self.message.clear()
        if changed != column:
            self._typing = True
            try:
                self.changed.emit(changed)
            finally:
                self._typing = False

    # ── results ─────────────────────────────────────────────────────
    def _show_results(self) -> None:
        language = current_language()

        def t(text: str) -> str:
            return translate_design(text, language)

        column, lines = self._column(), []
        rows = [] if self._report is None or column is None else self._report.rows
        for row in rows:
            if column is None or row.column != column.name or not row.seismic:
                continue
            lines.append(f"<b>{row.label}</b>")
            lines += [
                f"{t(q.name)}: {q.text} — {'OK' if q.met else '<b>NG</b>'}" for q in row.seismic
            ]
        if not lines:
            lines = [tr("Tick the check, and give the section to members of an analysed model.")]
        self.members.setHtml("<br>".join(lines))
        joints = [] if self._report is None else self._report.joints
        self.table.setRowCount(len(joints))
        for r, joint in enumerate(joints):
            values = (
                f"{joint.joint} {joint.direction}".strip(),
                joint.columns,
                joint.beams,
                shown_number(joint.column_moment),
                shown_number(joint.beam_moment),
                shown_number(joint.ratio),
                tr(joint.status),
            )
            for c, text in enumerate(values):
                item = table_item(text)
                if joint.status == "NG":
                    item.setBackground(_FAIL)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()


__all__ = ["ColumnSeismicTab"]
