"""Help → About and Check for Updates: which version this is, and whether there is a newer one."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QObject, QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from opensees_studio import __version__
from opensees_studio.services.updates import Release, is_newer
from opensees_studio.viewmodels.update_checker import UpdateChecker
from opensees_studio.views.app_icon import application_icon
from opensees_studio.views.controllers.shell import Shell
from opensees_studio.views.dialogs.updates import UpdatesDialog, notices_enabled

LAST_CHECK_KEY = "updates/last_check"
RETRY_MS = 5_000


class AboutController(QObject):
    """Owns the check and its window. It needs no project.

    At start-up the check runs at most once a day and says nothing unless there
    is a newer version: no connection is not an error of the user.
    """

    def __init__(self, shell: Shell) -> None:
        super().__init__(shell.window)
        self._shell = shell
        self.dialog: UpdatesDialog | None = None
        self.checker = UpdateChecker(self)
        self.checker.found.connect(self._on_found)
        self.checker.failed.connect(self._on_failed)

    def about(self) -> None:
        """Help → About OpenSees Studio, with the application's icon."""
        box = QMessageBox(self._shell.window)
        box.setWindowTitle("About OpenSees Studio")
        box.setIconPixmap(application_icon().pixmap(96, 96))
        box.setText(
            f"<h3>OpenSees Studio {__version__}</h3>"
            "<p>A modern desktop GUI for OpenSeesPy.</p>"
            "<p>GNU Affero General Public License v3.0 (see LICENSE).</p>"
        )
        box.exec()

    def check_updates(self) -> None:
        """Help → Check for Updates."""
        self._open_dialog()
        self.checker.start()

    def check_at_startup(self) -> None:
        """Called once by ``app.run``, never by a window a test builds."""
        today = date.today().isoformat()
        if notices_enabled() and QSettings().value(LAST_CHECK_KEY, "") != today:
            self.checker.start()

    def _open_dialog(self) -> UpdatesDialog:
        if self.dialog is None:
            self.dialog = UpdatesDialog(self._shell.window)
            self.dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.dialog.destroyed.connect(self._forget)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        return self.dialog

    def _on_found(self, release: Release) -> None:
        QSettings().setValue(LAST_CHECK_KEY, date.today().isoformat())
        if self.dialog is not None:
            self.dialog.show_release(release)
        elif is_newer(release.version, __version__):
            self._shell.log(f"OpenSees Studio {release.version} is available: {release.page}")
            self._notify(release)

    def _notify(self, release: Release) -> None:
        """The notice, once no modal window (a wizard, a question) is in front."""
        if QApplication.activeModalWidget() is not None:
            QTimer.singleShot(RETRY_MS, self, lambda: self._notify(release))
        elif notices_enabled():
            self._open_dialog().show_release(release)

    def _on_failed(self, reason: str) -> None:
        if self.dialog is not None:
            self.dialog.show_failure(reason)

    def _forget(self) -> None:
        self.dialog = None
