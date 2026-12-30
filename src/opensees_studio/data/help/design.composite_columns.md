---
title: Design → Composite Columns
group: Design
summary: HSS, pipes and boxes filled with concrete, and W-shapes encased in reinforced concrete, by AISC 360-22 Chapter I.
see_also: design.steel_check, design.composite_beams, design.composite_walls, design.direct_analysis, design.member_classification, design.basis
order: 506
---

A **composite column** is a steel section that works together with concrete:
an HSS, a pipe or a box of welded plates **filled** with it, or a W-shape
**encased** in reinforced concrete. It is defined once, with a name of its own
(not an AISC one), and every member whose section has that name is checked
here. The steel frame check leaves those members to this window.

# In three steps
1. **Sections** tab: add a section and fill in its steel and concrete. The
   panel on the right shows its areas, its effective stiffness, its strengths
   and the requirements it meets or not, as you type.
2. OK, with **Add or update their analysis sections** ticked, gives each one a
   frame section with the same name. Assign it to the members and run the
   analysis.
3. Open the window again: the **Check** tab has every member, and **Propose
   Steel** looks for a lighter or stronger shape.

# Sections
- **Filled HSS or pipe**: the AISC shape, Fy, f'c and the unit weight **wc** of
  the concrete. Bars inside are not covered.
- **Filled box of plates**: depth, width and plate thickness.
- **Encased W-shape**: the concrete's size along the depth and along the
  flanges, the bars on each face (corner bars belong to both), their diameter
  and the distance from the face to their centre, and the ties.
- **Steel anchors along the member** (encased only): with them the bending
  strength is that of the whole section; without them AISC takes the steel
  alone (I3.3), which is what the check does until you tick it. The studs that
  bring in the load of the joints are in the **Load Transfer** tab.

# The analysis section
Its axial stiffness is `Es As + Es Asr + Ec Ac` and its bending stiffness is
`(EI)eff = Es Is + Es Isr + C Ec Ic`, with `C1 = 0.25 + 3(As + Asr)/Ag ≤ 0.7`
in an encased section (I2-5) and `C3 = 0.45 + 3(As + Asr)/Ag ≤ 0.9` in a filled
one (I2-12). Its weight is that of the steel, the concrete and the bars. In the
cases of the Direct Analysis Method its bending stiffness also takes the
`τb = 0.8` of I1.5, so 0.64 (EI)eff in all. In net tension I1.5 asks for the
stiffness of the steel alone: give such a member a section of its own.

# What is checked
- **Slenderness of the walls** (Tables I1.1a and I1.1b): compact, noncompact or
  slender; beyond the largest value the section is not permitted.
- **Compression** (I2.1b, I2.2b), φ = 0.75 or Ω = 2.00, about each axis with the
  unbraced length of the member and its K; never less than the bare steel's.
- **Tension** (I2.1c, I2.2c): the steel and the bars.
- **Bending** (I3.3, I3.4b): the plastic stress distribution, with 0.85 f'c, or
  0.95 f'c in a round section; less in a noncompact or slender one.
- **Shear** (I4): steel and concrete together in a filled section; in an
  encased one the steel alone or the steel with the ties, whichever gives more.
- **Axial force with bending** (I5): the simplified plastic curve of the
  Commentary for compact and encased sections, equations I5-1 with Table I5.1
  for the others, or H1.1 for all, which is more conservative. Encased sections
  without anchors always use H1.1.
- **Requirements**: strengths of the materials (I1.3), least steel and bar
  areas, ties, and the clear distances of the bars and their cover.

The load sets, the live load reduction and the second-order amplification B1
are those of the steel frame check, with Pe1 on 0.64 (EI)eff.

# Propose Steel
It tries the shapes of the same kind, the lightest first, and stops at the
first one that passes in every member with that section: square HSS stay
square, rectangular ones rectangular and round ones round, no larger than the
**largest outside size** when you give one. A box keeps its size and changes its
plates; an encased section keeps its concrete and bars. **Use Proposed Steel**
puts them in the sections. The forces are those of the last analysis and the
stiffness changes with the shape, so run it again after OK.

