# OpenSees Studio add-in for Revit

Adds an **OpenSees Studio** tab to Revit with two commands:

- **Export** writes the analytical model to a file (`.osrevit`). OpenSees Studio reads it
  with File → Import → Revit Model, or → Update from Revit when the project is already
  there. It never changes the Revit model.
- **Bring changes** reads the file OpenSees Studio writes with File → Export → Changes for
  Revit (`.oschanges`): it changes the sections and adds the new analytical members. It
  shows them and asks first, and one Undo takes them back.

It works with Revit 2023 to 2027: 2023 is the first version with the present analytical
model (members and panels that are elements of their own).

> **Not tried in Revit yet.** It compiles against the API of the five versions and the
> import is tested with files written by hand. Until somebody exports a real model, check
> how the sections stand and compare the totals of the loads, and bring changes into a
> copy of the model.

## Install

1. Close Revit.
2. Unpack the zip of your version (`OpenSeesStudio-Revit2026.zip`) into
   `%AppData%\Autodesk\Revit\Addins\2026`. That folder must end up with the file
   `OpenSeesStudio.addin` and the folder `OpenSeesStudio` in it.
3. If Windows blocks the file: before unpacking, right click the zip → Properties →
   Unblock.
4. Open Revit. It says that the add-in is not signed: choose **Always Load**.

To remove it, delete those two from the folder.

## Build

Needs the [.NET SDK 10](https://dotnet.microsoft.com/download), on Windows or Linux.
Revit is not needed: the reference assemblies come from NuGet and are not redistributed.

```bash
python integrations/revit/package.py            # the five versions
python integrations/revit/package.py 2026       # only one
```

The zips go to `integrations/revit/dist`.

## What it writes

The format is documented in
[`core/revit_exchange.py`](../../src/opensees_studio/core/revit_exchange.py): SI units,
global axes, and Revit's `UniqueId` for every element.

| Revit | In the file |
|---|---|
| Analytical members | axis, section type, material, direction of the depth, end releases |
| Analytical panels | contour, openings, thickness, material |
| Boundary conditions | points and lines: fixed, released or spring, with their axes |
| Load cases and combinations | nature, factors, combinations of combinations |
| Point, line and area loads | turned to global axes, with their host |
| Levels | elevation from the project's origin |

Area supports, supports along curves, rigid links and loads that are reactions of another
analysis are counted in the notes, which the import shows.

## What it brings back

The format is in [`core/revit_changes.py`](../../src/opensees_studio/core/revit_changes.py).

- The type is looked for by name, in the category of the member and first in its family.
  The drawn element takes it too. Without such a type the member stays as it was; only a
  rectangle of concrete or timber is made, as a copy of a type with `b` and `h`.
- A member whose type in Revit is no longer the one the file knew is left alone.
- A new member that already has one in its place is not added again.
- Members moved or deleted in OpenSees Studio are listed, never moved nor deleted.
- Each member is done whole or not at all, and the report says why one was not.

## How a section stands

Revit's API does not document the local axes of an analytical member, nor whether they
already include the cross-section rotation. The add-in takes the depth along local z and
compares it with the drawn element, which wins when they differ. The file also keeps
Revit's own axes (`revit_axes`, `revit_rotation`), which the import ignores: if a section
comes in turned, those two say why.
