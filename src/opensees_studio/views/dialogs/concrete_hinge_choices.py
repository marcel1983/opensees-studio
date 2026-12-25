"""What the ACI 369.1-22 hinge tables ask that the model does not say.

:class:`ConcreteHingeChoices` holds the answers for the whole project, with a button to
:class:`MemberHingesDialog` for the members that differ. Design → Target Displacement
and Assign → Frame → Concrete Hinges show the same ones.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.design.nsp_model import ConcreteHingeSettings, MemberHinge
from opensees_studio.core.design.settings import ConcreteDesign
from opensees_studio.core.labels import element_label
from opensees_studio.core.number_format import shown_number
from opensees_studio.services.rc_frame_geometry import RcMember, rc_frame
from opensees_studio.views.float_field import FloatField
from opensees_studio.views.i18n import tr
from opensees_studio.views.screen_fit import FittedDialog
from opensees_studio.views.table_copy import table_item

#: Table 4.2.2.2.2a of ACI 369.1-22, what controls the beams.
BEAM_CONDITIONS = (
    ("flexure", "Bars developed and embedded"),
    ("splice", "Inadequate development or splices along the span"),
    ("embedment", "Inadequate embedment into the joint"),
)
#: The same, for one end of one member.
END_CONDITIONS = (
    (None, "As the project"),
    ("flexure", "Developed"),
    ("splice", "Short splice or development"),
    ("embedment", "Short embedment (beams)"),
)
TIES = ((None, "As the project"), (True, "Anchored in the core"), (False, "Not anchored"))
MEMBER_HEADERS = ("Member", "Role", "End i", "End j", "Length provided", "Hooks", "Ties")


def concrete_members(project: Any) -> list[RcMember]:
    """The beams and columns the hinge tables read."""
    concrete = project.design.concrete if project.design is not None else None
    return list(rc_frame(project, concrete or ConcreteDesign()).members.values())


def combo_of(items: tuple[tuple[Any, str], ...], current: Any = None) -> QComboBox:
    """A combo box with the values of ``items`` as data."""
    combo = QComboBox()
    for value, label in items:
        combo.addItem(tr(label), value)
    combo.setCurrentIndex(next((k for k, (v, _) in enumerate(items) if v == current), 0))
    return combo


class MemberHingesDialog(FittedDialog):
    """Splices, embedment, hooks and ties of the members that differ from the project."""

    def __init__(
        self,
        members: list[RcMember],
        stored: list[MemberHinge],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Splices and Anchorage by Member")
        self._members = members
        self._choices = {m.element_id: m for m in stored}
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Select one or more members, say what controls their ends and press Apply to Selected."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.table = QTableWidget(len(members), len(MEMBER_HEADERS))
        self.table.setHorizontalHeaderLabels([tr(h) for h in MEMBER_HEADERS])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for row in range(len(members)):
            self._show(row)
        layout.addWidget(self.table, 1)
        form = QFormLayout()
        self.end_i = combo_of(END_CONDITIONS)
        form.addRow("End i:", self.end_i)
        self.end_j = combo_of(END_CONDITIONS)
        form.addRow("End j:", self.end_j)
        self.known = QCheckBox("Length of the lap or of the embedment:")
        self.length = FloatField()
        self.length.setRange(1e-9, 1e9)
        self.length.setEnabled(False)
        self.known.toggled.connect(self.length.setEnabled)
        form.addRow(self.known, self.length)
        self.hooked = QCheckBox("The bars embedded in the joint have standard hooks")
        form.addRow(self.hooked)
        self.ties = combo_of(TIES)
        form.addRow("Ties:", self.ties)
        layout.addLayout(form)
        apply = QPushButton("&Apply to Selected")
        apply.clicked.connect(self.apply)
        reset = QPushButton("As the &Project")
        reset.clicked.connect(self.reset)
        row_box = QHBoxLayout()
        row_box.addWidget(apply)
        row_box.addWidget(reset)
        row_box.addStretch(1)
        layout.addLayout(row_box)
        self.table.itemSelectionChanged.connect(self._load)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _choice(self, row: int) -> MemberHinge:
        eid = self._members[row].element.id
        return self._choices.get(eid) or MemberHinge(element_id=eid)

    def _show(self, row: int) -> None:
        member, choice = self._members[row], self._choice(row)
        ends, ties = dict(END_CONDITIONS), dict(TIES)
        texts = (
            element_label(member.element),
            tr(member.kind.capitalize()),
            tr(ends[choice.end_i]),
            tr(ends[choice.end_j]),
            shown_number(choice.length) if choice.length is not None else "—",
            tr("Yes") if choice.hooked else "—",
            tr(ties[choice.ties_anchored]),
        )
        for column, text in enumerate(texts):
            item = table_item(text)
            if not choice.is_default:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.table.setItem(row, column, item)

    def rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectionModel().selectedRows()})

    def _load(self) -> None:
        """The first selected member's answers go to the fields."""
        rows = self.rows()
        if not rows:
            return
        choice = self._choice(rows[0])
        self.end_i.setCurrentIndex([v for v, _ in END_CONDITIONS].index(choice.end_i))
        self.end_j.setCurrentIndex([v for v, _ in END_CONDITIONS].index(choice.end_j))
        self.ties.setCurrentIndex([v for v, _ in TIES].index(choice.ties_anchored))
        self.known.setChecked(choice.length is not None)
        if choice.length is not None:
            self.length.setValue(choice.length)
        self.hooked.setChecked(choice.hooked)

    def apply(self) -> None:
        for row in self.rows():
            member = self._members[row]
            ends = [END_CONDITIONS[c.currentIndex()][0] for c in (self.end_i, self.end_j)]
            if member.kind == "column":  # the column tables know no embedment of their own
                ends = ["splice" if e == "embedment" else e for e in ends]
            self._choices[member.element.id] = MemberHinge(
                element_id=member.element.id,
                end_i=ends[0],  # type: ignore[arg-type]
                end_j=ends[1],  # type: ignore[arg-type]
                length=self.length.value() if self.known.isChecked() else None,
                hooked=self.hooked.isChecked(),
                ties_anchored=TIES[self.ties.currentIndex()][0],
            )
            self._show(row)

    def reset(self) -> None:
        for row in self.rows():
            self._choices.pop(self._members[row].element.id, None)
            self._show(row)
        self._load()

    def members(self) -> list[MemberHinge]:
        """The members with an answer of their own, by id; those of deleted members go."""
        known = {m.element.id for m in self._members}
        return [
            choice
            for eid, choice in sorted(self._choices.items())
            if eid in known and not choice.is_default
        ]


