"""How the user arranged the ribbon: its display mode, the Quick Access bar and
the groups they hid.

The choice belongs to the user, not to the project: it lives in ``QSettings``
under :data:`SETTINGS_KEY` as JSON, and **Restore Default Ribbon** writes
:data:`DEFAULT` back. A stored value that cannot be read (an older format, a
hand edit) is the default, never an error at start-up.

An entry of the Quick Access bar is a ``RIBBON_LAYOUT`` entry without its
``*`` (``"_act_save"``, ``"menu:File/Import"``); a hidden group is
``"<tab id>/<group title>"``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace

from PySide6.QtCore import QSettings

SETTINGS_KEY = "ribbon/prefs"

#: The display modes: (key, menu label, icon). ``full`` is the default.
MODES: tuple[tuple[str, str, str], ...] = (
    ("full", "Full: Large Icons and Text", "ribbon_full"),
    ("compact", "Compact: One Row with Text", "ribbon_compact"),
    ("icons", "Icons Only", "ribbon_icons"),
    ("tabs", "Tabs Only", "ribbon_tabs"),
)
MODE_KEYS = tuple(key for key, _label, _icon in MODES)

#: The Quick Access bar of a new installation.
DEFAULT_QUICK = ("_act_save", "_act_undo", "_act_redo", "_act_run")


@dataclass(frozen=True)
class RibbonPrefs:
    mode: str = "full"
    expanded: str = "full"
    """The mode a double click on a tab goes back to from ``tabs``."""
    quick: tuple[str, ...] = DEFAULT_QUICK
    hidden: tuple[str, ...] = field(default_factory=tuple)

    def with_(self, **changes: object) -> RibbonPrefs:
        return replace(self, **changes)  # type: ignore[arg-type]


DEFAULT = RibbonPrefs()


def group_key(tab_id: str, title: str) -> str:
    return f"{tab_id}/{title}"


def from_json(text: str) -> RibbonPrefs:
    """The preferences stored as ``text``; :data:`DEFAULT` when unreadable."""
    try:
        raw = json.loads(text)
        mode = str(raw.get("mode", DEFAULT.mode))
        expanded = str(raw.get("expanded", DEFAULT.expanded))
        quick = tuple(str(k) for k in raw.get("quick", DEFAULT.quick))
        hidden = tuple(str(k) for k in raw.get("hidden", ()))
    except (ValueError, TypeError, AttributeError):
        return DEFAULT
    if mode not in MODE_KEYS:
        mode = DEFAULT.mode
    if expanded not in MODE_KEYS or expanded == "tabs":
        expanded = DEFAULT.expanded
    return RibbonPrefs(mode=mode, expanded=expanded, quick=quick, hidden=hidden)


def to_json(prefs: RibbonPrefs) -> str:
    data = asdict(prefs)
    data["quick"] = list(prefs.quick)
    data["hidden"] = list(prefs.hidden)
    return json.dumps(data)


def load() -> RibbonPrefs:
    value = QSettings().value(SETTINGS_KEY, "")
    return from_json(value) if isinstance(value, str) and value else DEFAULT


def save(prefs: RibbonPrefs) -> None:
    QSettings().setValue(SETTINGS_KEY, to_json(prefs))
