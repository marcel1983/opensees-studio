"""Design → Composite Plate Walls (AISC 360-22 Chapter I, AISC 341-22 H7 and H8).

The strengths are in :mod:`core.design.composite_wall`; the analysis sections, the check
over the results in memory and the mechanism of two coupled walls are in
:mod:`services.composite_walls`. The dialog edits ``DesignSettings.composite_walls``: walls
and coupling beams on the left, the fields of the one picked and what they give on the
right, the check of every member in the second tab and the pairs of walls in the third.
OK hands the settings and the analysis sections to add or update back; the controller
stores them in one undo step.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt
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
    QScrollArea,
    QTableWidget,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.aisc import load_shapes
from opensees_studio.core.design.composite_wall import (
    BeamSection,
    WallCheck,
    WallSection,
    available_moment,
    compression,
    requirements,
    shear_strength,
    tension,
)
from opensees_studio.core.design.composite_wall_model import (
    CompositeWall,
    CompositeWallSettings,
    FilledCouplingBeam,
)
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.core.number_format import format_number, shown_number
from opensees_studio.core.sections import ElasticSection
from opensees_studio.core.units import labels_for
from opensees_studio.services.composite_walls import (
    BeamRow,
    Item,
    PlateProposal,
    SystemRow,
    WallReport,
    WallRow,
    analysis_section,
    composite_wall_check,
    default_item,
    item_text,
    propose_plates,
    same_section,
    section_of,
)
from opensees_studio.services.design_i18n import translate_design
from opensees_studio.views.dialogs.composite_columns import _first_line, _requirement, _table
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import current_language, tr
from opensees_studio.views.screen_fit import FittedDialog
from opensees_studio.views.stored_values import edited
from opensees_studio.views.table_copy import table_item

_FAIL = QColor("#f8d7da")
_ADD = (
    ("planar", "Add Straight Wall"),
    ("C", "Add C, I or L Wall"),
    ("beam", "Add Coupling Beam"),
)
_SHAPES = (
    ("planar", "Straight"),
    ("C", "C: flanges at both ends, to one side"),
    ("I", "I: flanges at both ends, centred"),
    ("L", "L: one flange, at the start"),
)
_ENDS = (
    ("closure", "Closure plates"),
    ("half_round", "Half-round ends"),
    ("round", "Round tubes"),
)
_SYSTEMS = (
    ("none", "None: AISC 360 only"),
    ("uncoupled", "Uncoupled walls (H7)"),
    ("coupled", "Coupled walls (H8)"),
)
_MEMBER_HEADERS = (
    "Member",
    "Section",
    "Kind",
    "Load set",
    "Axial force ratio",
    "Flexure ratio",
    "Shear ratio",
    "Ratio",
    "Status",
)
_PAIR_HEADERS = (
    "Walls",
    "Coupling beams",
    "Load set",
    "γ1",
    "Pw",
    "Moment of the walls",
    "Ratio, wall in tension",
    "Ratio, wall in compression",
    "Status",
)
#: Field name → (label, "length" or "stress"), in the order of the form.
_WALL_FIELDS = (
    ("length", "Length Lw", "length"),
    ("thickness", "Total thickness tsc", "length"),
    ("plate", "Plate thickness", "length"),
    ("end_plate", "Thickness of the ends", "length"),
    ("flange", "Length of the flange walls", "length"),
    ("flange_thickness", "Total thickness of the flange walls", "length"),
    ("end_diameter", "Diameter of the tubes", "length"),
    ("height", "Height hw", "length"),
)
_TIE_FIELDS = (
    ("diameter", "Tie diameter", "length"),
    ("fy", "Fy of the ties", "stress"),
    ("vertical", "Vertical spacing", "length"),
    ("horizontal", "Horizontal spacing", "length"),
    ("base_vertical", "Vertical spacing at the base", "length"),
    ("base_horizontal", "Horizontal spacing at the base", "length"),
)
_BEAM_FIELDS = (
    ("h", "Depth", "length"),
    ("b", "Width", "length"),
    ("tf", "Flange thickness", "length"),
    ("tw", "Web thickness", "length"),
    ("clear_span", "Clear span Lcb", "length"),
)
_COMMON_FIELDS = (("fy", "Fy", "stress"), ("fc", "f'c", "stress"), ("wc", "wc", "weight"))
_TIPS = {
    "flange_thickness": "0 = the same as the wall.",
    "height": "0 = the height of the wall in the model.",
    "base_vertical": "Where the wall yields; 0 = the same as above.",
    "base_horizontal": "Where the wall yields; 0 = the same as above.",
    "clear_span": "0 = the length of the member less its end offsets.",
    "wc": "Unit weight of the concrete.",
}


class CompositeWallsDialog(FittedDialog):
    """Define composite plate walls and coupling beams, and check them."""

    def __init__(
        self, project: Any, case_results: Mapping[int, Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Composite Plate Walls (AISC 360-22, AISC 341-22)"))
        self.setProperty(TOPIC_PROPERTY, "design.composite_walls")
        self.resize(1120, 720)
        self._project = project
        self._results = case_results
        self._design: DesignSettings = project.design or DesignSettings()
        stored = self._design.composite_walls or CompositeWallSettings()
        self._items: list[Item] = [*stored.walls, *stored.beams]
        self._labels = labels_for(project.meta.units)
        self._report: WallReport | None = None
        self._proposals: list[PlateProposal] = []
        self._error = ""
        self.select_failing_requested = False

        root = QVBoxLayout(self)
        intro = QLabel(
            tr(
                "Two steel plates joined by ties with concrete between them, and the filled beams "
                "that couple two walls. Model each wall as one line of members at its centroid; a "
                "member whose section has one of these names is checked here."
            )
        )
        intro.setWordWrap(True)
        root.addWidget(intro)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_sections()
        self._build_members()
        self._build_pairs()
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
        if self._items and self._results:
            self.check()

    # ── sections ────────────────────────────────────────────────────
    def _build_sections(self) -> None:
        page = QWidget()
        row = QHBoxLayout(page)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._load)
        left.addWidget(self.list, 1)
        for kind, text in _ADD:
            button = QPushButton(tr(text))
            button.clicked.connect(lambda _checked=False, k=kind: self.add_item(k))
            left.addWidget(button)
        self.remove = QPushButton(tr("Remove Section"))
        self.remove.clicked.connect(self.remove_current)
        left.addWidget(self.remove)
        row.addLayout(left, 1)

        self.form = QScrollArea()
        self.form.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.addWidget(self._common_group())
        layout.addWidget(self._wall_group())
        layout.addWidget(self._ties_group())
        layout.addWidget(self._beam_group())
        layout.addStretch(1)
        self.form.setWidget(inner)
        self.form.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.form.setMinimumWidth(inner.minimumSizeHint().width() + 24)
        row.addWidget(self.form, 2)

        right = QVBoxLayout()
        self.preview = QTextBrowser()
        right.addWidget(self.preview, 1)
        self.update_sections = QCheckBox(tr("Add or update their analysis sections"))
        self.update_sections.setToolTip(
            tr(
                "OK gives each wall and beam a frame section with its effective stiffness (I1.5), "
                "shear areas included, and its weight. Assign that section to the members."
            )
        )
        self.update_sections.setChecked(True)
        right.addWidget(self.update_sections)
        row.addLayout(right, 2)
        self.tabs.addTab(page, tr("Sections"))

    def _numbers(
        self, form: QFormLayout, fields: tuple[tuple[str, str, str], ...]
    ) -> dict[str, FloatField]:
        lab = self._labels
        units = {
            "length": lab.length,
            "stress": lab.stress,
            "weight": f"{lab.force}/{lab.length}³",
        }
        out: dict[str, FloatField] = {}
        for name, text, unit in fields:
            field = FloatField()
            field.setRange(0.0, 1e15)
            if name in _TIPS:
                field.setToolTip(tr(_TIPS[name]))
            field.valueChanged.connect(self._changed)
            form.addRow(f"{tr(text)} [{units[unit]}]:", field)
            out[name] = field
        return out

    def _combo(
        self, form: QFormLayout, text: str, options: tuple[tuple[str, str], ...]
    ) -> QComboBox:
        combo = QComboBox()
        for value, label in options:
            combo.addItem(tr(label), value)
        combo.currentIndexChanged.connect(self._changed)
        form.addRow(tr(text), combo)
        return combo

    def _common_group(self) -> QGroupBox:
        box = QGroupBox(tr("Steel and concrete"))
        form = QFormLayout(box)
        self.name = QLineEdit()
        self.name.textEdited.connect(self._changed)
        form.addRow(tr("Name:"), self.name)
        self.common = self._numbers(form, _COMMON_FIELDS)
        return box

    def _wall_group(self) -> QGroupBox:
        self.wall_box = QGroupBox(tr("Wall"))
        self._wall_form = form = QFormLayout(self.wall_box)
        self.shape = self._combo(form, "Shape:", _SHAPES)
        self.ends = self._combo(form, "Ends:", _ENDS)
        self.system = self._combo(form, "Seismic system (AISC 341):", _SYSTEMS)
        self.wall = self._numbers(form, _WALL_FIELDS)
        return self.wall_box

    def _ties_group(self) -> QGroupBox:
        self.ties_box = QGroupBox(tr("Ties"))
        self.ties = self._numbers(QFormLayout(self.ties_box), _TIE_FIELDS)
        return self.ties_box

    def _beam_group(self) -> QGroupBox:
        self.beam_box = QGroupBox(tr("Coupling beam"))
        self.beam = self._numbers(QFormLayout(self.beam_box), _BEAM_FIELDS)
        return self.beam_box

    def _fields(self) -> tuple[QWidget, ...]:
        numbers = (*self.common.values(), *self.wall.values(), *self.ties.values())
        return (
            self.name, self.shape, self.ends, self.system, *numbers, *self.beam.values()
        )  # fmt: skip

    def _fill_list(self, current: int) -> None:
        with QSignalBlocker(self.list):
            self.list.clear()
            self.list.addItems([i.name for i in self._items])
            self.list.setCurrentRow(min(current, len(self._items) - 1))
        self._load(self.list.currentRow())

    def add_item(self, kind: str) -> None:
        """Add a wall (``planar``, ``C``, ``I``, ``L``) or a ``beam`` with common sizes."""
        if self._error:
            return
        prefix = "CB" if kind == "beam" else "CPW"
        taken = {i.name.upper() for i in self._items}
        number = next(k for k in range(1, len(taken) + 2) if f"{prefix}{k}" not in taken)
        item = default_item(f"{prefix}{number}", kind, self._project.meta.units)
        self._items.append(item)
        self._fill_list(len(self._items) - 1)

    def remove_current(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._items):
            del self._items[row]
            self._error = ""
            self._fill_list(max(row - 1, 0))

    def _load(self, row: int) -> None:
        """Show the section of ``row`` in the form."""
        there = 0 <= row < len(self._items)
        self.form.setVisible(there)
        self.remove.setEnabled(there)
        self._error = ""
        if not there:
            self.preview.setHtml(tr("Add a wall to start."))
            self._validate()
            return
        item = self._items[row]
        blockers = [QSignalBlocker(w) for w in self._fields()]
        self.name.setText(item.name)
        for name, field in self.common.items():
            field.setValue(getattr(item, name))
        if isinstance(item, CompositeWall):
            for combo, value in (
                (self.shape, item.shape),
                (self.ends, item.ends),
                (self.system, item.system),
            ):
                combo.setCurrentIndex(combo.findData(value))
            for name, field in self.wall.items():
                field.setValue(getattr(item, name))
            for name, field in self.ties.items():
                field.setValue(getattr(item.ties, name))
        else:
            for name, field in self.beam.items():
                field.setValue(getattr(item, name))
        del blockers
        self._show_rows(item)
        self._show_preview()

    def _show_rows(self, item: Item) -> None:
        wall = isinstance(item, CompositeWall)
        self.wall_box.setVisible(wall)
        self.ties_box.setVisible(wall)
        self.beam_box.setVisible(not wall)
        if wall:
            flanged = self.shape.currentData() != "planar"
            for name in ("flange", "flange_thickness"):
                self._wall_form.setRowVisible(self.wall[name], flanged)
            self._wall_form.setRowVisible(self.ends, not flanged)
            tubes = not flanged and self.ends.currentData() == "round"
            self._wall_form.setRowVisible(self.wall["end_diameter"], tubes)

    def _from_form(self, stored: Item) -> Item:
        shown: dict[str, Any] = {name: field.value() for name, field in self.common.items()}
        shown["name"] = self.name.text().strip()
        if isinstance(stored, FilledCouplingBeam):
            shown.update({name: field.value() for name, field in self.beam.items()})
            return edited(stored, **shown)
        shown.update({name: field.value() for name, field in self.wall.items()})
        shown["shape"] = self.shape.currentData()
        shown["system"] = self.system.currentData()
        flanged = shown["shape"] != "planar"
        shown["ends"] = "closure" if flanged else self.ends.currentData()
        shown["ties"] = edited(
            stored.ties, **{name: field.value() for name, field in self.ties.items()}
        )
        return edited(stored, **shown)

    def _changed(self, *_: object) -> None:
        row = self.list.currentRow()
        if not 0 <= row < len(self._items):
            return
        self._show_rows(self._items[row])
        try:
            item = self._from_form(self._items[row])
        except ValueError as exc:
            self._error = _first_line(exc)
            self.preview.setHtml(f"<b>{tr('Not a possible section')}</b><br>{self._error}")
            self._validate()
            return
        self._error = ""
        self._items[row] = item
        entry = self.list.item(row)
        if entry is not None:
            entry.setText(item.name)
        self._show_preview()

    def _show_preview(self) -> None:
        item = self._items[self.list.currentRow()]
        language = current_language()
        lab, method = self._labels, self._design.method
        section = section_of(item, self._project.meta.units)
        moment = f"{lab.force}·{lab.length}"
        area, rigidity = f"{lab.length}²", f"{lab.force}·{lab.length}²"
        rows: list[tuple[str, float, str]] = [
            ("As", section.As, area),
            ("Ac", section.Ac, area),
            ("(EI)eff", section.rigidity(True), rigidity),
            ("(EA)eff", section.axial_rigidity, lab.force),
        ]
        checks = []
        if isinstance(section, WallSection):
            rows.append(("(GA)eff", section.shear_rigidity(True), lab.force))
            names = (
                ("φPn, Lc = 0", "φTn", "φMn +", "φMn -", "φVn")
                if method == "LRFD"
                else ("Pn/Ω, Lc = 0", "Tn/Ω", "Mn/Ω +", "Mn/Ω -", "Vn/Ω")
            )
            shear = shear_strength(*section.shear_areas(True), section.steel, section.Ec, method)
            values = (
                (compression(section, method, length=0.0).available, lab.force),
                (tension(section, method).available, lab.force),
                (available_moment(section, 0.0, method, in_plane=True, positive=True), moment),
                (available_moment(section, 0.0, method, in_plane=True, positive=False), moment),
                (shear.available, lab.force),
            )
            rows += [(n, value, unit) for n, (value, unit) in zip(names, values, strict=True)]
            checks = requirements(section)
        elif isinstance(section, BeamSection):
            rows += [
                ("Mp", section.plastic_moment(), moment),
                ("Vn", section.shear_nominal(), lab.force),
            ]
        lines = [f"<b>{item.name}</b>: {translate_design(item_text(item), language)}"]
        lines.append(
            _table(
                f"<td>{name}</td><td align='right'>{format_number(value)}</td><td>{unit}</td>"
                for name, value, unit in rows
            )
        )
        lines += [_requirement(r, language) for r in checks]
        self.preview.setHtml("<br>".join(lines))
        self._validate()

    def _validate(self) -> None:
        names = [i.name.strip().upper() for i in self._items]
        problem = self._error
        twice = next((n for n in names if names.count(n) > 1), None)
        shape = next((n for n in names if n in load_shapes()), None)
        if not problem and twice is not None:
            problem = tr("The name {name} is used twice.").format(name=twice)
        elif not problem and shape is not None:
            problem = tr("{name} is an AISC shape: give the wall another name.").format(name=shape)
        if problem and not self._error:
            self.preview.setHtml(f"<b>{problem}</b>")
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not problem)
        for tab in (1, 2):
            self.tabs.setTabEnabled(tab, not problem)
        self.list.setEnabled(not self._error)

    # ── check ───────────────────────────────────────────────────────
    def _results_table(self, headers: tuple[str, ...]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels([tr(h) for h in headers])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        return table

    def _build_members(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = self._results_table(_MEMBER_HEADERS)
        self.table.currentCellChanged.connect(lambda r, *_: self._show_member(r))
        layout.addWidget(self.table, 1)
        self.detail = QTextBrowser()
        layout.addWidget(self.detail, 1)
        row = QHBoxLayout()
        self.propose = QPushButton(tr("Propose Plates"))
        self.propose.setToolTip(
            tr("The thinnest plates that pass in every member of each section, sizes unchanged.")
        )
        self.propose.clicked.connect(self.run_proposal)
        row.addWidget(self.propose)
        self.use_proposal = QPushButton(tr("Use Proposed Plates"))
        self.use_proposal.setEnabled(False)
        self.use_proposal.clicked.connect(self.apply_proposal)
        row.addWidget(self.use_proposal)
        row.addStretch(1)
        layout.addLayout(row)
        self.tabs.addTab(page, tr("Check"))

    def _build_pairs(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        text = QLabel(
            tr(
                "Each pair of coupled walls at its base, with every coupling beam yielding at both "
                "ends (AISC 341-22 H8.3c)."
            )
        )
        text.setWordWrap(True)
        layout.addWidget(text)
        self.pairs = self._results_table(_PAIR_HEADERS)
        self.pairs.currentCellChanged.connect(lambda r, *_: self._show_pair(r))
        layout.addWidget(self.pairs, 1)
        self.pair_detail = QTextBrowser()
        layout.addWidget(self.pair_detail, 1)
        self.tabs.addTab(page, tr("Coupled Walls"))

    def settings(self) -> DesignSettings:
        """The project's design settings with what the dialog holds."""
        found = edited(
            self._design.composite_walls or CompositeWallSettings(),
            walls=[i for i in self._items if isinstance(i, CompositeWall)],
            beams=[i for i in self._items if isinstance(i, FilledCouplingBeam)],
        )
        empty = found == CompositeWallSettings()
        return self._design.model_copy(update={"composite_walls": None if empty else found})

    def sections(self) -> tuple[list[ElasticSection], list[ElasticSection]]:
        """The analysis sections to add, and those to update, when asked."""
        if not self.update_sections.isChecked():
            return [], []
        units, ndm = self._project.meta.units, self._project.ndm
        by_name = {(s.name or "").strip().upper(): s for s in self._project.sections}
        next_id = self._project.next_section_id()
        new: list[ElasticSection] = []
        changed: list[ElasticSection] = []
        for item in self._items:
            present = by_name.get(item.name.strip().upper())
            section_id = next_id if present is None else present.id
            section = analysis_section(item, section_id=section_id, units=units, ndm=ndm)
            if present is None:
                new.append(section)
                next_id += 1
            elif isinstance(present, ElasticSection) and not same_section(present, section):
                changed.append(section)
        return new, changed

    def report(self) -> WallReport | None:
        return self._report

    def failing_elements(self) -> set[int]:
        if self._report is None:
            return set()
        pairs = {e for r in self._report.failing_systems for e in r.element_ids}
        return {r.element_id for r in self._report.failing} | pairs

    def _on_select_failing(self) -> None:
        self.select_failing_requested = True
        self.accept()

    def _fill(self, table: QTableWidget, rows: list[tuple[str, tuple[str, ...]]]) -> None:
        table.setRowCount(len(rows))
        for r, (status, values) in enumerate(rows):
            for c, text in enumerate((*values, tr(status))):
                item = table_item(text)
                if status == "NG":
                    item.setBackground(_FAIL)
                table.setItem(r, c, item)
        table.resizeColumnsToContents()

    def check(self) -> None:
        """Run the check on what the dialog holds now."""
        self._report = report = composite_wall_check(self._project, self._results, self.settings())
        language = current_language()
        said = (report.summary(), report.system_summary()) if report.rows else ()
        self.summary.setText(" ".join(translate_design(text, language) for text in said))
        self.select_failing.setEnabled(bool(self.failing_elements()))
        self.propose.setEnabled(any(r.check is not None for r in report.rows))
        self._fill(self.table, [(r.status, _member_values(r, language)) for r in report.rows])
        self._fill(self.pairs, [(r.status, _pair_values(r, language)) for r in report.systems])
        notes = "\n".join(translate_design(n, language) for n in report.notes)
        self.detail.setPlainText(notes)
        self.pair_detail.setPlainText("" if report.systems else tr("No pair of coupled walls."))

    def _show_member(self, r: int) -> None:
        if self._report is None or not 0 <= r < len(self._report.rows):
            return
        row = self._report.rows[r]
        language = current_language()
        lab = self._labels
        moment = f"{lab.force}·{lab.length}"
        if isinstance(row, WallRow):
            name, known = row.wall, row.requirements + row.seismic
            lines = _wall_states(row.check, language) if row.check else []
            if row.foundation > 0.0:
                lines.append(
                    f"{tr('Moment for the connection to the foundation')}: "
                    f"{format_number(row.foundation)} {moment}"
                )
        else:
            name, known = row.beam, row.requirements
            lines = []
            if row.check is not None:
                c = row.check
                lines.append(
                    _table(
                        f"<td>{translate_design(what, language)}</td><td>{s.equation}</td>"
                        f"<td>{format_number(demand)}</td><td>{format_number(s.available)}</td>"
                        f"<td><b>{format_number(ratio)}</b></td>"
                        for what, demand, s, ratio in (
                            ("Flexure", row.moment, c.moment, c.moment_ratio),
                            ("Shear", row.shear, c.shear, c.shear_ratio),
                        )
                    )
                )
                lines.append(
                    f"{tr('Connection to the wall (H8.8)')}: Mu = "
                    f"{format_number(c.connection_moment)} {moment}, Vu = "
                    f"{format_number(c.connection_shear)} {lab.force}, 0.030 rad"
                )
        head = [f"<b>{row.label}</b>: {name}, {translate_design(row.kind, language)}"]
        if row.load_set:
            head.append(f"{tr('Load set')}: {translate_design(row.load_set, language)}")
        lines += [_requirement(q, language) for q in known]
        lines += [translate_design(n, language) for n in (*row.notes, *self._report.notes)]
        self.detail.setHtml("<br>".join(head + lines))

    def _show_pair(self, r: int) -> None:
        if self._report is None or not 0 <= r < len(self._report.systems):
            return
        row = self._report.systems[r]
        language = current_language()
        lines = [f"<b>{row.label}</b>"]
        if row.steps:
            lines.append(
                _table(
                    f"<td>{translate_design(p.label, language)}</td>"
                    f"<td>{translate_design(p.formula, language)}</td><td>{p.substitution}</td>"
                    f"<td align='right'><b>{format_number(p.value or 0.0)}</b></td>"
                    for p in row.steps
                )
            )
        for title, check, base in (
            ("Wall in tension", row.tension, row.foundation[0]),
            ("Wall in compression", row.compression, row.foundation[1]),
        ):
            if check is not None:
                lines.append(f"<b>{tr(title)}</b>")
                lines += _wall_states(check, language)
                lines.append(
                    f"{tr('Moment for the connection to the foundation')}: {format_number(base)} "
                    f"{self._labels.force}·{self._labels.length}"
                )
        lines += [_requirement(q, language) for q in row.requirements]
        lines += [translate_design(n, language) for n in row.notes]
        self.pair_detail.setHtml("<br>".join(lines))

    # ── proposal ────────────────────────────────────────────────────
    def run_proposal(self) -> None:
        """Look for the thinnest plates of every section some member uses."""
        rows = self._report.rows if self._report else []
        used = {r.wall if isinstance(r, WallRow) else r.beam for r in rows}
        settings, language = self.settings(), current_language()
        self._proposals = [
            propose_plates(self._project, self._results, settings, name) for name in sorted(used)
        ]
        lines: list[str] = []
        for found in self._proposals:
            text = f"<b>{found.name}</b>: {translate_design(found.current, language)}"
            if found.proposed is None:
                text += f". {tr('No plate passes: change the sizes, the ties or the concrete.')}"
            else:
                item = found.proposed
                t = item.tf if isinstance(item, FilledCouplingBeam) else item.plate
                text += (
                    f" → <b>{tr('plates of')} {format_number(t)} {self._labels.length}</b>, "
                    f"{tr('ratio')} {format_number(found.ratio)}"
                )
            lines.append(text)
        self.detail.setHtml("<br>".join(lines))
        self.use_proposal.setEnabled(
            any(p.proposed is not None and p.proposed not in self._items for p in self._proposals)
        )

    def apply_proposal(self) -> None:
        """Put the proposed plates in the sections and check them again."""
        proposed = {p.name: p.proposed for p in self._proposals if p.proposed is not None}
        self._items = [proposed.get(i.name, i) for i in self._items]
        self.use_proposal.setEnabled(False)
        self._fill_list(self.list.currentRow())
        self.check()


