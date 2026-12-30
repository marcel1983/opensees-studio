---
title: Design → Composite Columns
group: Design
summary: HSS, pipes and boxes filled with concrete, and W-shapes encased in reinforced concrete, by AISC 360-22 Chapter I.
see_also: design.steel_check, design.composite_beams, design.direct_analysis, design.member_classification, design.basis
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
  alone (I3.3), which is what the check does until you tick it. The window
  does not design the anchors, or how the load gets into the concrete (I6).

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

# Report
File → Export → Calculation Memory has a table of the composite columns, the
properties and requirements of each section, and the calculation of each
member, in English or Spanish. Material Quantities counts the steel, the
concrete and the longitudinal bars apart.

# Not covered
Bars inside a filled section, load transfer and anchors (I6, I8), high strength
materials (Appendix 2), the composite systems of AISC 341, composite walls,
connections and base plates of these columns.
