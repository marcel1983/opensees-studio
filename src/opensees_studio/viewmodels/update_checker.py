"""Runs :func:`~opensees_studio.services.updates.latest_release` off the GUI thread."""

from __future__ import annotations

import contextlib
import threading

from PySide6.QtCore import QObject, Signal

from opensees_studio.services import updates


class UpdateChecker(QObject):
    """One question at a time; the answer arrives in the GUI thread.

    A daemon thread, not a ``QThread``: closing the program while a slow
    connection is still trying must neither wait for it nor crash.
    """

    found = Signal(object)  # updates.Release: the latest one, newer or not
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running:
            return
        self._thread = threading.Thread(target=self._ask, name="update-check", daemon=True)
        self._thread.start()

    def _ask(self) -> None:
        # RuntimeError: the window was closed and this object is gone with it.
        with contextlib.suppress(RuntimeError):
            try:
                release = updates.latest_release()
            except updates.UpdateCheckError as exc:
                self.failed.emit(str(exc))
            else:
                self.found.emit(release)
