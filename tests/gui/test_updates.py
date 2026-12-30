"""Help → Check for Updates and the notice at start-up."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from opensees_studio import __version__
from opensees_studio.services import updates
from opensees_studio.services.updates import Release, UpdateCheckError
from opensees_studio.views.controllers import about as about_module
from opensees_studio.views.dialogs.updates import NOTIFY_KEY, UpdatesDialog, notices_enabled
from opensees_studio.views.main_window import MainWindow

pytestmark = pytest.mark.gui

NEWER = Release(
    "9.0.1",
    f"{updates.RELEASES_URL}/tag/v9.0.1",
    "### Added\n\n- **Something** new.",
    f"{updates.RELEASES_URL}/download/v9.0.1/OpenSeesStudio-9.0.1-windows.zip",
)


@pytest.fixture(autouse=True)
def _forget_choices() -> Iterator[None]:
    yield
    for key in (NOTIFY_KEY, about_module.LAST_CHECK_KEY):
        QSettings().remove(key)


@pytest.fixture
def window(qtbot) -> MainWindow:  # type: ignore[no-untyped-def]
    # The windows of the tests before this file are deleted by the first event loop
    # that runs: in the whole suite that took longer than the wait for the answer.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    window = MainWindow()
    qtbot.addWidget(window)
    return window


def _answers(monkeypatch: pytest.MonkeyPatch, answer: Release | Exception) -> list[int]:
    asked: list[int] = []

    def latest() -> Release:
        asked.append(1)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(updates, "latest_release", latest)
    return asked


def test_a_newer_version_is_announced_once_a_day(qtbot, window, monkeypatch) -> None:
    asked = _answers(monkeypatch, NEWER)
    opened: list[str] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    with qtbot.waitSignal(window.about.checker.found):
        window.about.check_at_startup()
    dialog = window.about.dialog
    assert dialog is not None
    assert "9.0.1" in dialog.message.text()
    assert "Something new." in dialog.notes.toPlainText()
    dialog.download_button.click()
    dialog.page_button.click()
    assert opened == [NEWER.download, NEWER.page]

    window.about.check_at_startup()
    assert len(asked) == 1


def test_the_box_turns_the_notice_off_for_good_and_on_again(qtbot, window, monkeypatch) -> None:
    asked = _answers(monkeypatch, NEWER)
    with qtbot.waitSignal(window.about.checker.found):
        window.about.check_at_startup()
    window.about.dialog.mute.click()
    window.about.dialog.close()
    qtbot.waitUntil(lambda: window.about.dialog is None)
    QSettings().remove(about_module.LAST_CHECK_KEY)  # another day
    window.about.check_at_startup()
    assert len(asked) == 1

    with qtbot.waitSignal(window.about.checker.found):
        window.action("help.check_updates").trigger()
    assert window.about.dialog.mute.isChecked()
    window.about.dialog.mute.click()
    assert notices_enabled()


@pytest.mark.parametrize("same", [True, False])
def test_startup_says_nothing_when_there_is_nothing_to_say(
    qtbot, window, monkeypatch, same: bool
) -> None:
    current = Release(__version__, updates.RELEASES_URL)
    _answers(monkeypatch, current if same else UpdateCheckError("offline"))
    checker = window.about.checker
    with qtbot.waitSignal(checker.found if same else checker.failed):
        window.about.check_at_startup()
    assert window.about.dialog is None


def test_the_command_says_it_is_up_to_date_or_why_it_could_not_ask(
    qtbot, window, monkeypatch
) -> None:
    _answers(monkeypatch, Release(__version__, updates.RELEASES_URL))
    with qtbot.waitSignal(window.about.checker.found):
        window.action("help.check_updates").trigger()
    dialog = window.about.dialog
    assert "latest version" in dialog.message.text()
    assert not dialog.download_button.isVisible()

    _answers(monkeypatch, UpdateCheckError("no route to host"))
    qtbot.waitUntil(lambda: not window.about.checker.is_running)
    with qtbot.waitSignal(window.about.checker.failed):
        window.action("help.check_updates").trigger()
    assert "no route to host" in dialog.message.text()
    assert dialog.message.level == "warning"


def test_the_notice_waits_for_an_open_modal_window(qtbot, window, monkeypatch) -> None:
    monkeypatch.setattr(about_module, "RETRY_MS", 10)
    in_front: list[object] = [object()]
    monkeypatch.setattr(
        QApplication, "activeModalWidget", staticmethod(lambda: in_front[0] if in_front else None)
    )
    window.about._notify(NEWER)
    qtbot.wait(50)
    assert window.about.dialog is None
    in_front.clear()
    qtbot.waitUntil(lambda: window.about.dialog is not None)


def test_a_python_install_has_no_download_button(qtbot) -> None:
    dialog = UpdatesDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.show_release(Release("9.0.1", NEWER.page))
    assert dialog.page_button.isVisible()
    assert not dialog.download_button.isVisible()
