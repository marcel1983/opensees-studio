"""Help → Check for Updates, and the notice of a new version at start-up."""

from __future__ import annotations

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from opensees_studio import __version__
from opensees_studio.core.help import TOPIC_PROPERTY
from opensees_studio.services.updates import Release, is_newer
from opensees_studio.views.i18n import tr
from opensees_studio.views.screen_fit import FittedDialog, MessageArea

NOTIFY_KEY = "updates/notify"


def notices_enabled() -> bool:
    """Whether the program asks for a new version when it starts."""
    return str(QSettings().value(NOTIFY_KEY, "true")).lower() != "false"


class UpdatesDialog(FittedDialog):
    """What the check answered, the download, and the switch of the notice."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Check for Updates")
        self.setProperty(TOPIC_PROPERTY, "help.check_updates")
        self._release: Release | None = None
        layout = QVBoxLayout(self)
        self.message = MessageArea()
        layout.addWidget(self.message)
        self.notes_title = QLabel("What is new:")
        layout.addWidget(self.notes_title)
        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        layout.addWidget(self.notes, 1)
        self.mute = QCheckBox("Do not notify me about new versions when the program starts")
        self.mute.setChecked(not notices_enabled())
        self.mute.toggled.connect(
            lambda muted: QSettings().setValue(NOTIFY_KEY, "false" if muted else "true")
        )
        layout.addWidget(self.mute)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.page_button = QPushButton("View on GitHub")
        self.page_button.setAutoDefault(False)
        self.page_button.clicked.connect(self._on_page)
        buttons.addButton(self.page_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.download_button = QPushButton("Download")
        self.download_button.setDefault(True)
        self.download_button.clicked.connect(self._on_download)
        buttons.addButton(self.download_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._show_parts(None)
        self.message.show_message(tr("Looking for the latest version…"))
        self.resize(480, 140)

    def _show_parts(self, release: Release | None) -> None:
        self._release = release
        for part in (self.notes_title, self.notes, self.page_button):
            part.setVisible(release is not None)
        self.download_button.setVisible(release is not None and bool(release.download))

    def show_release(self, release: Release) -> None:
        """The latest version: an offer when it is newer than this one."""
        if not is_newer(release.version, __version__):
            self._show_parts(None)
            self.message.show_message(
                tr("You have the latest version ({current}).").format(current=__version__)
            )
            return
        self._show_parts(release)
        self.message.show_message(
            tr("Version {new} is available. You have {current}.").format(
                new=release.version, current=__version__
            )
        )
        # No HTML: the notes are text from the network.
        self.notes.document().setMarkdown(
            release.notes, QTextDocument.MarkdownFeature.MarkdownNoHTML
        )
        self.resize(680, 520)

    def show_failure(self, reason: str) -> None:
        """No answer: no connection, a proxy, GitHub down."""
        self._show_parts(None)
        self.message.show_message(
            tr("The latest version could not be checked: {reason}").format(reason=reason),
            "warning",
        )

    def _on_page(self) -> None:
        if self._release is not None:
            QDesktopServices.openUrl(QUrl(self._release.page))

    def _on_download(self) -> None:
        if self._release is not None:
            QDesktopServices.openUrl(QUrl(self._release.download))
