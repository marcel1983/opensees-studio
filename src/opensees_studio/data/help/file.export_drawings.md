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

- **S-101, S-102… Planta de estructura**: one per storey (Define → Storeys) or,
  without storeys, one per Z grid line above the base. The members at that
  level, the roof members sloping less than about 27° between the level below
  and this one (rafters, roof braces) and the purlins on them, as single lines
  with their designation (the section's name); a square at each column that
  reaches the level; the X and Y grid lines with their bubbles and dimension
  chains. Wall braces and girts are in the elevations. The grid and the axes
  are those of the first Cartesian coordinate system with X and Y lines.
- **S-201, S-202… Elevación eje**: one per X or Y grid line that has members
  on it (those whose joints are within 50 mm of the line, as View → Grid Line
  View shows them); a 2D model has one, its X-Z plane. Levels (the storeys, or
  the Z grid lines) with their elevation in metres, supports (hatched fixed,
  triangle pinned), the grid lines across and the dimension chains.
- **S-601 Cuadro de miembros**: per designation and grade (the material's
  name), the number of elements, the total length and the weight from the
  section's unit weight (without connections or paint). A member without a
  material reads POR DEFINIR in the grade.

Each plan and elevation is one view at the largest ISO scale (1:20 … 1:2000)
that fits the sheet; dimensions are in millimetres and levels in metres.
Collinear pieces of one member are drawn and labelled once, and three or more
parallel members of one designation and span get one label with **TÍP.**
(typical). A label that has no room is left out and counted under the view
title; the export lists those sheets too, and the schedule names every
designation.

When footings were designed (Design → Footings, Design → Combined Footings):

- **S-100 Planta de fundaciones**: every footing's outline and pedestals with
  its mark, on the grid of the plans. Equal isolated footings (same size,
  pedestal, reinforcement, concrete, steel and level) share a mark `Z-1`,
  `Z-2`…; each combined footing is `ZC-1`, `ZC-2`…
- **S-501, S-502… Detalles de zapatas**: two footing types per sheet, each as
  its plan (both layers of bars and the cut A-A) and its section A-A (bars,
  pedestal, ground line, the anchor rods of a base plate designed at that
  support) at 1:10, 1:20, 1:50 or 1:100, with the bar call-outs (`Ø16 @ 200 EN
  X INF.`, `#5` in a US project), the cover and the levels of the top and the
  bottom of the footing. The anchor rods' projection above the concrete is not
  in the model and reads POR DEFINIR.
- **S-602 Cuadro de zapatas**: mark, count, L x B x h, pedestal, bottom and top
  bars, f'c, fy, bottom level and the allowable soil pressure of the design.

When base plates (Design → Base Plates) or shear tabs (Design → Connections)
were designed, detail sheets follow the footing details, four details each:

- **Placa base PB-k**: plan (plate `N` along the column depth by `B`, the
  column's outline when it is an AISC I-shape or HSS, the rods in the rows the
  check uses) and section (plate, column, rods with their embedment), with
  `PL tp x B x N` and the rods' count, diameter, grade and embedment. The
  plate-to-column weld, the grout, the plate holes and the rods' projection are
  not designed in the program and read POR DEFINIR.
- **Conexión de corte PC-k**: elevation of the tab on the support face with
  its bolts (standard holes, as the check assumes), the dimensions `Lev`, `s`,
  `a`, `Leh` and the AWS A2.4 fillet weld symbol on both sides with its size
  and electrode. The joint type (snug-tight or pretensioned) reads POR DEFINIR.

Equal designs share a mark; the details list where each one goes (joints `N`,
beam ends `B (i)` / `B (j)`).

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
- **Sheets**: the list has S-001 and every plan, elevation and schedule the
  model gives; untick those you do not want.
- **Sheet size**: A1, A2 or A3. If the notes or a view do not fit, choose a
  larger one.
- **Also PDF**: needs PyMuPDF (installed with the desktop application). The PDF
  is full size, black and white, with the pen widths of each layer.
