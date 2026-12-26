"""The file that takes changes back to Revit (``.oschanges``, JSON).

The way back of :mod:`opensees_studio.core.revit_exchange`, with the same conventions:
SI, global axes, Revit's ``UniqueId``. It holds only what is different from the last file
Revit sent: the add-in changes the sections, adds the new members and shows the rest as a
list, because moving or deleting what an architect drew is not for this program to do.

No Qt, no OpenSees.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from opensees_studio.core.revit_exchange import RevitMember, RevitShape

CHANGES_VERSION = 1
CHANGES_SUFFIX = ".oschanges"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class ChangedSection(_Record):
    """A section a member of the file has: a type of Revit, or one to find by its name."""

    id: str
    name: str
    type_id: str | None = Field(default=None, description="Its UniqueId when it came from Revit.")
    shape: RevitShape | None = None


class SectionChange(_Record):
    """A member of Revit that has another section here."""

    member: str
    label: str
    was: str = Field(description="Name of the type it had in the last file from Revit.")
    section: str


class RevitChanges(_Record):
    """The whole file."""

    format: Literal["opensees-studio-revit-changes"] = "opensees-studio-revit-changes"
    version: int = CHANGES_VERSION
    document: str = ""
    sections: list[ChangedSection] = Field(default_factory=list)
    section_changes: list[SectionChange] = Field(default_factory=list)
    new_members: list[RevitMember] = Field(default_factory=list)
    moved: list[str] = Field(default_factory=list, description="Labels, to be moved by hand.")
    deleted: list[str] = Field(default_factory=list, description="Labels, to be deleted by hand.")
    not_written: list[str] = Field(
        default_factory=list, description="Members whose change this file cannot say."
    )

    @property
    def is_empty(self) -> bool:
        return not (
            self.section_changes
            or self.new_members
            or self.moved
            or self.deleted
            or self.not_written
        )

    def summary(self) -> str:
        return (
            f"{len(self.section_changes)} section change(s), {len(self.new_members)} new "
            f"member(s), {len(self.moved)} moved, {len(self.deleted)} deleted."
        )
