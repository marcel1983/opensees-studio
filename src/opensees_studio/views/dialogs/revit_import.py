"""Import a Revit model: what the add-in's file holds, and what to take from it."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.core.revit_exchange import RevitExchange
from opensees_studio.core.units import UnitSystem, unit_system_label
from opensees_studio.services.revit_import import MESH_METRES, RevitImportOptions
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import tr
from opensees_studio.views.screen_fit import FittedDialog


class RevitImportDialog(FittedDialog):
    """Choose the units, the shells and the loads of a Revit import."""

    def __init__(
        self, exchange: RevitExchange, file_name: str, *, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Import Revit Model"))
        self.setProperty(TOPIC_PROPERTY, "file.import_revit")
        layout = QVBoxLayout(self)
        loads = len(exchange.point_loads) + len(exchange.line_loads) + len(exchange.area_loads)
        summary = QLabel(
            tr(
                "<b>{file}</b> ({source}): {members} members, {panels} floors and walls, "
                "{supports} supports, {loads} loads in {cases} load cases."
            ).format(
                file=exchange.source.document or file_name,
                source=exchange.source.application or "Revit",
                members=len(exchange.members),
                panels=len(exchange.panels),
                supports=len(exchange.supports),
                loads=loads,
                cases=len(exchange.load_cases),
            )
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)

        form = QFormLayout()
        self._units = QComboBox()
        for system in UnitSystem:
            self._units.addItem(unit_system_label(system), system)
        self._units.setCurrentIndex(list(UnitSystem).index(RevitImportOptions().units))
        form.addRow("Project units:", self._units)
        self._panels = QCheckBox("Import floors and walls as shells")
        self._panels.setChecked(True)
        form.addRow(self._panels)
        self._mesh = FloatField()
        self._mesh.setRange(0.05, 100.0)
        self._mesh.setValue(MESH_METRES)
        self._mesh.setToolTip("Largest side of a shell, in metres whatever the project units.")
        form.addRow("Shell size [m]:", self._mesh)
        self._loads = QCheckBox("Import load cases and combinations")
        self._loads.setChecked(True)
        form.addRow(self._loads)
        self._weight = QCheckBox("Add the self weight to the first dead load case")
        self._weight.setChecked(True)
        self._weight.setToolTip(
            "Revit's load cases hold only the loads that were drawn, not the weight of the members."
        )
        form.addRow(self._weight)
        layout.addLayout(form)

        self._panels.toggled.connect(self._mesh.setEnabled)
        self._loads.toggled.connect(self._weight.setEnabled)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Import")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def options(self) -> RevitImportOptions:
        """What to import, as chosen."""
        return RevitImportOptions(
            # Qt hands a str-enum back as its text.
            units=UnitSystem(self._units.currentData()),
            include_panels=self._panels.isChecked(),
            include_loads=self._loads.isChecked(),
            self_weight=self._weight.isChecked(),
            mesh_size=self._mesh.value(),
        )
