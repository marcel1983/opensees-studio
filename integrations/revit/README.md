# OpenSees Studio add-in for Revit

Adds an **OpenSees Studio** tab to Revit with one command, **Export**, which writes the
analytical model to a file (`.osrevit`). OpenSees Studio reads it with File → Import →
Revit Model. The add-in never changes the Revit model.

It works with Revit 2023 to 2027: 2023 is the first version with the present analytical
model (members and panels that are elements of their own).

> **Not tried in Revit yet.** It compiles against the API of the five versions and the
> import is tested with files written by hand. Until somebody exports a real model, check
> how the sections stand and compare the totals of the loads.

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

## How a section stands

Revit's API does not document the local axes of an analytical member, nor whether they
already include the cross-section rotation. The add-in takes the depth along local z and
compares it with the drawn element, which wins when they differ. The file also keeps
Revit's own axes (`revit_axes`, `revit_rotation`), which the import ignores: if a section
comes in turned, those two say why.
