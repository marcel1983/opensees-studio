"""Assign → Frame → Concrete Hinges: the hinges of ACI 369.1-22 put in the model.

The gravity case gives each column's axial force and each beam's gravity shear; the
table shows the curve of every end before anything changes. OK swaps the members for
``beamWithHinges``; Remove Hinges takes the generated ones out.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtWidgets import (
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core import Project
from opensees_studio.core.combinations import guess_load_role
from opensees_studio.core.design.nsp_model import NspSettings
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.services import hinge_model
from opensees_studio.services.results import PushoverResults, StaticResults
from opensees_studio.views.dialogs.concrete_hinge_choices import ConcreteHingeChoices
from opensees_studio.views.dialogs.target_displacement import table_model
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import tr
from opensees_studio.views.screen_fit import FittedDialog, MessageArea


class ConcreteHingeModelDialog(FittedDialog):
    """Generate (or remove) the hinges of the concrete beams and columns."""

    def __init__(
        self,
        project: Project,
        results: Mapping[int, Any],
        selected: set[int],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._project = project
        self._results = results
        self.plan: hinge_model.HingePlan | None = None
        self.removing = False
        self.setWindowTitle("Concrete Hinges (ACI 369.1-22)")
        self.setProperty(TOPIC_PROPERTY, "assign.concrete_hinges")
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Each concrete beam and column gets a hinge at both ends, with the strength and "
            "the rotations a, b and c of its table and the effective stiffness of the code."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.gravity = QComboBox()
        for case in project.analyses:
            found = results.get(case.id)
            if isinstance(found, (StaticResults, PushoverResults)) and found.element_forces:
                self.gravity.addItem(case.name, case.id)
        self.gravity.setCurrentIndex(self._likely_gravity())
        form.addRow("Gravity load (case with results):", self.gravity)
        self.scope = QComboBox()
        self.scope.addItem(tr("All the concrete beams and columns"), None)
        if selected:
            text = tr("The {n} selected element(s)").format(n=len(selected))
            self.scope.addItem(text, sorted(selected))
            self.scope.setCurrentIndex(1)
        form.addRow("Members:", self.scope)
        self.hardening = FloatField()
        self.hardening.setRange(1.0, 2.0)
        self.hardening.setValue(hinge_model.HARDENING)
        form.addRow("Peak over yield moment, Mc / My:", self.hardening)
        layout.addLayout(form)
        stored = (project.design.nsp if project.design is not None else None) or NspSettings()
        self._nsp = stored
        self.choices = ConcreteHingeChoices(project, stored.concrete_hinges)
        layout.addWidget(self.choices)
        preview = QPushButton("&Preview")
        preview.clicked.connect(self.preview)
        layout.addWidget(preview)
        self.message = MessageArea()
        layout.addWidget(self.message)
        self.table = QTableView()
        layout.addWidget(self.table, 1)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.remove = QPushButton("&Remove Hinges")
        self.remove.setEnabled(bool(hinge_model.hinged_ids(project)))
        self.remove.clicked.connect(self.take_out)
        self.buttons.addButton(self.remove, QDialogButtonBox.ButtonRole.ActionRole)
        self.buttons.accepted.connect(self._put)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.preview()

    def _likely_gravity(self) -> int:
        """The first dead load, else the first pushover (it starts from gravity), else the first."""
        cases = {c.id: c for c in self._project.analyses}
        listed = [cases[self.gravity.itemData(k)] for k in range(self.gravity.count())]
        for index, case in enumerate(listed):
            if case.type == "Static" and guess_load_role(case.name or "") == "D":
                return index
        for index, case in enumerate(listed):
            if case.type == "Pushover":
                return index
        return 0 if listed else -1

    def design(self) -> DesignSettings:
        """The design settings with the answers on screen."""
        nsp = self._nsp.model_copy(update={"concrete_hinges": self.choices.settings()})
        return (self._project.design or DesignSettings()).model_copy(update={"nsp": nsp})

    def preview(self) -> hinge_model.HingePlan | None:
        """The plan with the choices on screen; None with the reason shown."""
        self.plan = None
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(False)
        found = self._results.get(self.gravity.currentData())
        if found is None:
            self.message.show_message(
                tr("Run the gravity case first: the hinges need the axial forces."), "error"
            )
            return None
        # The first step of a pushover is its gravity load; a static case, its last one.
        last = isinstance(found, StaticResults)
        forces = {k: v[-1:] if last else v[:1] for k, v in found.element_forces.items()}
        try:
            plan = hinge_model.plan_hinges(
                self._project,
                forces,
                self.choices.settings(),
                element_ids=self.scope.currentData(),
                hardening=self.hardening.value(),
            )
        except ValueError as exc:
            self.message.show_message(str(exc), "error")
            return None
        self.table.setModel(table_model(hinge_model.HEADERS, hinge_model.hinge_table(plan)))
        if not plan.changed:
            self.message.show_message(tr("No concrete beam or column to give hinges to."), "error")
            return None
        text = tr("{n} member(s) get hinges, {m} keep their element").format(
            n=plan.changed, m=len(plan.skipped)
        )
        self.message.show_message(text, "warning" if plan.skipped else "info")
        self.plan = plan
        ok.setEnabled(True)
        return plan

    def _put(self) -> None:
        if self.preview() is not None:
            self.accept()

    def take_out(self) -> None:
        """Remove the generated hinges of the members in the scope."""
        plan = hinge_model.remove_hinges(self._project, self.scope.currentData())
        if not plan.changed:
            self.message.show_message(tr("Those members have no generated hinges."), "warning")
            return
        self.plan, self.removing = plan, True
        self.accept()
