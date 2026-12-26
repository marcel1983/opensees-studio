---
title: File → Import → Revit Model
group: File
summary: Revit's analytical model, written by the OpenSees Studio add-in for Revit, as a new project.
see_also: file.update_revit, file.export_revit_changes, file.import_ifc, file.export_ifc, define.storeys, analyze.check_model, file.open
order: 565
---

Reads the file (`.osrevit`) that the OpenSees Studio add-in for Revit writes and
makes it the **current project**. It replaces what is open, so unsaved changes
are asked about first, and the new project has no file until you save it.

# Why an add-in
Revit exports the solids of a model to IFC, but not its analytical model: the
axes, the supports and the loads are lost. The add-in runs inside Revit and
writes them to a file.

# In Revit
1. Install the add-in (`integrations/revit` in the source repository; its README
   says how). It works with Revit 2023 and later.
2. Create the analytical model with Analyze → Analytical Automation, and check
   that the members meet at their nodes. Add boundary conditions and loads if you
   want them to come from Revit.
3. OpenSees Studio tab → **Export**, and choose where to save the file.

# What is imported
- **Members** (beams, columns, braces) on their analytical axes, with their end
  releases and the exact turn of their section. Ends within 5 mm of each other
  are one joint. A curved member becomes straight pieces. A beam that ends in the
  middle of another one is connected to it when you run, which divides the other.
- **Sections.** A type named after an AISC shape (W14X90, HSS6X6X1/4) takes the
  library's properties; any other takes the area and inertias of the Revit
  family, or those of its dimensions.
- **Materials**, with their modulus, density, and yield or concrete strength.
- **Floors and walls** as shells of about the size you choose, with their
  openings. The shells of a floor, its walls and its beams share their joints.
- **Levels** as storeys, above the lowest joint.
- **Supports** at points and along lines, with the springs of the point ones.
- **Load cases**, their point, line and area loads, and the **combinations**.

# The self weight
Revit's load cases hold only the loads that were drawn. With **Add the self
weight to the first dead load case** ticked, that case also carries the weight
of the members and shells. Untick it if you already drew it as a load.

# When the model changes in Revit
Export it again and use File → Import → **Update from Revit** on this project: it
brings the changes in and keeps what you added.

# What is not imported
The log counts it after the import: supports inclined to the global axes, area
supports, moments along a line or between the ends of a member, axial and shear
releases, and loads that touch nothing. Revit's rigid links are left out too.

# Check before running
The import runs Analyze → Check Model and says so when it finds loose joints or
instabilities. The usual cause is an analytical member that stops short of the
next one in Revit.
