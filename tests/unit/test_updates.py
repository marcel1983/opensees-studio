"""The latest release, as GitHub answers it."""

from __future__ import annotations

import io
import json
import sys

import pytest

from opensees_studio import __version__
from opensees_studio.services import updates

DOWNLOADS = f"{updates.RELEASES_URL}/download/v9.0.1"


def _answer(**changes: object):  # type: ignore[no-untyped-def]
    payload = {
        "tag_name": "v9.0.1",
        "html_url": f"{updates.RELEASES_URL}/tag/v9.0.1",
        "body": "### Added\n\n- Something.",
        "assets": [
            {"name": name, "browser_download_url": f"{DOWNLOADS}/{name}"}
            for name in (
                "OpenSeesStudio-9.0.1-linux.zip",
                "OpenSeesStudio-9.0.1-windows.zip",
                "OpenSeesStudio-9.0.1-x86_64.AppImage",
                "SHA256SUMS.txt",
            )
        ],
    } | changes
    return lambda _url: io.BytesIO(json.dumps(payload).encode())


def test_versions_compare_as_numbers() -> None:
    assert updates.is_newer("0.0.100", "0.0.99")
    assert updates.is_newer("v0.1", "0.0.99")
    assert not updates.is_newer("0.0.96", "0.0.96")
    assert not updates.is_newer("0.0.95", "0.0.96")
    assert not updates.is_newer("0.1.0", "0.1")
    updates.version_key(__version__)  # the program's own version must be comparable
    with pytest.raises(ValueError, match="nightly"):
        updates.version_key("nightly")


@pytest.mark.parametrize(
    ("platform", "appimage", "ending"),
    [
        ("win32", "", "-windows.zip"),
        ("linux", "", "-linux.zip"),
        ("linux", "/opt/OpenSeesStudio.AppImage", ".AppImage"),
        ("darwin", "", ""),  # this release has no macOS file
    ],
)
def test_the_download_is_the_file_of_this_computer(
    monkeypatch: pytest.MonkeyPatch, platform: str, appimage: str, ending: str
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPIMAGE", appimage)
    release = updates.latest_release(_answer())
    assert release.version == "9.0.1"
    assert release.notes.startswith("### Added")
    assert release.download.endswith(ending)
    assert bool(release.download) == bool(ending)


def test_a_python_install_gets_the_page_only() -> None:
    release = updates.latest_release(_answer())
    assert release.download == ""
    assert release.page.endswith("/tag/v9.0.1")


def test_a_link_to_another_site_is_never_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "bundle_suffix", lambda: ".zip")
    release = updates.latest_release(
        _answer(
            html_url="https://example.com/x",
            assets=[{"name": "a.zip", "browser_download_url": "https://example.com/a.zip"}],
        )
    )
    assert release.page == updates.RELEASES_URL
    assert release.download == ""


def test_every_failure_is_the_same_error() -> None:
    def offline(_url: str) -> io.BytesIO:
        raise OSError("no route to host")

    with pytest.raises(updates.UpdateCheckError, match="no route"):
        updates.latest_release(offline)
    with pytest.raises(updates.UpdateCheckError):
        updates.latest_release(lambda _url: io.BytesIO(b"<html>sign in to this wifi</html>"))
    with pytest.raises(updates.UpdateCheckError):
        updates.latest_release(_answer(tag_name="nightly"))
