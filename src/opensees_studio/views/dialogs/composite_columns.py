"""Design → Composite Columns (AISC 360-22 Chapter I): sections, check and steel proposal.

The strengths are in :mod:`core.design.composite_column`; the analysis section, the check
over the results in memory and the proposal are in :mod:`services.composite_columns`. The
dialog edits ``DesignSettings.composite_columns``: the list of sections on the left, the
fields of the one picked and what they give on the right, and the check of what is on
screen in the second tab. OK hands the settings and the analysis sections to add or
update back; the controller stores them in one undo step.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.aisc import load_shapes
from opensees_studio.core.design.composite_column import (
    compression,
    flexure,
    requirements,
)
from opensees_studio.core.design.composite_column_model import (
    CompositeColumn,
    CompositeColumnSettings,
    Encasement,
    SteelBox,
)
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.core.number_format import format_number, shown_number
from opensees_studio.core.sections import ElasticSection
from opensees_studio.core.units import labels_for
from opensees_studio.services.composite_columns import (
    ColumnReport,
    SteelProposal,
    analysis_section,
    composite_column_check,
    default_column,
    propose_steel,
    same_section,
    section_of,
    steel_text,
)
from opensees_studio.services.design_i18n import translate_design
from opensees_studio.views.dialogs.composite_seismic import ColumnSeismicTab
from opensees_studio.views.dialogs.composite_transfer import LoadTransferTab
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import current_language, tr
from opensees_studio.views.screen_fit import FittedDialog
from opensees_studio.views.stored_values import edited
from opensees_studio.views.table_copy import rounded, table_item

_FAIL = QColor("#f8d7da")
_KINDS = (
    ("filled", "Add Filled HSS or Pipe"),
    ("box", "Add Filled Box of Plates"),
    ("encased", "Add Encased W-Shape"),
)
_RESULT_HEADERS = (
    "Member",
    "Section",
    "Steel",
    "Lcx",
    "Lcy",
    "φPn or Pn/Ω",
    "φMnx or Mnx/Ω",
    "φMny or Mny/Ω",
    "Ratio",
    "Status",
)


def _kind(column: CompositeColumn) -> str:
    if column.encasement is not None:
        return "encased"
    return "box" if column.box is not None else "filled"


class CompositeColumnsDialog(FittedDialog):
    """Define filled and encased columns, check them and propose their steel."""

    def __init__(
        self, project: Any, case_results: Mapping[int, Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Composite Columns (AISC 360-22 Chapter I)"))
        self.setProperty(TOPIC_PROPERTY, "design.composite_columns")
        self.resize(1080, 680)
        self._project = project
        self._results = case_results
        self._design: DesignSettings = project.design or DesignSettings()
        stored = self._design.composite_columns or CompositeColumnSettings()
        self._columns: list[CompositeColumn] = list(stored.columns)
        self._labels = labels_for(project.meta.units)
        self._report: ColumnReport | None = None
        self._proposals: list[SteelProposal] = []
        self._error = ""
        self.select_failing_requested = False

        root = QVBoxLayout(self)
        intro = QLabel(
            tr(
                "HSS, pipes and boxes filled with concrete, and W-shapes encased in reinforced "
                "concrete. A member whose section has one of these names is checked here instead "
                "of in the steel frame check."
            )
        )
        intro.setWordWrap(True)
        root.addWidget(intro)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_sections(stored)
        self._build_check()
        self.transfer = LoadTransferTab(project.meta.units)
        self.transfer.changed.connect(self._store)
        self.tabs.addTab(self.transfer, tr("Load Transfer"))
        self.seismic = ColumnSeismicTab(project.meta.units)
        self.seismic.changed.connect(self._store)
        self.tabs.addTab(self.seismic, tr("Seismic (AISC 341)"))
        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.select_failing = QPushButton(tr("Select Failing Members"))
        self.select_failing.setEnabled(False)
        self.select_failing.clicked.connect(self._on_select_failing)
        self._buttons.addButton(self.select_failing, QDialogButtonBox.ButtonRole.ActionRole)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        root.addWidget(self._buttons)
        self.tabs.currentChanged.connect(lambda k: self.check() if k else None)
        self._fill_list(0)
        if self._columns and self._results:
            self.check()

    # ── sections ────────────────────────────────────────────────────
    def _build_sections(self, stored: CompositeColumnSettings) -> None:
        page = QWidget()
        row = QHBoxLayout(page)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._load)
        left.addWidget(self.list, 1)
        for kind, text in _KINDS:
            button = QPushButton(tr(text))
            button.clicked.connect(lambda _checked=False, k=kind: self.add_column(k))
            left.addWidget(button)
        self.remove = QPushButton(tr("Remove Section"))
        self.remove.clicked.connect(self.remove_current)
        left.addWidget(self.remove)
        row.addLayout(left, 1)
        self.form = QWidget()
        form_layout = QVBoxLayout(self.form)
        form_layout.setContentsMargins(0, 0, 0, 0)
        form_layout.addWidget(self._steel_group())
        form_layout.addWidget(self._encasement_group())
        form_layout.addStretch(1)
        row.addWidget(self.form, 2)
        right = QVBoxLayout()
        self.preview = QTextBrowser()
        right.addWidget(self.preview, 1)
        options = QFormLayout()
        self.interaction = QComboBox()
        self.interaction.addItem(tr("Plastic curve or Table I5.1 (I5)"), "plastic")
        self.interaction.addItem(tr("Equations of H1.1, conservative"), "h1")
        self.interaction.setCurrentIndex(0 if stored.interaction == "plastic" else 1)
        options.addRow(tr("Axial force and bending:"), self.interaction)
        right.addLayout(options)
        self.update_sections = QCheckBox(tr("Add or update their analysis sections"))
        self.update_sections.setToolTip(
            tr(
                "OK gives each column a frame section with its effective stiffness (EI)eff and "
                "its weight. Assign that section to the members."
            )
        )
        self.update_sections.setChecked(True)
        right.addWidget(self.update_sections)
        row.addLayout(right, 2)
        self.tabs.addTab(page, tr("Sections"))

    def _number(self, form: QFormLayout, text: str, unit: str, tip: str = "") -> FloatField:
        field = FloatField()
        field.setRange(0.0, 1e15)
        if tip:
            field.setToolTip(tr(tip))
        field.valueChanged.connect(self._changed)
        form.addRow(f"{tr(text)} [{unit}]:", field)
        return field

    def _steel_group(self) -> QGroupBox:
        length, stress = self._labels.length, self._labels.stress
        box = QGroupBox(tr("Steel and concrete"))
        form = QFormLayout(box)
        self.name = QLineEdit()
        self.name.textEdited.connect(self._changed)
        form.addRow(tr("Name:"), self.name)
        self.steel = QComboBox()
        self.steel.setEditable(True)
        self.steel.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.steel.currentTextChanged.connect(self._changed)
        form.addRow(tr("Steel shape:"), self.steel)
        self.box_h = self._number(form, "Box depth", length)
        self.box_b = self._number(form, "Box width", length)
        self.box_t = self._number(form, "Plate thickness", length)
        self.fy = self._number(form, "Fy", stress)
        self.fc = self._number(form, "f'c", stress)
        self.wc = self._number(
            form, "wc", f"{self._labels.force}/{length}³", "Unit weight of the concrete."
        )
        self.lightweight = QCheckBox(tr("Lightweight concrete"))
        self.lightweight.toggled.connect(self._changed)
        form.addRow("", self.lightweight)
        self._steel_form = form
        return box

    def _count(self, form: QFormLayout, text: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(2, 20)
        spin.valueChanged.connect(self._changed)
        form.addRow(tr(text), spin)
        return spin

    def _encasement_group(self) -> QGroupBox:
        length, stress = self._labels.length, self._labels.stress
        self.encasement = QGroupBox(tr("Encasement"))
        form = QFormLayout(self.encasement)
        self.enc_h = self._number(form, "Size along the depth", length)
        self.enc_b = self._number(form, "Size along the flanges", length)
        self.bars_h = self._count(form, "Bars per face along the depth:")
        self.bars_b = self._count(form, "Bars per face along the flanges:")
        self.bar_diameter = self._number(form, "Longitudinal bar diameter", length)
        self.bar_centre = self._number(form, "Face to centre of bars", length)
        self.fyr = self._number(form, "Fy of bars and ties", stress)
        self.tie_diameter = self._number(form, "Tie diameter", length)
        self.tie_spacing = self._number(form, "Tie spacing", length)
        self.anchors = QCheckBox(tr("Steel anchors along the member"))
        self.anchors.setToolTip(
            tr(
                "With them the bending strength is that of the whole section (I3.3); without "
                "them, the steel shape's alone. The studs that bring in the load of the joints are "
                "in the Load Transfer tab."
            )
        )
        self.anchors.toggled.connect(self._changed)
        form.addRow("", self.anchors)
        return self.encasement

    def _fields(self) -> tuple[QWidget, ...]:
        return (
            self.name, self.steel, self.box_h, self.box_b, self.box_t, self.fy, self.fc, self.wc,
            self.lightweight, self.enc_h, self.enc_b, self.bars_h, self.bars_b, self.bar_diameter,
            self.bar_centre, self.fyr, self.tie_diameter, self.tie_spacing, self.anchors,
        )  # fmt: skip

    def _fill_list(self, current: int) -> None:
        with QSignalBlocker(self.list):
            self.list.clear()
            self.list.addItems([c.name for c in self._columns])
            self.list.setCurrentRow(min(current, len(self._columns) - 1))
        self._load(self.list.currentRow())

    def add_column(self, kind: str) -> None:
        if self._error:
            return
        taken = {c.name.upper() for c in self._columns}
        number = next(k for k in range(1, len(taken) + 2) if f"CC{k}" not in taken)
        self._columns.append(default_column(f"CC{number}", kind, self._project.meta.units))
        self._fill_list(len(self._columns) - 1)

    def remove_current(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._columns):
            del self._columns[row]
            self._error = ""
            self._fill_list(max(row - 1, 0))

    def _load(self, row: int) -> None:
        """Show the column of ``row`` in the form."""
        there = 0 <= row < len(self._columns)
        self.form.setVisible(there)
        self.remove.setEnabled(there)
        self._error = ""
        if not there:
            self.preview.setHtml(tr("Add a section to start."))
            self._validate()
            return
        column = self._columns[row]
        kind = _kind(column)
        blockers = [QSignalBlocker(w) for w in self._fields()]
        families = {"W"} if kind == "encased" else {"HSS", "HSS_R", "PIPE"}
        self.steel.clear()
        if kind != "box":
            self.steel.addItems([n for n, s in load_shapes().items() if s.family in families])
        self.steel.setCurrentText(column.steel)
        self.name.setText(column.name)
        box = column.box
        for field, value in (
            (self.box_h, box.h if box else 0.0),
            (self.box_b, box.b if box else 0.0),
            (self.box_t, box.t if box else 0.0),
            (self.fy, column.fy),
            (self.fc, column.fc),
            (self.wc, column.wc),
        ):
            field.setValue(value)
        self.lightweight.setChecked(column.lightweight)
        enc = column.encasement
        if enc is not None:
            self.enc_h.setValue(enc.h)
            self.enc_b.setValue(enc.b)
            self.bars_h.setValue(enc.bars_h)
            self.bars_b.setValue(enc.bars_b)
            self.bar_diameter.setValue(enc.bar_diameter)
            self.bar_centre.setValue(enc.bar_centre)
            self.fyr.setValue(enc.fyr)
            self.tie_diameter.setValue(enc.tie_diameter)
            self.tie_spacing.setValue(enc.tie_spacing)
            self.anchors.setChecked(enc.anchors)
        del blockers
        self._steel_form.setRowVisible(self.steel, kind != "box")
        for field in (self.box_h, self.box_b, self.box_t):
            self._steel_form.setRowVisible(field, kind == "box")
        self.encasement.setVisible(enc is not None)
        self._show_preview()

    def _from_form(self, stored: CompositeColumn) -> CompositeColumn:
        shown: dict[str, Any] = dict(
            name=self.name.text().strip(),
            fy=self.fy.value(),
            fc=self.fc.value(),
            wc=self.wc.value(),
            lightweight=self.lightweight.isChecked(),
        )
        if stored.box is not None:
            shown["box"] = SteelBox(
                h=self.box_h.value(), b=self.box_b.value(), t=self.box_t.value()
            )
        else:
            shown["steel"] = self.steel.currentText().strip()
        if stored.encasement is not None:
            shown["encasement"] = Encasement(
                h=self.enc_h.value(),
                b=self.enc_b.value(),
                bars_h=self.bars_h.value(),
                bars_b=self.bars_b.value(),
                bar_diameter=self.bar_diameter.value(),
                bar_centre=self.bar_centre.value(),
                fyr=self.fyr.value(),
                tie_diameter=self.tie_diameter.value(),
                tie_spacing=self.tie_spacing.value(),
                anchors=self.anchors.isChecked(),
            )
        return edited(stored, **shown)

    def _changed(self, *_: object) -> None:
        row = self.list.currentRow()
        if not 0 <= row < len(self._columns):
            return
        try:
            column = self._from_form(self._columns[row])
        except ValueError as exc:
            self._error = _first_line(exc)
            self.preview.setHtml(f"<b>{tr('Not a possible section')}</b><br>{self._error}")
            self._validate()
            return
        self._error = ""
        self._columns[row] = column
        item = self.list.item(row)
        if item is not None:
            item.setText(column.name)
        self._show_preview()

    def _show_preview(self) -> None:
        column = self._columns[self.list.currentRow()]
        language = current_language()
        lab = self._labels
        try:
            section = section_of(column, self._project.meta.units)
        except ValueError as exc:
            self._error = str(exc)
            self.preview.setHtml(f"<b>{tr('Not a possible section')}</b><br>{exc}")
            self._validate()
            return
        method = self._design.method
        axial = compression(section, method, length_x=0.0, length_y=0.0)
        moments = [flexure(section, method, major=major) for major in (True, False)]
        moment = f"{lab.force}·{lab.length}"
        area, rigidity = f"{lab.length}²", f"{lab.force}·{lab.length}²"
        phi = ("φPn", "φMnx", "φMny") if method == "LRFD" else ("Pn/Ω", "Mnx/Ω", "Mny/Ω")
        rows = [
            ("As", section.As, area),
            ("Ac", section.Ac, area),
            ("Asr", section.Asr, area),
            (f"(EI)eff, {tr('major axis')}", section.rigidity(True), rigidity),
            (f"(EI)eff, {tr('minor axis')}", section.rigidity(False), rigidity),
            (f"{phi[0]}, Lc = 0", axial.available, lab.force),
            (phi[1], moments[0].available, moment),
            (phi[2], moments[1].available, moment),
        ]
        lines = [f"<b>{column.name}</b>: {steel_text(column)}"]
        if section.encasement is None:
            lines.append(
                f"{tr('Class in compression')}: <b>{translate_design(section.axial_class, language)}</b>"
            )
        lines.append(
            _table(
                f"<td>{name}</td><td align='right'>{format_number(value)}</td><td>{unit}</td>"
                for name, value, unit in rows
            )
        )
        lines += [_requirement(r, language) for r in requirements(section)]
        self.preview.setHtml("<br>".join(lines))
        self._validate()

    def _validate(self) -> None:
        names = [c.name.strip().upper() for c in self._columns]
        problem = self._error
        twice = next((n for n in names if names.count(n) > 1), None)
        shape = next((n for n in names if n in load_shapes()), None)
        if not problem and twice is not None:
            problem = tr("The name {name} is used twice.").format(name=twice)
        elif not problem and shape is not None:
            problem = tr("{name} is an AISC shape: give the column another name.").format(
                name=shape
            )
        if problem and not self._error:
            self.preview.setHtml(f"<b>{problem}</b>")
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not problem)
        for tab in (1, 2, 3):
            self.tabs.setTabEnabled(tab, not problem)
        self.list.setEnabled(not self._error)

    # ── check and proposal ──────────────────────────────────────────
    def _build_check(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, len(_RESULT_HEADERS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in _RESULT_HEADERS])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.currentCellChanged.connect(lambda r, *_: self._show_detail(r))
        layout.addWidget(self.table, 1)
        self.detail = QTextBrowser()
        layout.addWidget(self.detail, 1)
        row = QHBoxLayout()
        self.propose = QPushButton(tr("Propose Steel"))
        self.propose.setToolTip(
            tr("The lightest steel of the same kind that passes in every member of each section.")
        )
        self.propose.clicked.connect(self.run_proposal)
        row.addWidget(self.propose)
        row.addWidget(QLabel(f"{tr('Largest outside size')} [{self._labels.length}]:"))
        self.largest = FloatField()
        self.largest.setRange(0.0, 1e15)
        self.largest.setToolTip(tr("Of an HSS or a pipe; 0 = no limit."))
        row.addWidget(self.largest)
        self.use_proposal = QPushButton(tr("Use Proposed Steel"))
        self.use_proposal.setEnabled(False)
        self.use_proposal.clicked.connect(self.apply_proposal)
        row.addWidget(self.use_proposal)
        row.addStretch(1)
        layout.addLayout(row)
        self.tabs.addTab(page, tr("Check"))

    def settings(self) -> DesignSettings:
        """The project's design settings with what the dialog holds."""
        columns = edited(
            self._design.composite_columns or CompositeColumnSettings(),
            columns=list(self._columns),
            interaction=self.interaction.currentData(),
        )
        empty = columns == CompositeColumnSettings()
        return self._design.model_copy(update={"composite_columns": None if empty else columns})

    def sections(self) -> tuple[list[ElasticSection], list[ElasticSection]]:
        """The analysis sections to add, and those to update, when asked."""
        if not self.update_sections.isChecked():
            return [], []
        units, ndm = self._project.meta.units, self._project.ndm
        by_name = {(s.name or "").strip().upper(): s for s in self._project.sections}
        next_id = self._project.next_section_id()
        new: list[ElasticSection] = []
        changed: list[ElasticSection] = []
        for column in self._columns:
            present = by_name.get(column.name.strip().upper())
            section_id = next_id if present is None else present.id
            section = analysis_section(column, section_id=section_id, units=units, ndm=ndm)
            if present is None:
                new.append(section)
                next_id += 1
            elif isinstance(present, ElasticSection) and not same_section(present, section):
                changed.append(section)
        return new, changed

    def report(self) -> ColumnReport | None:
        return self._report

    def failing_elements(self) -> set[int]:
        if self._report is None:
            return set()
        joints = {e for r in self._report.failing_transfers for e in r.element_ids}
        weak = {e for r in self._report.failing_joints for e in r.element_ids}
        return {r.element_id for r in self._report.failing} | joints | weak

    def _on_select_failing(self) -> None:
        self.select_failing_requested = True
        self.accept()

    def check(self) -> None:
        """Run the check on what the dialog holds now."""
        self._report = report = composite_column_check(
            self._project, self._results, self.settings()
        )
        language = current_language()
        said = (
            (report.summary(), report.transfer_summary(), report.seismic_summary())
            if report.rows
            else ()
        )
        self.summary.setText(" ".join(translate_design(text, language) for text in said))
        self.transfer.show_columns(self._columns, report, self.settings())
        self.seismic.show_columns(self._columns, report)
        self.select_failing.setEnabled(bool(self.failing_elements()))
        self.propose.setEnabled(any(r.check is not None for r in report.rows))
        self.table.setRowCount(len(report.rows))
        for r, row in enumerate(report.rows):
            s = row.strengths
            values = (
                row.label,
                row.column,
                row.steel,
                shown_number(row.lengths[0]) if s else "",
                shown_number(row.lengths[1]) if s else "",
                shown_number(s.compression.available) if s else "",
                shown_number(s.major.available) if s else "",
                shown_number(s.minor.available) if s else "",
                shown_number(row.ratio) if row.check else "",
                tr(row.status),
            )
            for c, text in enumerate(values):
                item = table_item(text)
                if row.status == "NG":
                    item.setBackground(_FAIL)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        self.detail.setPlainText("\n".join(translate_design(n, language) for n in report.notes))

    def _store(self, column: CompositeColumn) -> None:
        """The Load Transfer or the Seismic tab changed ``column``: keep it and check again."""
        self._columns = [column if c.name == column.name else c for c in self._columns]
        self.check()

    def _show_detail(self, r: int) -> None:
        if self._report is None or not 0 <= r < len(self._report.rows):
            return
        row = self._report.rows[r]
        language = current_language()

        def t(text: str) -> str:
            return translate_design(text, language)

        lines = [f"<b>{row.label}</b>: {row.column}, {row.steel}"]
        if row.check is not None:
            lines.append(f"{tr('Load set')}: {t(row.load_set)}, x/L = {format_number(row.station)}")
            lines.append(
                _table(
                    f"<td>{t(check.name)}</td><td>{t(check.equation)}</td>"
                    f"<td>{format_number(check.demand)}</td><td>{format_number(check.capacity)}</td>"
                    f"<td><b>{format_number(check.ratio)}</b></td>"
                    for check in row.check.checks
                )
            )
        lines += [_requirement(q, language) for q in (*row.requirements, *row.seismic) if not q.met]
        lines += [t(note) for note in row.notes]
        lines += [t(note) for note in self._report.notes]
        self.detail.setHtml("<br>".join(lines))

    def run_proposal(self) -> None:
        """Look for the lightest steel of every section some member uses."""
        settings = self.settings()
        used = {row.column for row in (self._report.rows if self._report else [])}
        self._proposals = [
            propose_steel(
                self._project, self._results, settings, name, largest=self.largest.value()
            )
            for name in sorted(used)
        ]
        language = current_language()
        lines: list[str] = []
        for found in self._proposals:
            text = f"<b>{found.column}</b>: {found.current}"
            if found.proposed is not None:
                text += (
                    f" → <b>{steel_text(found.proposed)}</b>, {tr('ratio')} "
                    f"{format_number(found.ratio)}, {tr('steel')} "
                    f"{rounded('{:+.0f} %', 100.0 * (found.weight - 1.0))}"
                )
            lines.append(text)
            lines.append(translate_design(found.note, language))
        self.detail.setHtml("<br>".join(lines))
        self.use_proposal.setEnabled(any(self._changes(p) for p in self._proposals))

    def _changes(self, found: SteelProposal) -> bool:
        return found.proposed is not None and found.proposed not in self._columns

    def apply_proposal(self) -> None:
        """Put the proposed steel in the sections and check them again."""
        proposed = {p.column: p.proposed for p in self._proposals if p.proposed is not None}
        self._columns = [proposed.get(c.name, c) for c in self._columns]
        self.use_proposal.setEnabled(False)
        self._fill_list(self.list.currentRow())
        self.check()


def _table(rows: Iterable[str]) -> str:
    return "<table cellspacing='4'>" + "".join(f"<tr>{row}</tr>" for row in rows) + "</table>"


def _requirement(item: Any, language: str) -> str:
    mark = "OK" if item.met else "<b>NG</b>"
    return f"{translate_design(item.name, language)}: {item.text} — {mark}"


def _first_line(exc: ValueError) -> str:
    """What went wrong, without pydantic's own frame around it."""
    errors = getattr(exc, "errors", None)
    if errors is None:
        return str(exc)
    first = errors()[0]
    where = ".".join(str(p) for p in first["loc"])
    message = str(first["msg"]).removeprefix("Value error, ")
    return f"{where}: {message}" if where else message


__all__ = ["CompositeColumnsDialog"]
