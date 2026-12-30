---
title: Design → Concrete Frame Check (ACI 318)
group: Design
summary: Reinforced concrete members: axial force and bending, shear, torsion, minimum steel.
see_also: design.live_load_reduction, define.concrete_section, design.concrete_design, design.steel_check
order: 480
---

Checks every frame member whose section is a **fibre section of concrete and
bars** — the Concrete Section Wizard's, the Section Designer's or any other — or
the elastic section the wizard made next to it (`<name> (elastic, …)`): the
reinforcement is read from the fibres, so the analysis can run on the cracked
elastic section while the design uses the bars. Stations, load sets and
combinations are those of Design → Steel Frame Check (25 stations, every
combination or every static case).

# Edition
**Edition** picks ACI 318-19 or **ACI 318-25**, for all the concrete design of the
project. What it changes in special walls and coupling beams is in Design → Concrete
Walls. Here 318-25 changes three things, all of them stricter:

- **φ of members with axial force** (21.2.2.3) — between `0.1 f'c Ag` and the balanced
  point `Pn,bal`, φ is at most the line from 0.90 to 0.65 (0.75 with spirals). It acts on
  sections with flanges or with more steel in one face, and in some columns.
- **Width of a beam of a special moment frame** (18.6.2.1) — at least the *larger* of
  `0.3 h` and 250 mm; 318-19 asks for the smaller.
- **Stirrups of perimeter beams** (9.7.7.1) — closed stirrups at no more than `d/2` along
  the beam and, over `2 h` from each support, at the least of `d/4`, 8 bar diameters, 24
  stirrup diameters and 300 mm (rows *Perimeter beam*). The program takes the beams around
  the outside of each floor of a 3D model, which beams and walls must close; the beams
  around an opening do not count. A plane model does not say which beams these are, and
  the report says that they were not checked.

Design → Concrete Reinforcement Design follows the same three.
318-25 is the edition of new projects. A project saved with concrete, footing or base
plate designs before it became the default stays on 318-19, and its results do not change.

# What it checks (ACI 318-19, SI expressions in consistent units)
- **Axial force and bending**: strain compatibility, εcu = 0.003 and the
  0.85 f'c stress block over a = β1 c (22.2), bars elastic-perfectly plastic,
  for a sweep of neutral-axis depths: the interaction curve about each axis. φ
  goes from 0.65 (tied) or 0.75 (spiral) to 0.90 with the net tensile strain
  (Table 21.2.2), and φPn,max = 0.80 φP0 (tied) or 0.85 φP0 (spiral). Each
  station's Mu is compared with φMn at its Pu, using the bars on the side the
  moment puts in tension.
- **The section's own shape**: the concrete is the patches the fibres come from
  (rectangles and quadrilaterals as polygons, a circular patch as an annular
  sector of 1024 chords per turn), so the depths are measured from the real face
  and the stress block covers exactly the concrete within a of it, whatever the
  fibre mesh. φMn and the interaction surface are found at each Pu by solving
  for the neutral axis between the sampled points, not read off a chord: within
  0.1 % of the closed forms for rectangles, T sections and circles, never above
  them by more. A fibre given on its own (an imported section) stays a point.
- **Biaxial bending**: Bresler's reciprocal load method above 0.1 f'c Ag, the
  linear load contour below. A T or L column takes its interaction surface instead: the
  neutral axis turns with the moment, so every direction and depth of it is computed and
  (Pu, Mu3, Mu2) is measured on that surface, as one check, *Flexure (biaxial)*.
