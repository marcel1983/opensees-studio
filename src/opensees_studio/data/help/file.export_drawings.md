---
title: File → Export → Drawings (DXF / PDF)
group: File
summary: The structural drawing sheets as DXF (AutoCAD 2013) and PDF, with the title block of File → Project Information.
see_also: file.project_info, file.export_report, file.calc_memory
order: 315
---

Writes each chosen sheet as `<sheet>.dxf` and `<sheet>.pdf` in the folder you
pick (by default `<project>_planos` next to the project file). The sheets
follow the U.S. National CAD Standard numbering and layers (`S-GRID`,
`S-BEAM`, `S-ANNO-TEXT`…), ISO A sizes landscape with the frame 20 mm from the
left edge and 10 mm from the others, and the title block on the right.

# Sheets
- **S-001 Notas generales y simbología**: project data, design codes, loads,
  materials, welding, foundations, paint and erection, and the symbols used on
  the sheets. The code editions are those of the program's checks (AISC 360-16,
  AISC 341-22 when a seismic system is set, AISI S100-16 for cold-formed
  members, ACI 318-19 for concrete and footings, AASHTO LRFD 9th ed. for a
  bridge, AWWA D100-21 for a tank). Materials are those the members use, with
  their `Fy` or `f'c`; anchors, soil bearing and cover come from the base
  plates and footings you designed.

Plans per level, elevations per grid line, foundations and connection details
come in later versions.

# POR DEFINIR
A value the model or a calculation does not give is never invented: it reads
**POR DEFINIR** on the sheet (the seismic and wind codes and parameters, the
live load, bolts, electrodes, paint…) and the export lists them all at the end.
Fill them in your CAD program, or give the data in the program where it can
hold it.

# Title block
From **File → Project Information**: company, project, client, location, the
last three revisions, designed and drawn (the author), checked, date. A field
without data shows `-`. The sheets carry no seal or signature: they are working
documents that the responsible engineer reviews.

# Options
- **Sheet size**: A1, A2 or A3. If the notes do not fit, choose a larger one.
- **Also PDF**: needs PyMuPDF (installed with the desktop application). The PDF
  is full size, black and white, with the pen widths of each layer.
