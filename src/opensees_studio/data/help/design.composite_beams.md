---
title: Design → Composite Beams
group: Design
summary: Steel beams acting with a concrete slab through headed studs, by AISC 360-22 Chapter I.
see_also: design.live_load_reduction, define.steel_deck, design.floor_vibration, design.steel_check, design.basis, design.drift_check
order: 511
---

A **composite beam** is a steel I-shape (W, M, S, HP or a built-up shape)
that carries a concrete slab, solid or cast on a formed steel deck, through
steel headed stud anchors. The dialog has four tabs; OK saves them with the
project, Cancel leaves the project as it was.

# Slabs
Each row is a slab: its **name**, the rib height **hr** (0 for a solid slab),
the average width of a concrete rib **wr**, the rib **pitch**, the concrete
above the deck **tc** (the whole thickness of a solid slab), **f'c**, the unit
weight **wc** of the concrete and whether it is **lightweight**. Define →
Steel Deck Slab Wizard adds its slab here with the same name. The concrete
modulus is `Ec = wc^1.5 √f'c` (ksi and pcf, I8-1).

# Beams
Select the beams in the model before opening the dialog and press **Add
Selected Members**: a beam is the whole physical member (every collinear element
of the same section), known by its first element. A member that goes over
supports, columns or stiffer girders connected to it is checked span by span,
one row per span. For each one choose the
slab, how the **deck ribs** run (perpendicular or parallel to the beam, or a
solid slab), the **studs per rib** (1 to 3, side by side), whether they stand
in the **strong position** (e_mid-ht ≥ 2 in.; Rp = 0.75 instead of 0.6),
the **studs per half span** (blank: the check designs the number), whether
the beam is **shored** while the concrete hardens, and, when the model does
not say it, the distance to the next beam on each side and the distance to
the slab edge. The studs are ¾ in., Fu = 65 ksi, 1½ in. above the deck and at
least four diameters long.

A **continuous beam**, one that hogs over its supports in some load set, takes
five more columns. Left blank, the steel alone resists the negative moment:

- **Slab bars over the support**: the area of the longitudinal bars within the
  effective width that are developed beyond the region of negative moment.
- **Fy of the bars** (60 ksi when blank) and **depth of the bars** from the top
  of the slab to their centroid (half the concrete above the deck).
- **Studs over the support**, between it and the point of zero moment (blank:
  as many as the bars need to yield).
- **Bottom flange braced every**: the distance between the braces of the
  bottom flange near the supports (blank: it is braced only at the supports).

The steel frame check leaves these members to this check (their row says
so).

# Loads
- **Loads before the concrete hardens**: the unfactored cases on the bare
  steel (by default the cases whose name says dead load). With the
  **construction live load** (25 psf when 0, ASCE/SEI 37 as in the Manual's
  Example I.1) over the tributary width they give the construction moment,
  `max(1.4 D, 1.2 D + 1.6 Lc)` in LRFD or `D + Lc` in ASD, and the camber
  (80 % of the deflection under those cases, rounded down to ¼ in., as Design
  Guide 3 suggests).
- **Live load deflection cases** (by default the cases whose name says live
  load) and the limit L / n (360).
- **Composite moment of inertia**: the lower-bound ILB (C-I3-1) or the
  equivalent Iequiv (C-I3-3, without the 0.75 factor of earlier editions).

The strength demands are the load sets of the steel frame check: the largest
sagging moment along the member and the largest shear.

# What is checked
- **Effective width** (I3.1a): each side the least of span/8, half the
  distance to the next beam and the distance to the slab edge.
- **Studs** (I8.2a): `Qn = 0.5 Asa √(f'c Ec) ≤ Rg Rp Asa Fu`, Rg and Rp from
  the table of the User Note. A designed number is the least that gives the
  required moment, at least 25 % composite; on spans over 30 ft it also meets
  one of the Commentary's ductility conditions (50 % composite or 16 kip/ft
  of stud strength). With a perpendicular deck the studs must fit in the ribs.
- **Construction** (I3.1b): the steel alone, Chapter F, braced by a
  perpendicular deck (unbraced over the span otherwise).
- **Positive flexure** (I3.2a): the plastic stress distribution (C-I3-6 to
  C-I3-10) when `h/tw ≤ 3.76 √(E/Fy)`; otherwise first yield with the
  loads before hardening on the steel and the rest on Seff (C-I3-4).
  Concrete below the top of a perpendicular deck is neglected; with the ribs
  parallel, the rib concrete counts (I3.2c).
- **Negative flexure at the supports** (I3.2b): the steel alone by Chapter F,
  or, when it is stronger, the plastic stress distribution with the slab bars
  (C-I3-13). The bars count only with a compact section, studs over the support
  and the bottom flange braced within Lp, which is F4-7 with the bars taken as
  a cover plate on the top flange. The bars pull at most
  `min(Fysr Asr, ΣQn)`. Cb is C-F1-5, for a top flange held by the slab, over
  the whole span; F1-1 over a shorter unbraced length; and 1.0 at a cantilever.
  Every load set is tried with its own Cb.
- **Construction at the supports** (I3.1b): the steel alone under the dead
  load's hogging moment and `w L²/8` of the construction live load.
- **Shear** (I4.3): the steel alone, Chapter G.
- **Live load deflection**: the analysis' deflection with the steel's Ix,
  times Ix / I of the composite section. A continuous beam takes
  `0.6 Ipos + 0.4 Ineg` (C-I3-5), with the slab cracked over the support.
- **Detailing**: f'c and Fy limits (I1.3), hr ≤ 3 in., wr ≥ 2 in., tc ≥ 2 in.,
  the stud 1½ in. above the deck with ½ in. of cover (I3.2c), dsa ≤ ¾ in. and
  ≤ 2.5 tf off the web (I8.1), length ≥ 4 dsa (I8.2), spacing at most 8 times
  the slab or 36 in. and, without a perpendicular deck, at least 6 dsa (I8.2d).

# The lightest W
**Propose Lightest W**, in the Check tab, tries every W from the lightest up
and keeps the first one with which each beam meets all of the above, no deeper
than the **maximum depth** (0: any depth). The studs are designed again for each
shape unless you gave their number. **One shape for the beams that share a
section** keeps equal beams equal. With **Assign the proposed shapes on OK**
ticked, OK adds the sections and assigns them in one undo step. The forces are
those of the present analysis: run it again afterwards, because the new shapes
change the stiffness and the weight, and check once more.

The **Check** tab runs the check on what the dialog holds; pick a row to see
its calculation. **Select Failing Beams** closes the dialog and selects them.
The calculation memory (File → Export → Calculation Memory) has a table of the
composite beams and each beam's checks, in English or Spanish.

# Limits
- The slab is not modelled for this: model the floor loads on the beams (Floor
  Load panels, or a deck slab that carries its load one way to them). The
  analysis takes the steel's inertia along the whole beam, so the moments of a
  continuous beam are those of a constant stiffness.
- The moment redistribution of Appendix 8 (8.2) is not applied.
- The development of the slab bars is yours to detail, and the cracking of the
  slab over the supports is not checked.
- Only the strong axis is checked, without axial force.
