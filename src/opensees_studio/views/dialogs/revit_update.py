"""Update from Revit: what a new export would change, before it changes anything."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.services.revit_update import RevitUpdate
from opensees_studio.views.i18n import tr
from opensees_studio.views.screen_fit import FittedDialog


class RevitUpdateDialog(FittedDialog):
    """A table of what changes, and the list of what is left as it is here."""

    def __init__(
        self, update: RevitUpdate, file_name: str, warning: str, *, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Update from Revit")
        self.setProperty(TOPIC_PROPERTY, "file.update_revit")
        layout = QVBoxLayout(self)
        head = QLabel(tr("What <b>{file}</b> changes in this project:").format(file=file_name))
        head.setWordWrap(True)
        layout.addWidget(head)
        if warning:
            caution = QLabel(warning)
            caution.setWordWrap(True)
            layout.addWidget(caution)

        rows = [(k, c) for k, c in update.changes.items() if c.added or c.changed or c.removed]
        self.table = QTableWidget(len(rows), 4)
        self.table.setHorizontalHeaderLabels(["", "New", "Changed", "Removed"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for row, (kind, count) in enumerate(rows):
            self.table.setItem(row, 0, QTableWidgetItem(tr(kind)))
            for column, number in enumerate((count.added, count.changed, count.removed), start=1):
                item = QTableWidgetItem(str(number) if number else "")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        layout.addWidget(self.table)

        self.kept = self._list(
            layout, "Changed in Revit and also here: these stay as you have them.", update.kept
        )
        self.notes = self._list(layout, "Notes", update.notes)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Update")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _list(layout: QVBoxLayout, title: str, lines: list[str]) -> QListWidget | None:
        if not lines:
            return None
        label = QLabel(title)
        label.setWordWrap(True)
        layout.addWidget(label)
        view = QListWidget()
        view.setWordWrap(True)
        view.addItems(lines)
        layout.addWidget(view)
        return view
