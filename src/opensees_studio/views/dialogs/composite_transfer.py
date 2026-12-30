"""The Load Transfer tab of Design → Composite Columns (AISC 360-22 Sections I6 and I8.3).

One section at a time: what the connections load, the mechanism that takes the force across
the interface and its plates or studs, with every joint of the columns that use it. The
rules are in :mod:`core.design.load_transfer` and the forces of the joints in
:mod:`services.load_transfer`; the dialog keeps the sections and runs the check.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.design.composite_column_model import (
    CompositeColumn,
    LoadTransfer,
)
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.number_format import format_number, shown_number
from opensees_studio.core.units import labels_for
from opensees_studio.services.design_i18n import translate_design
from opensees_studio.services.load_transfer import (
    TransferRow,
    default_plates,
    default_studs,
    propose_transfer,
)
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import current_language, tr
from opensees_studio.views.stored_values import edited
from opensees_studio.views.table_copy import table_item

_FAIL = QColor("#f8d7da")
_HEADERS = ("Joint", "Members", "Section", "Pr", "Vr'", "Ratio", "Status")


class LoadTransferTab(QWidget):
    """How the load of the joints gets into each composite section."""

    #: The section shown, with its new load transfer (a ``CompositeColumn``).
    changed = Signal(object)

    def __init__(self, units: Any) -> None:
        super().__init__()
        self._units = units
        self._labels = labels_for(units)
        self._columns: list[CompositeColumn] = []
        self._rows: list[TransferRow] = []
        self._settings = DesignSettings()
        self._typing = False
        layout = QHBoxLayout(self)
        layout.addWidget(self._build_form(), 2)
        right = QVBoxLayout()
        self.table = QTableWidget(0, len(_HEADERS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in _HEADERS])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.currentCellChanged.connect(lambda r, *_: self._show_detail(r))
        right.addWidget(self.table, 1)
        self.detail = QTextBrowser()
        right.addWidget(self.detail, 2)
        layout.addLayout(right, 3)

    # ── the form ────────────────────────────────────────────────────
    def _number(self, form: QFormLayout, text: str, unit: str, tip: str = "") -> FloatField:
        field = FloatField()
        field.setRange(0.0, 1e15)
        if tip:
            field.setToolTip(tr(tip))
        field.valueChanged.connect(self._changed)
        form.addRow(f"{tr(text)} [{unit}]:", field)
        return field

    def _count(self, form: QFormLayout, text: str, most: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(1, most)
        spin.valueChanged.connect(self._changed)
        form.addRow(tr(text), spin)
        return spin

    def _build_form(self) -> QWidget:
        length, stress = self._labels.length, self._labels.stress
        page = QWidget()
        layout = QVBoxLayout(page)
        pick = QFormLayout()
        self.section = QComboBox()
        self.section.currentIndexChanged.connect(self._load)
        pick.addRow(tr("Section:"), self.section)
        layout.addLayout(pick)
        self.active = QGroupBox(tr("Check the load transfer at its joints"))
        self.active.setCheckable(True)
        self.active.toggled.connect(self._changed)
        form = QFormLayout(self.active)
        self.applied_to = QComboBox()
        self.applied_to.addItem(tr("The steel"), "steel")
        self.applied_to.addItem(tr("The concrete"), "concrete")
        self.applied_to.addItem(tr("Steel and concrete together"), "both")
        self.applied_to.setToolTip(
            tr(
                "A shear tab or a bracket welded to the column loads the steel; a cap plate that "
                "bears on the whole section loads both."
            )
        )
        self.applied_to.currentIndexChanged.connect(self._changed)
        form.addRow(tr("The connection loads:"), self.applied_to)
        self.mechanism = QComboBox()
        self.mechanism.currentIndexChanged.connect(self._changed)
        form.addRow(tr("Transferred by:"), self.mechanism)
        self.connection_depth = self._number(
            form,
            "Connection depth",
            length,
            "The load introduction length is this depth and twice the smallest side of the "
            "column beyond it (I6.4).",
        )
        layout.addWidget(self.active)
        self.plates = QGroupBox(tr("Internal bearing plates"))
        form = QFormLayout(self.plates)
        self._plates_form = form
        self.plate_t = self._number(form, "Plate thickness", length)
        self.plate_fy = self._number(form, "Fy of the plates", stress)
        self.projection = self._number(
            form, "Projection from the wall", length, "The plate is a ring open in the middle."
        )
        self.clip = self._number(form, "Clipped corners", length)
        self.sets = self._count(form, "Levels of plates:", 20)
        layout.addWidget(self.plates)
        self.studs = QGroupBox(tr("Headed studs"))
        form = QFormLayout(self.studs)
        self._studs_form = form
        self.stud_d = self._number(form, "Stud diameter", length)
        self.stud_l = self._number(
            form, "Stud length", length, "From its base to the top of the head, once welded."
        )
        self.stud_fu = self._number(form, "Fu of the studs", stress)
        self.faces = self._count(form, "Faces with studs:", 4)
        self.per_face = self._count(form, "Studs per row on each face:", 10)
        self.gage = self._number(form, "Between studs of a row", length)
        self.rows = self._count(form, "Rows of studs:", 100)
        self.spacing = self._number(form, "Between rows", length)
        self.stud_tension = self._number(
            form,
            "Tension on each stud",
            self._labels.force,
            "Required by the connection, besides the shear; 0 = none.",
        )
        layout.addWidget(self.studs)
        self.propose = QPushButton(tr("Propose Plates or Studs"))
        self.propose.setToolTip(
            tr("The fewest rows of studs, or the thinnest plates, that pass at every joint.")
        )
        self.propose.clicked.connect(self.run_proposal)
        layout.addWidget(self.propose)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        layout.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(page)
        self._area, self._page = area, page
        return area

    def _widgets(self) -> tuple[QWidget, ...]:
        return (
            self.active, self.applied_to, self.mechanism, self.connection_depth, self.plate_t, self.plate_fy,
            self.projection, self.clip, self.sets, self.stud_d, self.stud_l, self.stud_fu,
            self.faces, self.per_face, self.gage, self.rows, self.spacing, self.stud_tension,
        )  # fmt: skip

    # ── what the dialog shows ───────────────────────────────────────
    def show_columns(
        self, columns: list[CompositeColumn], report: Any, settings: DesignSettings
    ) -> None:
        """Take the sections and the last check of the dialog."""
        same = [c.name for c in columns] == [
            self.section.itemText(k) for k in range(self.section.count())
        ]
        self._columns, self._settings = list(columns), settings
        self._rows = list(report.transfers) if report is not None else []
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
        self._fill_table()

    def _column(self) -> CompositeColumn | None:
        k = self.section.currentIndex()
        return self._columns[k] if 0 <= k < len(self._columns) else None

    def _load(self, *_: object) -> None:
        column = self._column()
        self.setEnabled(column is not None)
        if column is None:
            return
        encased = column.encasement is not None
        how = column.transfer
        plates = (how.plates if how else None) or default_plates(self._units)
        studs = (how.studs if how else None) or default_studs(self._units)
        blockers = [QSignalBlocker(w) for w in self._widgets()]
        self.active.setChecked(how is not None)
        self.mechanism.clear()
        if not encased:
            self.mechanism.addItem(tr("Direct bond"), "bond")
        self.mechanism.addItem(tr("Internal bearing plates"), "bearing")
        self.mechanism.addItem(tr("Headed studs"), "anchors")
        wanted = how.mechanism if how else ("anchors" if encased else "bond")
        self.mechanism.setCurrentIndex(self.mechanism.findData(wanted))
        part = how.applied_to if how else "steel"
        self.applied_to.setCurrentIndex(self.applied_to.findData(part))
        for field, value in (
            (self.connection_depth, how.connection_depth if how else 0.0),
            (self.plate_t, plates.thickness),
            (self.plate_fy, plates.fy),
            (self.projection, plates.projection),
            (self.clip, plates.clip),
            (self.stud_d, studs.diameter),
            (self.stud_l, studs.length),
            (self.stud_fu, studs.fu),
            (self.gage, studs.gage),
            (self.spacing, studs.spacing),
            (self.stud_tension, studs.tension),
        ):
            field.setValue(value)
        self.sets.setValue(plates.sets)
        self.faces.setValue(studs.faces)
        self.per_face.setValue(studs.per_face)
        self.rows.setValue(studs.rows)
        del blockers
        self._plates_form.setRowVisible(self.projection, not encased)
        self._plates_form.setRowVisible(self.clip, encased)
        self._studs_form.setRowVisible(self.faces, not encased)
        self._show_parts()

    def _show_parts(self) -> None:
        on, how = self.active.isChecked(), self.mechanism.currentData()
        self.plates.setVisible(on and how == "bearing")
        self.studs.setVisible(on and how == "anchors")
        # Wide enough for its fields: only the height scrolls.
        bar = self._area.verticalScrollBar().sizeHint().width()
        self._area.setMinimumWidth(self._page.minimumSizeHint().width() + bar + 4)
        self.propose.setEnabled(on and how != "bond" and bool(self._mine()))

    def _mine(self) -> list[TransferRow]:
        name = self.section.currentText()
        return [r for r in self._rows if r.column == name]

    def _transfer(self, stored: LoadTransfer | None) -> LoadTransfer | None:
        """What the form says; ``None`` when the check is off."""
        if not self.active.isChecked():
            return None
        how = self.mechanism.currentData()
        shown: dict[str, Any] = dict(
            applied_to=self.applied_to.currentData(),
            mechanism=how,
            connection_depth=self.connection_depth.value(),
            plates=None,
            studs=None,
        )
        if how == "bearing":
            before = (stored.plates if stored else None) or default_plates(self._units)
            shown["plates"] = edited(
                before,
                thickness=self.plate_t.value(),
                fy=self.plate_fy.value(),
                projection=self.projection.value(),
                clip=self.clip.value(),
                sets=self.sets.value(),
            )
        elif how == "anchors":
            studs = (stored.studs if stored else None) or default_studs(self._units)
            shown["studs"] = edited(
                studs,
                diameter=self.stud_d.value(),
                length=self.stud_l.value(),
                fu=self.stud_fu.value(),
                faces=self.faces.value(),
                per_face=self.per_face.value(),
                gage=self.gage.value(),
                rows=self.rows.value(),
                spacing=self.spacing.value(),
                tension=self.stud_tension.value(),
            )
        return LoadTransfer(**shown)

    def _changed(self, *_: object) -> None:
        column = self._column()
        if column is None:
            return
        self._show_parts()
        try:
            changed = edited(column, transfer=self._transfer(column.transfer))
        except ValueError:
            self.message.setText(tr("Every size and strength has to be greater than zero."))
            return
        self.message.clear()
        if changed != column:
            self._typing = True
            try:
                self.changed.emit(changed)
            finally:
                self._typing = False

    def run_proposal(self) -> None:
        """Put in the form the least studs or plates that pass at every joint."""
        column = self._column()
        if column is None:
            return
        found = propose_transfer(column, self._rows, self._settings, self._units)
        if found is None:
            self.message.setText(
                tr("Nothing of this kind passes: change its sizes or the mechanism.")
            )
            return
        self.changed.emit(column.model_copy(update={"transfer": found}))
        self.message.setText(tr("Proposal in the form: it passes at every joint."))

    # ── results ─────────────────────────────────────────────────────
    def _fill_table(self) -> None:
        current = max(self.table.currentRow(), 0)
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self._rows))
            for r, row in enumerate(self._rows):
                check = row.check
                values = (
                    row.joint,
                    row.members,
                    row.column,
                    shown_number(row.external),
                    shown_number(check.force) if check else "",
                    shown_number(check.ratio) if check else "",
                    tr(row.status),
                )
                for c, text in enumerate(values):
                    item = table_item(text)
                    if row.status == "NG":
                        item.setBackground(_FAIL)
                    self.table.setItem(r, c, item)
            self.table.resizeColumnsToContents()
            if self._rows:
                self.table.setCurrentCell(min(current, len(self._rows) - 1), 0)
        if self._rows:
            self._show_detail(self.table.currentRow())
        else:
            self.detail.setPlainText(
                tr(
                    "No joint to check yet: define the load transfer of a section that members "
                    "use, and run the analysis."
                )
            )

    def _show_detail(self, r: int) -> None:
        if not 0 <= r < len(self._rows):
            return
        row = self._rows[r]
        language = current_language()

        def t(text: str) -> str:
            return translate_design(text, language)

        lines = [f"<b>{row.joint}</b>: {row.column}, {row.members}"]
        check = row.check
        if check is not None:
            force, length = self._labels.force, self._labels.length
            lines += [
                f"{tr('Load set')}: {t(row.load_set)}",
                f"{t('Force across the interface')}: Vr' = {format_number(check.force)} {force} "
                f"({check.allocation.equation}, {format_number(check.allocation.fraction)} Pr)",
                f"{t('Load introduction length (I6.4)')}: {format_number(check.length)} {length}",
                "<table cellspacing='4'>"
                + "".join(
                    f"<tr><td>{t(c.name)}</td><td>{t(c.equation)}</td>"
                    f"<td>{format_number(c.demand)}</td><td>{format_number(c.capacity)}</td>"
                    f"<td><b>{format_number(c.ratio)}</b></td></tr>"
                    for c in check.checks
                )
                + "</table>",
            ]
            if check.studs_needed is not None:
                lines.append(f"{t('Studs needed for the shear')}: {check.studs_needed}")
            lines += [
                f"{t(q.name)}: {q.text} — {'OK' if q.met else '<b>NG</b>'}"
                for q in check.requirements
            ]
        lines += [t(note) for note in row.notes]
        self.detail.setHtml("<br>".join(lines))


__all__ = ["LoadTransferTab"]