def _wall_states(check: WallCheck, language: str) -> list[str]:
    """The limit states of one wall, as a table."""
    d = check.demand
    rows: list[tuple[str, str, float | None, float | None, float | None]] = [
        ("Axial force", check.axial.equation, d.axial, check.axial.available, check.axial_ratio),
        ("Moment in plane", "I1.2a, I5(c)", d.moment, check.moment, None),
    ]
    if d.moment_across:
        rows.append(("Moment across", "I1.2a, I5(c)", d.moment_across, check.moment_across, None))
    rows.append(("Flexure with axial force", "", None, None, check.flexure_ratio))
    shear = d.shear if abs(d.shear) >= abs(d.shear_across) else d.shear_across
    rows.append(("Shear", check.shear.equation, shear, check.shear.available, check.shear_ratio))

    def number(value: float | None) -> str:
        return "" if value is None else format_number(value)

    return [
        _table(
            f"<td>{translate_design(name, language)}</td><td>{equation}</td>"
            f"<td>{number(demand)}</td><td>{number(capacity)}</td><td><b>{number(ratio)}</b></td>"
            for name, equation, demand, capacity, ratio in rows
        )
    ]


def _member_values(row: WallRow | BeamRow, language: str) -> tuple[str, ...]:
    wall = isinstance(row, WallRow)
    name = row.wall if isinstance(row, WallRow) else row.beam
    ratios: tuple[float, float, float] | None = None
    if row.check is not None:
        ratios = (
            (row.check.axial_ratio, row.check.flexure_ratio, row.check.shear_ratio)
            if isinstance(row.check, WallCheck)
            else (0.0, row.check.moment_ratio, row.check.shear_ratio)
        )
    shown: list[str] = [shown_number(v) for v in ratios] if ratios else ["", "", ""]
    if not wall:
        shown[0] = ""
    return (
        row.label,
        name,
        translate_design(row.kind, language),
        translate_design(row.load_set, language),
        *shown,
        shown_number(row.ratio) if row.check else "",
    )


def _pair_values(row: SystemRow, language: str) -> tuple[str, ...]:
    d = row.demand
    return (
        row.label,
        str(row.beams),
        translate_design(row.load_set, language),
        shown_number(d.amplifier) if d else "",
        shown_number(d.axial) if d else "",
        shown_number(d.moment) if d else "",
        shown_number(row.tension.ratio) if row.tension else "",
        shown_number(row.compression.ratio) if row.compression else "",
    )


__all__ = ["CompositeWallsDialog"]
