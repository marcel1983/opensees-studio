"""Rulings of the owner that a merge could undo without a conflict.

The fork this repository takes work from has its own links, bundle id and owners, so
each is read from the files here. Three more have tests of their own: Masonry before
Help (``tests/gui/test_menu_order.py``), full precision in tables
(``test_table_cells_keep_every_digit.py``) and the version numbers (``test_version.py``).
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

from opensees_studio.services import updates

ROOT = Path(__file__).resolve().parents[2]
#: The repository the releases come from, and so every link: the update check's.
REPOSITORY = updates.REPOSITORY
#: The repository this one is a fork of, named in so many words where it is (a fork
#: keeps its own links and mentions the upstream one), or nothing when it is that one.
UPSTREAM = "ogunc/opensees-studio"
#: Notes about the fork itself, which name it on purpose.
ABOUT_THE_FORK = ("CHANGELOG.md", "docs/roadmap.md", "docs/upstreaming-inventory.md", "skills/")


def _texts() -> list[tuple[str, str]]:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    if listed.returncode != 0:
        pytest.skip("not a git checkout")
    out = []
    for name in listed.stdout.split("\0"):
        path = ROOT / name
        shipped = path.suffix in {".md", ".py", ".toml", ".yml", ".json", ".html", ".spec", ".txt"}
        if shipped and not name.startswith((*ABOUT_THE_FORK, "tests/")) and path.is_file():
            out.append((name, path.read_text(encoding="utf-8", errors="replace")))
    return out


def _names_the_upstream(text: str, match: re.Match[str]) -> bool:
    """``[ogunc/opensees-studio](https://github.com/ogunc/opensees-studio)`` or ``Upstream =``."""
    if match.group(1) != UPSTREAM:
        return False
    line_start = text.rfind("\n", 0, match.start()) + 1
    line_end = text.find("\n", match.end())
    line = text[line_start : line_end if line_end >= 0 else len(text)]
    named = f"[{UPSTREAM}](https://github.com/{UPSTREAM})"
    return named in line or line.startswith("Upstream = ")


def test_every_link_to_the_repository_is_to_this_one() -> None:
    """Releases, Discussions, issues and the update check included."""
    link = re.compile(r"github(?:usercontent)?\.com/(?:repos/)?([\w.-]+/opensees-studio)\b")
    found = {
        f"{name}: {match.group(1)}"
        for name, text in _texts()
        for match in link.finditer(text)
        if match.group(1) != REPOSITORY and not _names_the_upstream(text, match)
    }
    assert not found


def test_no_link_to_a_personal_website() -> None:
    site = re.compile(r"https?://[\w.-]+\.(?:github\.io|gitlab\.io|netlify\.app|vercel\.app)\S*")
    found = {f"{name}: {m.group(0)}" for name, text in _texts() for m in site.finditer(text)}
    assert not found


def test_the_macos_bundle_id() -> None:
    spec = (ROOT / "packaging" / "opensees-studio.spec").read_text(encoding="utf-8")
    assert re.findall(r'bundle_identifier="([^"]+)"', spec) == ["io.github.ogunc.opensees-studio"]


def test_the_owner_owns_every_path() -> None:
    lines = (ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8").splitlines()
    rules = [line.split() for line in lines if line.strip() and not line.startswith("#")]
    assert rules[0][0] == "*"
    owner, upstream = (f"@{name.split('/')[0]}" for name in (REPOSITORY, UPSTREAM))
    for _path, *owners in rules:
        assert owner in owners and set(owners) <= {owner, upstream}, _path


#: The two functions of the ACI 318 modules that need a length in feet or inches: the
#: code prints the same coefficient in both editions, so it holds only for that unit.
INCH_POUND = {"aci318_walls.storeys_for_amplification", "aci318_25_walls.amplification"}


def test_the_aci_318_formulas_are_the_si_ones_in_every_unit_system() -> None:
    """No ACI 318 module takes other formulas for a project in kip and inches."""
    design = ROOT / "src" / "opensees_studio" / "core" / "design"
    names = [*design.glob("aci318*.py"), *design.glob("*footing*.py"), *design.glob("rc_*.py")]
    names += [design / f"{n}.py" for n in ("slab", "slab_openings", "mat_foundation", "pile_cap")]
    found = set()
    for path in names:
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(function, ast.FunctionDef):
                units = {n.attr for n in ast.walk(function) if isinstance(n, ast.Attribute)}
                if any(name.startswith("US_") for name in units):
                    found.add(f"{path.stem}.{function.name}")
    assert found == INCH_POUND
