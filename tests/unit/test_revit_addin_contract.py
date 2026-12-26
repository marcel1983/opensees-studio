"""The add-in for Revit writes the names the import reads.

The add-in is C# and runs only inside Revit, so no test runs it. A key misspelt on one
side would go unnoticed, because the reader ignores what it does not know: here the names
in its source are compared with the fields of ``core.revit_exchange``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import BaseModel

from opensees_studio.core import revit_changes, revit_exchange
from opensees_studio.core.revit_changes import CHANGES_SUFFIX, CHANGES_VERSION, RevitChanges
from opensees_studio.core.revit_exchange import EXCHANGE_FORMAT, EXCHANGE_SUFFIX, EXCHANGE_VERSION

ADDIN = Path(__file__).resolve().parents[2] / "integrations" / "revit"
DIAGNOSTIC = {"revit_axes", "revit_rotation"}
"""Written for whoever looks into a wrongly turned section; the import does not read them."""

pytestmark = pytest.mark.skipif(not ADDIN.is_dir(), reason="needs the source repository")


def _source() -> str:
    return "\n".join(
        (ADDIN / name).read_text(encoding="utf-8") for name in ("Extractor.cs", "Sections.cs")
    )


def _written() -> set[str]:
    source = _source()
    return set(re.findall(r'\["(\w+)"\]', source)) | set(
        re.findall(r'Positive\(\w+, "(\w+)"', source)
    )


def _records() -> list[type[BaseModel]]:
    return [
        value
        for name, value in vars(revit_exchange).items()
        if name.startswith("Revit") and isinstance(value, type) and issubclass(value, BaseModel)
    ]


def test_every_name_the_addin_writes_is_read() -> None:
    fields = {field for record in _records() for field in record.model_fields}
    assert _written() - fields == DIAGNOSTIC


def test_every_field_the_import_reads_is_written() -> None:
    fields = {field for record in _records() for field in record.model_fields}
    assert fields - _written() == set()


def test_the_addin_writes_this_format_and_version() -> None:
    source = _source()
    assert f'["format"] = "{EXCHANGE_FORMAT}"' in source
    assert f'["version"] = {EXCHANGE_VERSION},' in source
    assert f"*{EXCHANGE_SUFFIX}" in (ADDIN / "App.cs").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("record", "model", "not_read"),
    [
        ("ChangesFile", RevitChanges, set()),
        ("SectionRecord", revit_changes.ChangedSection, set()),
        # A type is found by its name; the depth is only a check of it.
        ("ShapeRecord", revit_exchange.RevitShape, {"tw", "tf"}),
        ("SectionChangeRecord", revit_changes.SectionChange, set()),
        ("MemberRecord", revit_exchange.RevitMember, {"id"}),
        ("ReleasesRecord", revit_exchange.RevitReleases, set()),
    ],
)
def test_the_addin_reads_the_file_of_changes(
    record: str, model: type[BaseModel], not_read: set[str]
) -> None:
    source = (ADDIN / "Changes.cs").read_text(encoding="utf-8")
    body = source.split(f"class {record}\n")[1].split("[DataContract]")[0]
    names = set(re.findall(r'DataMember\(Name = "(\w+)"\)', body))
    assert set(model.model_fields) - names == not_read
    assert names <= set(model.model_fields)


def test_the_addin_reads_this_format_and_version_of_changes() -> None:
    source = (ADDIN / "Changes.cs").read_text(encoding="utf-8")
    assert f'Format = "{RevitChanges().format}"' in source
    assert f"Version = {CHANGES_VERSION};" in source
    assert f"*{CHANGES_SUFFIX}" in (ADDIN / "BringCommand.cs").read_text(encoding="utf-8")