class ConcreteHingeChoices(QWidget):
    """The project's answers and the button to those of single members."""

    def __init__(
        self, project: Any, stored: ConcreteHingeSettings, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._project = project
        self._stored = stored
        self._members = list(stored.members)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.beams = combo_of(BEAM_CONDITIONS, stored.beams)
        form.addRow("Beams (Table 4.2.2.2.2a):", self.beams)
        box.addLayout(form)
        self.spliced = QCheckBox("Columns with inadequate development or splices")
        self.spliced.setChecked(stored.columns_spliced)
        self.ties = QCheckBox("Ties anchored in the core (135° hooks)")
        self.ties.setChecked(stored.ties_anchored)
        self.nominal = QCheckBox("Strengths are nominal: × 1.50 concrete, × 1.25 steel")
        self.nominal.setChecked(stored.nominal_strengths)
        ticks = QHBoxLayout()
        for tick in (self.spliced, self.ties, self.nominal):
            ticks.addWidget(tick)
        ticks.addStretch(1)
        box.addLayout(ticks)
        row = QHBoxLayout()
        self.by_member = QPushButton("Splices and Anchorage by &Member…")
        self.by_member.clicked.connect(self.edit_members)
        row.addWidget(self.by_member)
        self.count = QLabel()
        row.addWidget(self.count)
        row.addStretch(1)
        box.addLayout(row)
        self._tell()

    def _tell(self) -> None:
        self.count.setText(
            tr("{n} member(s) with answers of their own").format(n=len(self._members))
        )
        self.count.setVisible(bool(self._members))

    def edit_members(self) -> None:
        dialog = MemberHingesDialog(concrete_members(self._project), self._members, self)
        if dialog.exec() == MemberHingesDialog.DialogCode.Accepted:
            self.set_members(dialog.members())

    def set_members(self, members: list[MemberHinge]) -> None:
        self._members = list(members)
        self._tell()

    def settings(self, **others: bool) -> ConcreteHingeSettings:
        """The answers on screen; ``others`` are the ones another tab asks."""
        return ConcreteHingeSettings.model_validate(
            {
                **self._stored.model_dump(),
                "nominal_strengths": self.nominal.isChecked(),
                "beams": self.beams.currentData(Qt.ItemDataRole.UserRole),
                "columns_spliced": self.spliced.isChecked(),
                "ties_anchored": self.ties.isChecked(),
                "members": self._members,
                **others,
            }
        )
