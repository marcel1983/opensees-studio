"""docs/api.md says what the docstrings say."""

from __future__ import annotations

from tools import api_docs


def test_the_api_reference_is_up_to_date() -> None:
    assert api_docs.OUTPUT.read_text(encoding="utf-8") == api_docs.document(), (
        "run python tools/api_docs.py --write"
    )
