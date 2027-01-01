"""The twist in service of beams curved in plan, inside Design → Steel Frame Check."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.analysis import StaticCase
from opensees_studio.core.design.members import design_members
from opensees_studio.core.design.settings import DesignLoadSet, DesignSettings
from opensees_studio.services.memory_tables import Ids
from opensees_studio.services.plan_twist import TwistReport, member_label, service_load_sets
from opensees_studio.services.steel_design import load_set_label
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import tr
from opensees_studio.views.table_copy import enable_full_copy, rounded, table_item

_COLUMNS = [
    "Member",
    "Joint",
    "Twist [°]",
    "Twist of the analysis [°]",
    "Limit [°]",
    "Ratio",
    "Stress / Fy",
    "Status",
    "Load set",
]
_FAIL = QColor("#f8d7da")
_ON_TINT = QColor("#1a1a1a")


def has_plan_curves(project: Any) -> bool:
    """Whether the project has a member curved in plan."""
    return any(
        m.curve is not None and m.curve.in_plan for m in design_members(project, curves=True)
    )


class PlanTwistBox(QGroupBox):
    """The limit, the service load sets and the results of the twist."""

    def __init__(
        self, project: Any, settings: DesignSettings | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__("Twist in service of beams curved in plan", parent)
        self._project = project
        settings = settings or project.design or DesignSettings()
        self._stored = list(settings.curved_twist_sets)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Largest rotation of each beam about its own axis under the service loads "
                "ticked here, with warping. No code sets the limit: it depends on what the "
                "beam carries."
            )
        )
        form = QFormLayout()
        self.limit = FloatField()
        self.limit.setRange(0.01, 90.0)
        self.limit.setValue(settings.curved_twist_limit)
        self.limit.setToolTip(
            "2 degrees is the limit of Example 8.3 of AISC Design Guide 33. Take less under "
            "masonry or glass."
        )
        form.addRow("Limit [°]:", self.limit)
        self.sets = QListWidget()
        self.sets.setMaximumHeight(90)
        self.sets.setToolTip(
            "With none ticked, the twist is checked with the load sets of the strength check, "
            "which is conservative."
        )
        form.addRow("Service loads:", self.sets)
        layout.addLayout(form)
        self._automatic = service_load_sets(project)
        chosen = {(s.source, s.ref_id) for s in self._stored or self._automatic}
        candidates = [
            DesignLoadSet(source="combination", ref_id=c.id) for c in project.combinations
        ] + [
            DesignLoadSet(source="case", ref_id=c.id)
            for c in project.analyses
            if isinstance(c, StaticCase)
        ]
        for load_set in candidates:
            item = QListWidgetItem(load_set_label(project, load_set))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = (load_set.source, load_set.ref_id) in chosen
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, (load_set.source, load_set.ref_id))
            self.sets.addItem(item)
        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setFixedHeight(110)
        self.table.setVisible(False)
        layout.addWidget(self.table)

    def values(self) -> dict[str, Any]:
        """The fields of ``DesignSettings`` this box edits."""
        ticked = []
        for row in range(self.sets.count()):
            item = self.sets.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                source, ref_id = item.data(Qt.ItemDataRole.UserRole)
                ticked.append(DesignLoadSet(source=source, ref_id=ref_id))
        # The automatic choice is stored as such, unless it was picked on purpose before.
        automatic = ticked == self._automatic and not self._stored
        return {
            "curved_twist_limit": self.limit.value(),
            "curved_twist_sets": [] if automatic else ticked,
        }

    def show_report(self, report: TwistReport | None) -> None:
        rows = report.rows if report is not None else []
        ids = Ids(self._project)
        self.table.setRowCount(len(rows))
        self.table.setVisible(bool(rows))
        enable_full_copy(self.table)
        for k, row in enumerate(rows):
            cells = [
                member_label(row, ids.element, tr("{first} to {last}")),
                ids.node(row.node_id),
                rounded("{:.3f}", row.twist),
                rounded("{:.3f}", row.analysis),
                rounded("{}", row.limit),
                rounded("{:.3f}", row.ratio),
                rounded("{:.3f}", row.stress_ratio),
                row.status,
                row.load_set,
            ]
            for column, text in enumerate(cells):
                item = table_item(text)
                if row.status == "NG":
                    item.setBackground(QBrush(_FAIL))
                    item.setForeground(QBrush(_ON_TINT))
                self.table.setItem(k, column, item)
        self.table.resizeColumnsToContents()


__all__ = ["PlanTwistBox", "has_plan_curves"]
