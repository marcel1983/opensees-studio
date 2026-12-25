"""Design → Concrete Deflection and Cracking (ACI 318 24.2, 24.3): settings and a span table.

The window reads the case results the session has and runs nothing itself; the check is
:func:`services.concrete_serviceability.concrete_service_check`. OK keeps the settings with
the project (one undoable command, by the window), and with them the chapter of the report.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.design.ratio_bands import ratio_text
from opensees_studio.core.design.settings import (
    ConcreteDesign,
    ConcreteServiceability,
    DesignSettings,
)
from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.core.labels import element_label
from opensees_studio.core.number_format import format_number, shown_number
from opensees_studio.core.units import labels_for
from opensees_studio.services.concrete_serviceability import (
    BeamService,
    ServiceReport,
    concrete_service_check,
    deflection_scale,
    service_cases,
)
from opensees_studio.services.results import StaticResults
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import tr
from opensees_studio.views.screen_fit import FittedDialog, MessageArea
from opensees_studio.views.table_copy import table_item

#: The immediate and the long-term limits of Table 24.2.2.
DIVISORS = (180.0, 240.0, 360.0, 480.0)


class ConcreteServiceDialog(FittedDialog):
    """Which cases are dead and live, the limits, and Check fills the table."""

    def __init__(
        self, project: Any, results: dict[int, Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._project, self._results = project, results
        self._report: ServiceReport | None = None
        concrete = (project.design or DesignSettings()).concrete or ConcreteDesign()
        stored = concrete.serviceability or ConcreteServiceability()
        self.setWindowTitle(
            tr("Concrete Deflection and Cracking ({code})").format(code=concrete.code)
        )
        self.setProperty(TOPIC_PROPERTY, "design.concrete_service")
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Deflection of every concrete beam span with the cracked stiffness of its bars "
            "(24.2), and the spacing of the bars that controls the cracks (24.3), under the "
            "service loads. The bars are the designed ones, or the section's."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        cases = [
            c
            for c in project.analyses
            if c.id in results and isinstance(results[c.id], StaticResults)
        ]
        dead, live = service_cases(project, results, stored)
        self._cases = QTableWidget(len(cases), 2)
        self._cases.setHorizontalHeaderLabels(["Case", "Service load"])
        self._cases.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._cases.setMinimumHeight(110)
        self._roles: list[tuple[int, QComboBox]] = []
        for row, case in enumerate(cases):
            self._cases.setItem(row, 0, QTableWidgetItem(case.name or f"#{case.id}"))
            combo = QComboBox()
            combo.addItem("—", "")
            combo.addItem(tr("Dead"), "D")
            combo.addItem(tr("Live"), "L")
            combo.setCurrentIndex(1 if case.id in dead else 2 if case.id in live else 0)
            self._cases.setCellWidget(row, 1, combo)
            self._roles.append((case.id, combo))
        layout.addWidget(self._cases)

        form = QFormLayout()
        self._sustained = self._field(stored.sustained_live, 0.0, 1.0)
        self._sustained.setToolTip(
            "Share of the live load that stays on the beam and makes it creep. Storage needs "
            "all of it."
        )
        form.addRow("Sustained share of the live load:", self._sustained)
        self._months = self._field(stored.months, 0.0, 1200.0)
        self._months.setToolTip(
            "Duration of the sustained load, for the factor of 24.2.4.1.3: 2.0 from 60 months on."
        )
        form.addRow("Months under load:", self._months)
        self._live = self._divisor(stored.live_divisor)
        self._live.setToolTip("Table 24.2.2: 360 for floors, 180 for flat roofs.")
        form.addRow("Live load deflection, l /", self._live)
        self._long = self._divisor(stored.long_term_divisor)
        self._long.setToolTip(
            "Table 24.2.2: 480 when large deflections may damage partitions or finishes, 240 "
            "otherwise."
        )
        form.addRow("Long-term deflection, l /", self._long)
        self._two_thirds = QCheckBox("Steel stress fs = (2/3) fy instead of the service moment's")
        self._two_thirds.setChecked(stored.fs_two_thirds)
        form.addRow("Crack control:", self._two_thirds)
        layout.addLayout(form)

        run = QPushButton("Check")
        run.clicked.connect(self.run)
        layout.addWidget(run)
        unit, self._scale = deflection_scale(project.meta.units)
        span = labels_for(project.meta.units).length
        self._table = QTableWidget(0, 9)
        self._table.setHorizontalHeaderLabels(
            [
                tr("Members"),
                tr("Section"),
                tr("Span") + f" [{span}]",
                "Ie / Ig",
                f"Δ L [{unit}]",
                tr("Long-term") + f" [{unit}]",
                tr("Bar spacing") + f" [{unit}]",
                tr("Ratio"),
                tr("Governing check"),
            ]
        )
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.setMinimumHeight(200)
        layout.addWidget(self._table)
        self._message = MessageArea()
        layout.addWidget(self._message)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _field(value: float, low: float, high: float) -> FloatField:
        field = FloatField()
        field.setRange(low, high)
        field.setValue(value)
        return field

    @staticmethod
    def _divisor(value: float) -> QComboBox:
        combo = QComboBox()
        for divisor in sorted({*DIVISORS, value}):
            combo.addItem(format_number(divisor), divisor)
        combo.setCurrentIndex(combo.findData(value))
        return combo

    def service(self) -> ConcreteServiceability:
        """The settings of the dialog; the cases only when they are not those of the names."""
        chosen = {
            role: [cid for cid, combo in self._roles if combo.currentData() == role]
            for role in ("D", "L")
        }
        automatic = service_cases(self._project, self._results, ConcreteServiceability())
        same = (chosen["D"], chosen["L"]) == automatic
        return ConcreteServiceability(
            dead_cases=[] if same else chosen["D"],
            live_cases=[] if same else chosen["L"],
            sustained_live=self._sustained.value(),
            months=self._months.value(),
            live_divisor=self._live.currentData(),
            long_term_divisor=self._long.currentData(),
            fs_two_thirds=self._two_thirds.isChecked(),
        )

    def settings(self) -> DesignSettings:
        base = self._project.design or DesignSettings()
        stored = base.concrete.serviceability if base.concrete is not None else None
        shown = self.service()
        if shown == (stored or ConcreteServiceability()):
            return base  # left as it opened: stored as it was, or still not given
        concrete = (base.concrete or ConcreteDesign()).model_copy(update={"serviceability": shown})
        return base.model_copy(update={"concrete": concrete})

    def report(self) -> ServiceReport | None:
        return self._report

    def _cells(self, span: BeamService) -> tuple[str, ...]:
        def shown(value: float, limit: float) -> str:
            return f"{format_number(value * self._scale)} / {format_number(limit * self._scale)}"

        crack = max(span.cracks, key=lambda c: c.ratio, default=None)
        labels = {e.id: element_label(e) for e in self._project.elements}
        return (
            ", ".join(labels[eid] for eid in span.element_ids),
            span.section,
            shown_number(span.length),
            shown_number(span.ie_total / span.ig),
            shown(span.live, span.live_limit),
            shown(span.long_term, span.long_term_limit),
            shown(crack.spacing, crack.limit) if crack is not None else "—",
            ratio_text(span.ratio),
            tr(span.governing),
        )

    def run(self) -> None:
        self._report = report = concrete_service_check(
            self._project, self._results, self.settings()
        )
        spans = sorted(report.spans, key=lambda s: -s.ratio)
        self._table.setRowCount(len(spans))
        for row, span in enumerate(spans):
            for column, text in enumerate(self._cells(span)):
                item = table_item(text)
                item.setToolTip(" ".join(tr(note) for note in span.notes))
                self._table.setItem(row, column, item)
        level = "error" if report.failing else "info" if spans else "warning"
        notes = [tr(note) for note in report.notes]
        self._message.show_message(" ".join([report.summary(), *notes]), level)
