---
title: File → Export → Changes for Revit
group: File
summary: Take the sections you changed and the members you added back to the Revit model.
see_also: file.import_revit, file.update_revit, define.concrete_section, design.auto_select
order: 567
---

For a project that came from File → Import → Revit Model. It compares the project with
the last file it got from Revit and writes what is different to a file (`.oschanges`).
In Revit, open the model and choose OpenSees Studio tab → **Bring changes**. Revit shows
what it would do and asks; one Undo of Revit takes it all back.

# What goes to Revit
- **Changed sections.** The analytical member and the element drawn with it take the
  new type.
- **Members you added.** They are created as analytical members, with their section,
  material, turn and end releases. Draw their elements in Revit with Analyze →
  Analytical Automation. A member that a run divided goes as one.

# What is only listed
Members you **moved** or **deleted**: the drawing is the architect's too, so that is
left for you to do by hand. The list also has the members whose change the file cannot
say: a section with other properties under the same name, a member with a different
section in each part, or a truss or link added here.

Loads, supports, floors, walls and materials do not go back.

# How the section is found in Revit
By the name of the type, in the category of the member and first in its own family. So
name the section here as the type is called in Revit, for example `W12X26`.

- When the model has no type of that name, the member stays as it was and the report
  says which one to load. Load its family and bring the same file again: what was
  already done is not done twice.
- A rectangular section of concrete or timber is made from the member's present type,
  with the new `b` and `h`.
- When somebody changed the member in Revit meanwhile, it is left alone and listed.

# Afterwards
Export again from Revit and use File → Import → Update from Revit: the members you added
are recognised as the same ones, not doubled, and from then on they follow Revit.

The add-in compiles for Revit 2023 to 2027 but has not been tried in Revit yet: use it
first on a copy of your model.
