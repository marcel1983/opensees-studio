---
title: File → Import → Update from Revit
group: File
summary: Bring the open project up to a new export of its Revit model, keeping what you added to it.
see_also: file.import_revit, file.export_revit_changes, analyze.check_model, analyze.run, edit.undo
order: 566
---

For a project that came from File → Import → Revit Model, when the model has
changed in Revit since. Export again from Revit (OpenSees Studio tab → **Export**)
and choose the new file here. What it would change is shown first; **Update** makes
it, as one step that Edit → Undo takes back.

# How it decides
The project remembers the last file it got from Revit, so the program knows what
changed there and what changed here:

- What did **not** change in Revit is not touched, whatever you did with it.
- What changed **only in Revit** is brought in.
- What changed **in both** stays as you have it, and the window lists it.
- What **you added** (members, loads, cases, combinations, groups, design data)
  stays.

The position of a member is the exception: when it moved in Revit it goes where
Revit has it, even if you had moved it too.

# What happens to the rest
- A moved member keeps its number, so its loads, groups and design data follow. If
  a run had divided it, it becomes whole again and the next run divides it.
- A joint that all its members left moves with them. What you connected to it goes
  along.
- A floor or a wall that changed is meshed again. A pressure or a group that you had
  put on **all** of its shells covers the new ones; one on some of them is lost, and
  the window says so.
- What Revit deleted is deleted here, with the loads and connections you had put on
  it. A load case stays, empty of Revit's loads, and a combination stays too:
  another one may use them.
- What you deleted here does not come back.
- A member you added here and took to Revit (File → Export → Changes for Revit) is
  recognised by its place, so it is not doubled.

# Good to know
- The options of the first import (shells, loads and shell size) are used again.
- Results are discarded, because the model is another one.
- If you replaced an imported member by one of another kind, for the program it was
  deleted: a change of it in Revit is not brought in.
- Copying a Revit project keeps the identity of its elements, so the file of a copy
  is accepted. The window warns when the name of the document is not the same.
