---
title: Design → Composite Plate Walls
group: Design
summary: Walls of two steel plates filled with concrete, straight or in C, I or L, and the beams that couple them, by AISC 360-22 Chapter I and AISC 341-22 H7 and H8.
see_also: design.composite_columns, design.concrete_walls, design.steel_check, design.direct_analysis, design.basis
order: 507
---

A **composite plate wall** is two steel plates joined by tie bars, with
concrete between them. It is defined once, with a name of its own, and every
frame member whose section has that name is checked here. The steel frame
check leaves those members to this window.

# In three steps
1. **Sections** tab: add a wall or a coupling beam and fill in its plates,
   concrete and ties. The panel on the right shows its stiffness, its strengths
   and the requirements it meets or not, as you type.
2. OK, with **Add or update their analysis sections** ticked, gives each one a
   frame section with the same name. Assign it to the members and run the
   analysis.
3. Open the window again: the **Check** tab has every member, **Coupled Walls**
   every pair, and **Propose Plates** looks for the thinnest plates that pass.

# How to model a wall
- One vertical line of frame members **at the centroid of the wall**, divided
  at the floors, with its base restrained.
- The length of the wall follows the **local z** axis of the member in a 3D
  model and **local y** in a 2D one. The *start* of a wall, where an **L** has
  its flange, is at the negative end. The flanges of a **C** go towards
  positive local y. Turn the member with its local axis angle.
- The **coupling beams** join the two lines at each floor, with rigid end zones
  from each centroid to the face of its wall (Assign → Frame → End (Length) Offsets). The
  clear span is what is left between them.
- Name the earthquake cases so that they are recognised (EX, EQ Y…):
  the check needs the earthquake apart from the rest.

# Sections
- **Straight** walls have closure plates, half-round ends or round tubes at the
  ends. **C**, **I** and **L** walls have flange walls with their own length and
  thickness.
- **Ties**: diameter, Fy and spacing, centre to centre. The spacing at the base
  is that of the region that yields; 0 takes the same as above.
- **Coupling beam**: a box of four plates filled with concrete. The flanges go
  between the webs.
- **Seismic system**: none, uncoupled (H7) or coupled (H8).

# The analysis section
`(EI)eff = Es Is + 0.35 Ec Ic`, `(EA)eff = Es As + 0.45 Ec Ac` and
`(GA)eff = Gs Asw + Gc Ac` (I1.5), the last one as shear areas, and the weight
of the steel and the concrete.

# What is checked in every member
- **Requirements of I1.6**: steel between 1 % and 10 % of the section,
  slenderness of the plates between ties and spacing of the ties.
- **Tension and compression** (I2.3), φ = 0.90 or Ω = 1.67. Compression takes
  the buckling across the wall between floors.
- **Bending with axial force** (I1.2a, I5): the plastic stress distribution of
  the real section, in its plane and across, added together.
- **Shear** (I4.4) in the plane, and in the flange walls across it.

# With H7, uncoupled walls
`hw/Lw ≥ 3`, plates and ties at the base (H7-1 to H7-8), the tension of the
ties, that flexure governs over shear (H7.2), and the moment for the connection
to the foundation (`1.1 Mp,exp`, H7.7c).

# With H8, coupled walls
- The **shear** of the walls takes four times that of the earthquake (H8.3c).
- **Coupling beams**: slenderness (H8-4, H8-5), shear strength that lets them
  yield in bending first (H8-6), width, `3 ≤ L/d ≤ 5` in 90 % of the storeys,
  and the forces and rotation their connections have to take (H8.8).
- **Each pair at its base**, with every beam yielding at both ends: the axial
  force `Pw = Σ 2.4 Mp,exp / Lcb`, the amplification
  `γ1 = Σ 1.2 Mp,exp / Σ Mu` and the moment `γ1 OTM - Pw L`, divided between the
  two walls by their cracked stiffness. Each wall is checked with its part, and
  the moment for its connection to the foundation is `1.2 Mp,exp` (H8.9a).

# What is not covered
- Walls modelled with **shells**.
- Welds, splices, the connections of the ties, of the beams and of the
  foundation: only the forces they have to take are given.
- Protected zones and demand critical welds (H7.7, H8.8).
- H7 for bending across the web of a C or I wall, and the shear across a
  straight wall.
- The P-δ inside a storey (B1). Use the Direct Analysis Method for the
  second-order effects of the building.
- Fire.

# Where it goes
The steel calculation memory has a chapter with these walls, in English and
Spanish, and Material Quantities counts their steel and concrete. The Verification
Manual compares them with chapter 5 of FEMA P-2192 (case D-76) and with hand
calculations (D-77).
