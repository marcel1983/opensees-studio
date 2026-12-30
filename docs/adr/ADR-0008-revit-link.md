# ADR-0008: The link with Revit is an add-in and an exchange file

| Field | Value |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-25 |

---

## 1. Context

Revit was reachable only through IFC. That brings the solids of the model, and nothing
else: Revit does not export its analytical model to IFC, so axes, releases, supports and
loads are lost, and an IFC file read back into Revit does not become native elements.
SAP2000, ETABS and RFEM link to Revit with an add-in that runs inside it.

## 2. Decision

1. **A small add-in in C#, `integrations/revit`.** Revit's API exists only inside
   Revit, so what depends on it stays there and is as little as possible: it reads the
   analytical model and writes a file. It has no interface beyond its ribbon tab.
2. **One file between the two, `.osrevit`** (`core.revit_exchange`): JSON, SI units,
   global axes, a version number. Neither side has to know the other's local axes or
   units, the import is tested without Revit, and a file that comes in wrong can be sent
   to somebody who has no Revit.
3. **A file, not a live connection.** Both programs may be on different computers, and
   the exchange can be repeated and kept.
4. **Revit's `UniqueId` goes with every element**, because an update of an open model
   needs to know which member is which.
5. **One build per Revit version**, from 2023: before it the analytical model was a
   by-product of the physical one, with a different API. The reference assemblies come
   from NuGet; nothing of Autodesk's is in the repository or in the zip.
6. **No JSON package in the add-in.** Revit loads every add-in into one process, where
   two versions of the same package clash.
7. **An update is a three-way comparison** (`services.revit_update`). The project keeps
   the last file, packed, and which elements each Revit element became
   (`core.revit_link`). What changed only in Revit comes in; what changed here stays.
   Without the last file there would be no telling a change of the user from an old value.
8. **Panels are divided on this side** (`core.panel_mesh`), after import, so that floors,
   walls and beams share their joints.
9. **The way back is a second file, `.oschanges`** (`core.revit_changes`), with only what
   is different from the last file of Revit. The add-in changes sections and adds
   members; what was moved or deleted here is a list, because the physical model has
   other owners. A section is found by the name of its type, never made up, except a
   rectangle of concrete or timber. A member that Revit no longer has as the file says is
   left alone. New members come back in the next export and are recognised by their place.

## 3. Consequences

- The add-in cannot run in CI: a workflow compiles it, and
  `tests/unit/test_revit_addin_contract.py` compares the names it writes with the ones
  the import reads. What Revit really answers has to be tried in Revit, and is not yet.
- A new Revit version is one more entry in `package.py` and in the project file.
- A project from Revit carries a second, packed copy of what it was built from. It is not
  part of the model's fingerprint.
- Loads, supports, panels and materials changed here do not go back to Revit.
