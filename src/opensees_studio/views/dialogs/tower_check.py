"""Design → Tower Members (TIA-222-H): chapter 4 ratios of a lattice tower's members."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core import Project
from opensees_studio.core.labels import label_of
from opensees_studio.core.number_format import format_number
from opensees_studio.core.towers.check import TowerCheckReport
from opensees_studio.services.tower_check import tower_check
from opensees_studio.views.i18n import tr

_HEADERS = (
    "Member",
    "Role",
    "Section",
    "L",
    "KL/r",
    "Limit",
    "Pu (compression)",
    "φPn",
    "Tu (tension)",
    "φTn",
    "Ratio",
    "Combination",
)

_ROLES = {"leg": "Leg", "diagonal": "Diagonal", "horizontal": "Horizontal"}

_FAIL = QColor("#f8d7da")


class TowerCheckDialog(QDialog):
    """Checks the tower's members over the results in memory and lists the ratios."""

    def __init__(
        self, project: Project, case_results: Mapping[int, Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Tower Members (TIA-222-H)"))
        self.resize(980, 560)
        self._project = project
        self._results = case_results
        self._report: TowerCheckReport | None = None
        self.select_failing_requested = False

        layout = QVBoxLayout(self)
        intro = QLabel(
            tr(
                "Axial check of the legs, diagonals and horizontals of the tower's groups "
                "(TIA-222-H chapter 4) over every load combination with results."
            )
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.multi_bolt = QCheckBox(tr("Brace ends with two or more bolts"))
        self.multi_bolt.toggled.connect(self._check)
        layout.addWidget(self.multi_bolt)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, len(_HEADERS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in _HEADERS])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(False)
        layout.addWidget(self.table, 1)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        layout.addWidget(self.notes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.select_failing = QPushButton(tr("Select Failing Members"))
        buttons.addButton(self.select_failing, QDialogButtonBox.ButtonRole.ActionRole)
        self.select_failing.clicked.connect(self._on_select_failing)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._check()

    def report(self) -> TowerCheckReport | None:
        return self._report

    def failing_elements(self) -> set[int]:
        return {m.element_id for m in self._report.failing} if self._report else set()

    def _on_select_failing(self) -> None:
        self.select_failing_requested = True
        self.accept()

    def _check(self) -> None:
        report = tower_check(self._project, self._results, multi_bolt=self.multi_bolt.isChecked())
        self._report = report
        self.summary.setText(
            tr("{n} members checked, {failing} failing, largest ratio {ratio}.").format(
                n=len(report.members),
                failing=len(report.failing),
                ratio=format_number(report.max_ratio),
            )
        )
        self.notes.setText("\n".join(tr(n) for n in report.notes))
        self.select_failing.setEnabled(bool(report.failing))
        rows = sorted(report.members, key=lambda m: -m.ratio)
        self.table.setRowCount(len(rows))
        for r, m in enumerate(rows):
            values = (
                label_of(self._project, "element", m.element_id),
                tr(_ROLES.get(m.role, m.role)),
                m.section,
                format_number(m.length),
                format_number(m.klr),
                format_number(m.limit),
                format_number(m.compression),
                format_number(m.compression_strength),
                format_number(m.tension),
                format_number(m.tension_strength),
                format_number(m.ratio),
                m.governing,
            )
            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                if c >= 3 and c <= 10:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if not m.ok:
                    item.setBackground(_FAIL)
                    if (c == 4 and m.slender) or (c == 10 and m.ratio > 1.0):
                        item.setToolTip(tr("Over the limit"))
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
