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

from opensees_studio.core import revit_exchange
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
