"""Is there a newer release of the program? Asked of GitHub, nothing is installed.

The only request is an anonymous read of the latest published release: neither
the project nor anything of the user goes with it. GitHub leaves drafts and
pre-releases out of that answer.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, BinaryIO

REPOSITORY = "marcel1983/opensees-studio"
LATEST_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"

_TIMEOUT_S = 10
_MAX_BYTES = 2_000_000


class UpdateCheckError(RuntimeError):
    """The latest version could not be read (no connection, or an answer we do not know)."""


@dataclass(frozen=True)
class Release:
    """A published version."""

    version: str
    """Without the ``v`` of the tag: ``"0.0.97"``."""
    page: str
    notes: str = ""
    """Markdown, as published."""
    download: str = ""
    """The file for this computer; empty when the release has none."""


def version_key(version: str) -> tuple[int, ...]:
    """``"v0.0.97"`` as numbers to compare; ``ValueError`` for anything else."""
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    if match is None:
        raise ValueError(f"Not a release version: {version!r}")
    numbers = [int(part) for part in match[1].split(".")]
    while numbers and numbers[-1] == 0:  # 0.1 and 0.1.0 are the same version
        numbers.pop()
    return tuple(numbers)


def is_newer(version: str, than: str) -> bool:
    """Whether ``version`` was released after ``than``."""
    return version_key(version) > version_key(than)


def bundle_suffix() -> str:
    """How the file of a release for this computer ends; empty for a Python install."""
    if not getattr(sys, "frozen", False):
        return ""
    if sys.platform == "win32":
        return "-windows.zip"
    if sys.platform == "darwin":
        return "-macos.zip"
    return ".AppImage" if os.environ.get("APPIMAGE") else "-linux.zip"


def _open_url(url: str) -> BinaryIO:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    response: BinaryIO = urllib.request.urlopen(request, timeout=_TIMEOUT_S)  # fixed https URL
    return response


def _own_link(url: Any) -> str:
    """``url`` when it is a page or a file of our releases: nothing else is ever opened."""
    return url if isinstance(url, str) and url.startswith(f"{RELEASES_URL}/") else ""


def latest_release(opener: Callable[[str], BinaryIO] = _open_url) -> Release:
    """The latest published release; :class:`UpdateCheckError` when it cannot be read."""
    try:
        with opener(LATEST_URL) as response:
            payload = json.loads(response.read(_MAX_BYTES))
        version = str(payload["tag_name"]).strip().removeprefix("v")
        version_key(version)
        suffix = bundle_suffix()
        files = [
            _own_link(asset.get("browser_download_url"))
            for asset in payload.get("assets") or []
            if suffix and str(asset.get("name", "")).endswith(suffix)
        ]
        return Release(
            version=version,
            page=_own_link(payload.get("html_url")) or RELEASES_URL,
            notes=str(payload.get("body") or ""),
            download=next((link for link in files if link), ""),
        )
    except OSError as exc:  # urllib's URLError, a timeout, a certificate
        raise UpdateCheckError(str(getattr(exc, "reason", "") or exc)) from exc
    except Exception as exc:
        raise UpdateCheckError(f"Unexpected answer: {exc}") from exc
