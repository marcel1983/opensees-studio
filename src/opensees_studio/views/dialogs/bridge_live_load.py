"""Design → Bridge Live Load (AASHTO LRFD): HL-93 lanes on the deck, with DC and DW."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.analysis import InfluenceLineCase
from opensees_studio.core.labels import label_of
from opensees_studio.core.number_format import format_number
from opensees_studio.core.units import newtons_per_unit
from opensees_studio.services.bridge_live_load import (
    BridgeLiveLoadError,
    BridgeLiveLoadReport,
    bridge_live_load,
    default_cases,
    roadway_edges,
    stringer_cases,
)
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import tr

_HEADERS = (
    "Member",
    "Group",
    "DC [kN]",
    "DW [kN]",
    "LL+IM max [kN]",
    "LL+IM min [kN]",
    "Lanes",
    "Vehicle",
    "Strength I max [kN]",
    "Strength I min [kN]",
    "Service I max [kN]",
    "Service I min [kN]",
)

_VEHICLES = {"truck": "Truck", "tandem": "Tandem", "dual trucks": "Two trucks"}


class BridgeLiveLoadDialog(QDialog):
    """Axial forces of every member under HL-93 lanes placed across the deck."""

    def __init__(
        self, project: Any, case_results: Mapping[int, Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Bridge Live Load (AASHTO LRFD)"))
        self.resize(1100, 600)
        self._project = project
        self._results = case_results
        self._report: BridgeLiveLoadReport | None = None

        layout = QVBoxLayout(self)
        intro = QLabel(
            tr(
                "HL-93 (AASHTO LRFD 3.6.1.3.1) in design lanes placed across the roadway where "
                "they are worst, on the influence lines of the stringer lines, shared between "
                "them by the lever rule (4.6.2.4); then Strength I and Service I with DC and DW. "
                "Axial force at end i, tension positive."
            )
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.im = FloatField()
        self.im.setRange(0.0, 100.0)
        self.im.setValue(33.0)
        form.addRow(tr("Dynamic load allowance IM [%]:"), self.im)
        self.dual_trucks = QCheckBox(tr("Two trucks at 90 % (negative moment, interior piers)"))
        form.addRow("", self.dual_trucks)
        self.dc_case = QComboBox()
        self.dw_case = QComboBox()
        statics = [c for c in project.analyses if not isinstance(c, InfluenceLineCase)]
        for combo in (self.dc_case, self.dw_case):
            combo.addItem(tr("(none)"), None)
            for case in statics:
                combo.addItem(case.name, case.id)
        dc, dw = default_cases(project)
        self.dc_case.setCurrentIndex(max(0, self.dc_case.findData(dc)))
        self.dw_case.setCurrentIndex(max(0, self.dw_case.findData(dw)))
        form.addRow(tr("DC case:"), self.dc_case)
        form.addRow(tr("DW case:"), self.dw_case)
        self.left = FloatField()
        self.right = FloatField()
        for field in (self.left, self.right):
            field.setRange(-1e9, 1e9)
        offsets = [y for y, _ in stringer_cases(project)]
        if len(offsets) >= 2:
            low, high = roadway_edges(offsets)
            self.left.setValue(low)
            self.right.setValue(high)
        form.addRow(tr("Roadway left edge (Y):"), self.left)
        form.addRow(tr("Roadway right edge (Y):"), self.right)
        layout.addLayout(form)

        self.compute = QPushButton(tr("Compute"))
        self.compute.clicked.connect(self.run)
        layout.addWidget(self.compute, 0, Qt.AlignmentFlag.AlignLeft)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, len(_HEADERS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in _HEADERS])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        layout.addWidget(self.notes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.run()

    def report(self) -> BridgeLiveLoadReport | None:
        return self._report

    def run(self) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._report = bridge_live_load(
                self._project,
                self._results,
                dc_case=self.dc_case.currentData(),
                dw_case=self.dw_case.currentData(),
                im=self.im.value() / 100.0,
                negative_moment=self.dual_trucks.isChecked(),
                roadway=(self.left.value(), self.right.value()),
            )
        except BridgeLiveLoadError as exc:
            self._report = None
            self.summary.setText(tr(str(exc)))
            self.table.setRowCount(0)
            self.notes.setText("")
            return
        finally:
            QApplication.restoreOverrideCursor()
        self._fill(self._report)

    def _fill(self, report: BridgeLiveLoadReport) -> None:
        self.summary.setText(
            tr(
                "{n} members, {lanes} design lanes of {width} on a roadway from {left} to "
                "{right}, {lines} stringer lines."
            ).format(
                n=len(report.members),
                lanes=report.lanes,
                width=format_number(report.lane_width),
                left=format_number(report.roadway[0]),
                right=format_number(report.roadway[1]),
                lines=len(report.offsets),
            )
        )
        self.notes.setText("\n".join(tr(n) for n in report.notes))
        kn = newtons_per_unit(self._project.meta.units) / 1000.0
        self.table.setRowCount(len(report.members))
        for r, m in enumerate(report.members):
            governs = m.vehicle_max if abs(m.ll_max) >= abs(m.ll_min) else m.vehicle_min
            lanes = m.lanes_max if abs(m.ll_max) >= abs(m.ll_min) else m.lanes_min
            values = (
                label_of(self._project, "element", m.element_id),
                m.group,
                *(format_number(v * kn) for v in (m.dc, m.dw, m.ll_max, m.ll_min)),
                str(lanes),
                tr(_VEHICLES.get(governs, governs)),
                *(
                    format_number(v * kn)
                    for v in (m.strength_max, m.strength_min, m.service_max, m.service_min)
                ),
            )
            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                if c >= 2 and c != 7:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()


__all__ = ["BridgeLiveLoadDialog"]