# Load transfer at the joints
A beam that lands on the column pushes on its steel, on its concrete or on both,
and inside the column they share the force by their strengths. The **Load
Transfer** tab checks that the part that crosses from one to the other can do it
(I6). It is off until you tick it for a section.

- **The connection loads**: the steel (a shear tab, a bracket), the concrete, or
  both (a cap plate). `Vr' = Pr (1 - Fy As/Pno)` for the steel (I6-1), and
  `Pr Fy As/Pno` for the concrete (I6-2). For both, it is the steel's share by
  stiffness against its share by strength, as in the AISC Design Examples.
- **Pr** is read from the analysis: what the axial force of the column changes
  by at the joint, or all of it where the column ends. The base is not checked,
  because it needs a base plate design.
- **Direct bond** (I6-5, φ = 0.50): only filled sections with compact or
  noncompact walls. It gives little, so it suits light loads.
- **Internal bearing plates** (I6-3, φ = 0.65): a ring inside a filled section,
  or plates between the flanges of an encased shape, with their thickness by
  yield lines.
- **Headed studs** (I8.3, φ = 0.65 in shear and 0.75 in tension): their number,
  the tension the connection puts on each one if any, both together (I8-5), and
  the lengths, spacings and covers of I8.1 and I8.3e. In an encased shape it
  also checks that the side of the concrete does not break out, by ACI 318-19
  17.7.2 with uncracked concrete and the ties as supplementary reinforcement.
- Everything has to fit in the **load introduction length**: the depth of the
  connection plus twice the smallest side of the column beyond it, on both sides
  where the column goes on (I6.4).

AISC does not let two mechanisms be added, so you choose one. **Propose Plates
or Studs** finds the fewest rows of studs, or the thinnest plates, that pass at
every joint of that section. An encased shape also needs studs outside that
length, no farther apart than 32 diameters: draw them, they are not counted.

# Seismic detailing (AISC 341-22)
Tick **Check AISC 341 in its members** in the **Seismic (AISC 341)** tab for the sections of a
composite seismic system. Special frames (C-SMF, C-SCBF, C-EBF) need **highly
ductile** columns and intermediate ones (C-IMF) **moderately ductile** ones;
ordinary frames (C-OMF, C-OBF) ask for nothing more than the rest of this window.

- **Filled sections**: the width-to-thickness ratio of the walls, Table D1.1 with
  Ry of the design settings. A filled brace also needs Lc/r ≤ 200 with the radius
  of gyration of the steel alone (H2.5b).
- **Encased sections**: the spacing of the ties at the ends and between them and the
  length of the ends (D1.4b.1). Highly ductile ones also need bars of 1 to 6 % of
  the section, the hoop area of D1-8 in both directions, and, over the full height,
  ties at a quarter of the least side or 4 in. when the axial force passes 0.2 Pn in
  a braced frame, or 0.1 Pn under a wall that stops above. Those two are waived when
  you say that the steel shape alone carries 1.0D + 0.5L.
- **Moment frames, highly ductile**: the shear strength of an encased column has to
  cover hinges at both ends with the expected strengths. That shear is not reduced
  to what the beams can bring, so it is on the safe side. And at every joint the
  columns have to be stronger than the beams (G3-1): `ΣM*pbe / ΣM*pcc < 1`, with the
  moment of each column under its axial force and `1.1 Mpbe + Muv` of each beam. A
  beam of Design → Composite Beams counts with its slab. The exceptions of E3.4a are
  not used.

The axial forces are those of the load sets. If one of them has the overstrength
factor, the limits on 0.1 Pn and 0.2 Pn are on the safe side. Splices, bases, welds and
connection tests of Chapters G and H are for the drawings: they are not checked.

# Report
File → Export → Calculation Memory has a table of the composite columns, the
properties and requirements of each section, the calculation of each member and
the load transfer at each joint, in English or Spanish. Material Quantities counts the steel, the
concrete and the longitudinal bars apart.

# Not covered
Bars inside a filled section, channel anchors, the transfer of moments (I6 is
about axial force), high strength materials (Appendix 2), composite walls,
connections and base plates of these columns.
