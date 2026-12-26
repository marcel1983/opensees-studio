"""What a project remembers of the Revit model it came from.

An update is a comparison of three models: what Revit sent the last time, what it sends
now and what the project has become in between. So the link keeps the last file (packed,
because it is of no use to a reader) and which object of the project each Revit element
became. Everything the user added is what is in neither.

No Qt, no OpenSees.
"""

from __future__ import annotations

import base64
import gzip

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat

from opensees_studio.core.revit_exchange import RevitExchange


class RevitLink(BaseModel):
    """The last exchange with Revit, and the ids its elements have here."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    document: str = ""
    exported_at: str = ""
    include_panels: bool = True
    include_loads: bool = True
    mesh_size: PositiveFloat = Field(description="Largest side of the shells, in metres.")
    exchange: str = Field(repr=False, description="The last file, gzip in base64.")
    materials: dict[str, int] = Field(default_factory=dict)
    sections: dict[str, int] = Field(default_factory=dict)
    members: dict[str, list[int]] = Field(
        default_factory=dict, description="Revit's UniqueId to its frame elements, in no order."
    )
    panels: dict[str, list[int]] = Field(
        default_factory=dict, description="Revit's UniqueId to its shells."
    )
    storeys: dict[str, int] = Field(default_factory=dict)
    patterns: dict[str, int] = Field(default_factory=dict)
    cases: dict[str, int] = Field(default_factory=dict)
    combinations: dict[str, int] = Field(default_factory=dict)

    def last_exchange(self) -> RevitExchange:
        """The file the project was last brought up to."""
        return RevitExchange.model_validate_json(gzip.decompress(base64.b64decode(self.exchange)))

    def follow_pieces(self, replacements: dict[int, list[int]]) -> None:
        """An element divided in pieces is still the same one in Revit."""
        for owned in (self.members, self.panels):
            for key, ids in owned.items():
                if any(i in replacements for i in ids):
                    owned[key] = [piece for i in ids for piece in replacements.get(i, [i])]


def pack_exchange(exchange: RevitExchange) -> str:
    """The text of :attr:`RevitLink.exchange`; the same file always gives the same text."""
    text = exchange.model_dump_json(exclude_none=True)
    return base64.b64encode(gzip.compress(text.encode("utf-8"), mtime=0)).decode("ascii")
