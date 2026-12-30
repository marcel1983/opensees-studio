---
title: Design → Built-Up Shapes
group: Design
summary: Welded I-shapes, boxes of plates, cover plates and pairs of rolled shapes.
see_also: design.steel_check, design.basis
order: 410
---

Four tabs, one per kind of section. All of them are used in the same way (below).

# Welded I-shapes
A doubly symmetric I-shape welded from three plates: its **name**, the depth
**d**, the flanges **bf × tf**, the web **tw** and, for a plate girder, the
clear spacing **a** of its transverse web stiffeners (0 = none). The table
shows the area, Ix, Zx and the flange and web classes as you type.

# Using it
A section whose name is a built-up shape's name — or a member's shape override
in the Steel Frame Check — is checked with the shape's properties. With
**Add an analysis section…** ticked, OK also adds an elastic section with those
properties (E = 29 000 ksi, G = 11 200 ksi, oriented as a rolled shape's) for
every shape no section is named after yet; assign it to the members.

# Plate boxes
A box welded from four plates: overall depth **d**, overall width **b**, flange plates
**tf** as wide as the box and webs **tw** between them.
- Compression: E3, with the effective width of E7 for a slender plate (`1.49 sqrt(E/Fy)`).
- Flexure about both axes: F7, with the compact, noncompact and slender limits of box
  sections, `Rpg` for a slender web and lateral-torsional buckling. F7 does not cover a box
  with a slender web and a slender flange: both reductions are applied and a note says so.
- Shear: G4 on the two plates parallel to it. Torsion is not checked.
- The steel is the **Built-up I** family's grade.

# Cover plates
A rolled W, M, S or HP with an equal plate **bp × tp** welded on each flange, over the whole
member. The plate may be narrower or wider than the flange. The check takes the whole section
with one steel, that of the rolled shape: if the plates are weaker, give the member their Fy.
- Compression: E3, E4 and E7. Flexure: F2, F3 and F6, with the plate between its welds as a
  stiffened element and what sticks out as an unstiffened one. Shear: the rolled web.
- **Q/I** times the shear of the member is the force per unit of length that the welds of one
  plate carry together. Size them for it (F13.3).
- Plates that stop before the end of the member are not covered: give those lengths a section
  of their own, and extend each plate past its theoretical cut-off as F13.3 asks.

# Pairs of shapes
Two equal **C, MC, W, M, S, HP or HSS**, with a clear gap **s** (0 = in contact), joined every
**a**. Channels go back to back or toe to toe.
- Compression: about x as one shape; about y with the slenderness modified for the connectors
  (E6-1 for snug-tight bolts, E6-2 for welds or pretensioned bolts); E4 with the two shapes
  twisting together; E7 on the walls of each. A note tells when `a/ri` passes 3/4 of the
  slenderness of the member (E6.2).
- Flexure about x: twice one shape between connectors, and the lateral-torsional buckling of
  the pair. About y: two chords, each one checked for buckling between connectors.
- Shear along x: the panels between connectors work as a Vierendeel girder with hinges at the
  middle. Each shape bends over half a panel, and the battens carry `V a / (2e)` in shear and
  bending, after leaving 2 % of the compressive strength for E6.2(e).
- **Battens**: length along the member and thickness of the plate on each side. The **Notes**
  column tells what they miss of the tie plates of E6.2(d): a length of half the distance
  between their welds (all of it at the ends) and 1/50 of it as thickness.

AISC 360 gives rules for lacing with tie plates, not for battens alone: the panel check is the
statics above. The analysis does not include the shear deformation of the panels, and the
weight of the battens is not counted. Two cold-formed channels are not covered here.

# What is different in a welded I-shape
- The flanges' slenderness limits take `kc = 4 / sqrt(h/tw)` (0.35 to 0.76):
  `0.64 sqrt(kc E/Fy)` in compression (E7) and `0.95 sqrt(kc E/FL)` in
  flexure (F3), Table B4.1 cases 2 and 11.
- Flexure follows F2/F3, F4 (noncompact web) or F5 (slender web: a plate
  girder, with Rpg).
- Web shear (G2.1) has no rolled-shape exception (φ = 0.9 always) and takes the
  stiffeners: `kv = 5 + 5/(a/h)²` for `a/h <= 3`, else 5.34. Tension field
  action (G2.2) is not counted, which is conservative. A web over F13.2's
  proportion limit, or with `h/tw > 260` and no stiffeners, gets a note.
- The steel is the **Built-up I** family's grade of Design → Design Basis
  (A572 Gr. 50 by default in the Manual defaults).

Properties neglect the welds: `A = 2 bf tf + h tw`, `Ix = (bf d³ - (bf - tw) h³)/12`,
`J = (2 bf tf³ + (d - tf) tw³)/3`, `Cw = Iy ho²/4`. Pairs of angles are in
Design → Double Angles.