- **Shear**: Vc = (0.17 λ √f'c + Nu/(6 Ag)) bw d when the stirrups reach
  Av,min = max(0.062 √f'c, 0.35) bw s / fyt (9.6.3.4), otherwise
  Vc = (0.66 λ λs ρw^(1/3) √f'c + Nu/(6 Ag)) bw d with the size effect λs
  (Table 22.5.5.1, √f'c ≤ 8.3 MPa there), Nu/(6 Ag) ≤ 0.05 f'c; Vs = Av fyt d / s
  (fyt ≤ 420 MPa, 22.5.3.3) with the
  stirrups given here (the same for every member), Vs ≤ 0.66 √f'c bw d, φ = 0.75.
  bw is the web of a T or an L (a section without its outline takes the gross
  area over the depth, and the member's notes say so); the shear along z of a column
  whose flange has bars and a hoop of its own takes the flange, bw = hf. A circular member takes
  the resultant of V2 and V3 with bw = D and d = 0.8 D (22.5.2.2), and the
  resultant moment.
- **Torsion** — below φ 0.083 λ √f'c Acp²/pcp, times √(1 + Nu/(0.33 Ag λ √f'c))
  with an axial force Nu (Table 22.7.4.1(a), √f'c ≤ 8.3 MPa), it is neglected.
  Above it the member needs closed stirrups with 135° hooks, taken as given here,
  and four ratios appear: the size of the section (22.7.7.1), the outer leg of the
  stirrups with its share of the shear plus At (22.7.6.1, θ = 45°), the
  longitudinal steel with Al besides what bending uses (9.5.4.3, Al,min of
  9.6.4.3), and the stirrup spacing, ph/8 and 300 mm (9.7.6.3.3). The outline of a
  T or an L counts the overhangs of 9.2.4.4; the stirrup is the one of the web.
  **Torsion** in the dialog says which kind it is. *Equilibrium*, the default,
  designs for all of it. *Compatibility* reduces it to φTcr (22.7.3.2): for a
  member that only twists because the floor it holds turns, and can shed that
  torsion to the rest of the structure once cracked.
- **Beams** (Pu < 0.1 f'c Ag in every load set): As,min (9.6.1.2) and
  εt ≥ 0.004 (9.3.3.1), for each sense of bending with bars on its tension side.
- **Columns** (the others): 0.01 Ag ≤ Ast ≤ 0.08 Ag (10.6.1.1).

**One set of formulas.** The limits are evaluated with the code's SI formulas in
every unit system (√f'c in MPa, 420 MPa, 8.3 MPa), so a ratio never depends on the
unit system; the inch-pound formulas of ACI 318 give values that differ by a percent
or two. The check's notes say so.

A member whose bars were designed by Design → Concrete Reinforcement Design is
checked with those bars (its section shows *(designed bars)*): at each end and
in the middle of a beam with the bars of that zone and the stirrups of the end
zones or of the middle, a column with its layout and ties. The minimum steel of
9.6.1.2 applies only to a face the member puts in tension, and not where φMn
is at least 4/3 of the moment (9.6.1.3).

With **Frame system** set to *Special moment frame (Chapter 18)* every member
is also checked against Chapter 18 (rows starting *SMF*: dimensions, how far a beam
wider than its column goes past it, steel
ratios, the moment rules of 18.6.3.2, hoop spacing, confinement Ash, capacity
shear of beams and columns), and every beam-column joint gets the strong
column ratio 1.2 ΣMnb/ΣMnc (18.7.3.2), the joint shear Vj/φVn with φ = 0.85
and γ of Table 18.8.4.3 (18.8.4), and 20 db ≤ hc for beam bars through an
interior joint (18.8.2.3). The joints are listed in the calculation memory.

A circular column is checked with the volumetric ratio ρs of its hoops or spiral
(Table 18.7.5.4) instead of Ash, and with at least six bars (18.7.4.2). In its joints
it counts as a square of the same area, hc = 0.886 D (R15.5.2.2). A T or L column
is confined as two rectangles, its web and its flange. Circular beams are
not checked against 18.6, and the report says so.

A beam wider than its column may go past it on each side by the smaller of c2 and 0.75 c1
(18.6.2.1(c)), c1 being the side of the column along the beam and c2 the one across it.
The text of 318-25 prints 0.7 c1, and that edition uses it. The beam is taken as centred
on the column.

# Slender columns
With **Slenderness** set to *Magnify the column moments*, the default, columns carry
their second-order moments by moment magnification (6.6.4):
- **Sway of the storey.** The moments and shears of the loads that push a storey
  sideways (a drift over lc/1500, and every response spectrum) grow by δs = 1/(1 − Q),
  Q = ΣPu Δo/(Vus lc) (6.6.4.4.1). A storey with Q ≤ 0.05 is nonsway and does not
  change. The beams that meet the columns get the same δs (6.6.4.6.3). *Storey sway*
  is δs/1.5: over 1, run the cases with **P-Delta** (6.6.4.6.2). A case that already
  has P-Delta is not magnified for sway.
- **Bow of the column.** When lu/r > 34 + 12 M1/M2 ≤ 40, the moments grow by
  δ = Cm/(1 − Pu/0.75 Pc) and M2 is at least Pu (15 mm + 0.03 h), about one axis at a
  time. k = 1 (6.6.4.4.3), and (EI)eff is the larger of 0.4 Ec Ig and 0.2 Ec Ig + Es Ise
  over 1 + βdns. *Critical load* is Pu/0.75 Pc, and *second-order moment* the limit of 1.4
  times the first-order moment (6.2.5.3).

ΣPu, Vus and Δo come from the analysis, so the model should have the cracked stiffness of
6.6.3.1.1, as the wizard's elastic section does. When shell walls share the storey,
define the storeys (Define → Storeys) so that their part is counted. A column drawn in
pieces is one column when nothing else meets it at the joints between them.
**Sustained load ratio βdns** is 0.6 unless you know a better value.

# Development and splices
Only members with **designed bars** are checked, because a section does not say where its
bars end. The checks use the whole fy:
- **Hook in the end column.** The 90° hook of a beam's bars where the beam ends in a
  column: ldh of 25.4.3.1, or of 18.8.5.1 in a special moment frame, against the depth of
  the column less the cover. In an ordinary frame only a face in tension there counts.
  With 318-19 bars at less than 6 db take ψr = 1.6: larger columns or smaller bars help.
- **Bottom bars at the inflection point.** ld ≤ Mn/Vu + max(d, 12 db) (9.7.3.8.3).
- **Column bars in the roof joint.** Their hooks against the depth of the deepest beam.
- **Bond splitting** (*SMF column*). 1.25 ld ≤ lu/2, or ties with Ktr ≥ 1.2 db
  (18.7.4.3).

A note tells when a lap (class B, 1.3 ld) does not fit in a column. The bars added over a
support or in the middle of a beam need no check: the drawings and the bending schedule cut
them at least ld past the section that needs them. The bars that enter a footing are checked
in Design → Footings.

# Limits
Deflection and crack control are in
Design → Concrete Deflection and Cracking. **Show ratios on model** paints the members by their governing ratio;
right-click a member there to preview, print or export its design calculation
(see Display Steel Ratios on Model).
Verified on a simply supported beam (flexure and shear by hand, Verification
Manual D-12) and the balanced point of a column (unit tests).
