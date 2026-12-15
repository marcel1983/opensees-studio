# Validation against the SEAOC Structural/Seismic Design Manual

The worked examples of the *2012 IBC SEAOC Structural/Seismic Design Manual*
(ASCE 7-10, AISC 341-10 / 358-10 / 360-10, ACI 318-11) rebuilt in OpenSees
Studio, with what the manual publishes beside what the program computes. Each
example is a script and its `.osmodel` in [`examples/`](../../examples/) (files `seaoc_*`)
and a test in `tests/integration/test_seaoc_*.py` that asserts the agreement
and pins each difference as an `xfail` with its reason.

Only numbers and page references of the manual are reproduced, never its text
or figures (it is copyrighted). The program implements later editions (ASCE 7-16
/ 7-22, AISC 341-16 / 358-22, ACI 318-19): where an edition changed a rule the
row says so instead of forcing agreement. Site parameters (SDS, SD1, S1, TL)
are entered as the manual gives them.

Status: ✓ agrees (within the manual's rounding) · ≈ differs for a known reason
(edition, rounding, an input the manual does not give) · ✗ the program computes
it differently and that looks wrong · — the program does not compute it.

## Vol. 3, Design Example 3: reinforced concrete special moment frame

Example: `examples/seaoc_v3_e3_rc_smf.py` (`seaoc_v3_e3_rc_smf.osmodel`), test:
`tests/integration/test_seaoc_v3_e3_rc_smf.py`. Page numbers are those of Vol. 3.

Seven-storey office (SS = 1.5, S1 = 0.60, Site Class D, SDS = 1.0, SD1 = 0.60,
R = 8, Cd = 5.5, W = 11,945 kips). The example analyses the frame on line A
in 2D with 52 % of the base shear (Table 3-4), cracked properties (0.70 Ig
columns, 0.35 Ig beams) and gives its displacements (Table 3-5), beam moments
(Table 3-7) and column forces (Tables 3-10 and 3-11). The model keeps the
example's joint and member numbers (N1-N48, M1-M82 of Figure 3-4), so the
tables can be compared member by member.

Three things the example's analysis used can only be read from its results;
the script's docstring gives the evidence and `build_frame()` can build each
alternative:

- the beams are the designed sizes of Table 3-9 (40x24 at floors 2-4, 36x24 at
  5, 34x18 at 6-roof), not the labels of Figure 3-5 (40x24, 34x24, 30x18), which
  make storeys 4 to 7 17-42 % more flexible than Table 3-5;
- the first-storey columns are 15 ft long: in Tables 3-10 and 3-11
  (Mbottom + Mtop) / V = 15 ft for all six of them (12 ft for the storeys above),
  so the grade beam axis is 1 ft below the first floor;
- the lateral load is about 3.6 % larger than Table 3-4: the column shears of
  Tables 3-10 and 3-11 add up to 1.035-1.04 times the storey shears of Table
  3-4 in every storey (the 1.04 torsion factor applied once more on the 52 %).

The rows below marked "with the example's load" scale `EQ X` (Table 3-4 as
printed) by that 1.036.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Fa, Fv (Site Class D) | 1.0, 1.5 (p. 75) | 1.0, 1.7 | ≈ | ASCE 7-16 Table 11.4-2 raised Fv for S1 ≥ 0.6; the example's SDS = 1.0, SD1 = 0.60 are entered as given |
| Ta = 0.016 hn^0.9 | 0.88 s (p. 75) | 0.881 s | ✓ | |
| Cs | 0.0852 (p. 78) | 0.0852 | ✓ | Eq. 12.8-3 governs |
| V | 1018 kips (p. 78) | 1018 kips | ✓ | |
| k | 1.19 (p. 78) | 1.19 | ✓ | |
| Fx, 2nd floor to roof | 33, 70, 110, 152, 182, 225, 246 kips (Table 3-2) | 33, 70, 110, 152, 182, 225, 246 | ✓ | |
| Frame base shear (52 % V) | 529.4 kips (Table 3-4) | 529.4 kips | ✓ | |
| δxe 2nd floor to roof | 0.444, 0.85, 1.245, 1.637, 2.034, 2.376, 2.608 in (Table 3-5) | 0.437, 0.839, 1.230, 1.619, 2.015, 2.358, 2.590 | ✓ | with the example's load, -0.7 % to -1.6 % |
| δxe under Table 3-4 as printed | same | 0.422 … 2.500 in | ≈ | -4 % to -5 %: the 3.6 % load difference |
| Drift DCR Cd Δ / 0.020 h, floors 2-roof | 0.73, 0.78, 0.75, 0.75, 0.76, 0.65, 0.44 (Table 3-5) | 0.71, 0.77, 0.75, 0.74, 0.76, 0.66, 0.44 | ✓ | with the example's load |
| Beam end moments, Table 3-7 (35 negative, 29 positive) | e.g. M48: -790 / +705 kip-ft | M48: -806 / +699 | ✓ | mean +2.3 % (negative) and +1.3 % (positive), largest 9 % at the roof beams; with the example's load |
| Column shears Vu, Tables 3-10/3-11 | e.g. M8: 111 / -113 kips | 112 / -113 | ✓ | mean -0.5 %, 31 of 34 within 5 %; with the example's load |
| Column moments Mu bottom / top | e.g. M8: 1076 / -596 kip-ft (comb. 5) | 1079 / -600 | ✓ | mean -0.4 % to -0.8 %, the largest differences (15-30 %) on small moments of roof and corner columns; with the example's load |
| Axial Pu of the interior columns, comb. 5 | M8, M15, M22: 598, 596, 595 kips | 610, 616, 616 | ✓ | +2 % to +3.5 % |
| Axial Pu of M1, M29, M36 | 17 and 554 (comb. 5), -137 (comb. 7) | 66, 621, -100 | ≈ | see below (xfail) |
| φMn of beams, column P-M diagrams, Mpr, Ve, joint shear | Tables 3-7 to 3-16 | — | — | not compared: the program designs to ACI 318-19 (Design → Concrete Frame Check); this example only validates the analysis |

**Why the axial loads of some columns differ.** Adding the two combinations of
Tables 3-10 and 3-11 removes the earthquake: Σ(P5 + P7) - 0.5 L over the six
base columns gives D = 1867 kips, while the beam loads of Table 3-3 over the
120 ft frame are 1991 kips (6 % more). The example also gives the columns next
to the ends ±22 kips of overturning axial force (M8, M29) where a centre-line
frame gives ±4, and the corner columns ±265 where it gives ±239. Interior
columns, whose axial load is mostly gravity, agree within 3.5 %; the axial
loads that are a small difference of gravity and overturning (M1 under
combination 5, M36 under combination 7) differ by tens of kips. The example
does not say which gravity loads reached its columns (live load reduction, the
grade beam's own weight); the moments and shears, which govern the design, are
not affected.

Edition notes: the example uses ASCE 7-10 and ACI 318-11. The ELF formulas used
here (Eq. 12.8-2 to 12.8-6, k, Ct = 0.016, x = 0.9) are unchanged in ASCE 7-16;
only the site coefficient Fv for S1 ≥ 0.6 changed (1.5 to 1.7, or a
site-specific study), which does not enter because SDS and SD1 are given.

## Vol. 3, Design Example 6: concrete diaphragm with a large opening

Example: `examples/seaoc_v3_e6_diaphragm.py` (`seaoc_v3_e6_diaphragm.osmodel`),
test: `tests/integration/test_seaoc_v3_e6_diaphragm.py`. Page numbers are those
of Vol. 3.

The manual analyses a four-storey building with a penthouse (Pasadena, special
reinforced concrete walls, R = 5, Ie = 1.5) in ETABS and then studies the
third-floor diaphragm, which has a 48 ft by 21.83 ft opening between grid lines
3 and 5 and A and B. The whole building cannot be rebuilt from the book: the
wall lengths, openings and penthouse are only drawn (Figures 6-1 to 6-6), the
member sizes are not given, and the storey weights are the program's output
(p. 196). So the comparison is limited to what is checkable:

- the ELF storey forces (Table 6-1), with the book's weights on a stick;
- the beam model of the diaphragm (Figure 6-10), with the book's loads;
- the semi-rigid model of the third-floor slab alone (Section 6), as
  `ShellMITC4` elements 7¼ in thick (E = 3605 ksi, ν = 0.2, no modifier,
  out-of-plane restrained, as p. 213 says), with the walls on A and D as rigid
  line supports in the direction of the load and the beam model's trapezoidal
  load (w1 = 14.21 klf at A, w2 = 2.41 klf at D, i.e. RA = 256, RD = 158
  kips with +5 % eccentricity) spread over the slab present at each y. The
  chord forces are section cuts through the 6 ft (grid lines 1, 8) and 4 ft
  (beside the opening, grid lines 3, 5) strips of Figure 6-23. The cut forces
  change by less than 1 % between 4 ft, 2 ft and 1 ft elements.

Book values of Section 6 are the integrated F22 of the cut before the Υ = 1.27
factor of Table 6-2.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Cs (Eq. 12.8-2, SDS 1.285, R/Ie = 5/1.5) | 0.3855 (p. 197) | 0.3855 | ✓ | ASCE 7-16 has the same Cs formulas as ASCE 7-10 |
| V = Cs W, W = 4541.5 kips | 1751 kips | 1751 kips | ✓ | |
| Fx PH / 4th / 3rd / 2nd / 1st (k = 1) | 381 / 516 / 411 / 296 / 148 (Table 6-1) | 381 / 516 / 411 / 296 / 148 | ✓ | within 1 kip |
| Fpx, Υ = Fpx / Fx (Table 6-2, Eq. 12.10-1) | 381 … 407 kips; Υ 1.00 … 2.75 | — | — | the program does not compute diaphragm forces Fpx (§12.10.1.1); ASCE 7-16/22 also offer §12.10.3, not in the book |
| Beam model reactions RA / RD | 256 / 158 kips (p. 202) | 256.1 / 158.1 | ✓ | frame with trapezoidal load, 1 ft elements |
| Beam model Mmax | 2614 k-ft (p. 204) | 2615 k-ft | ✓ | |
| Location of Mmax from A | 20 ft (p. 204) | 22 ft | ≈ | the shear of the book's own load is zero 22.1 ft from A; 20 ft is a slip in the book (xfail) |
| Beam model M at grid line C | 1961 k-ft (p. 207) | 1966 k-ft | ✓ | 0.3 % |
| Beam model without opening RA / RD / Mmax | 298 / 164 kips, 2936 k-ft at 21 ft (p. 213) | 298 / 164, 2935 k-ft at 22 ft | ✓ | |
| Shell slab, wall reactions A / D | 256 / 158 kips | 255.8 / 158.3 | ✓ | by construction (statics of the imposed load) |
| Shell slab without opening, chord at 1, 30 ft from A, 6 ft strip (Case 1) | 17.6 kips (p. 212) | 18.1 kips | ✓ | 3 %; the book gives no load for Case 1, the Case 2 beam load (RA 298, RD 164) is used |
| With opening, cut 1-1 (grid 1, 22 ft from A) | 17.6 T (p. 214) | 24.1 T | ≈ | see below; the book prints the same 17.6 as Case 1 |
| With opening, cut 2-2 (beside the opening at 3) | 39.0 C (p. 215) | 23.3 C | ≈ | see below |
| With opening, cut 3-3 (beside the opening at 5) | 28.6 T (p. 215) | 9.6 T | ≈ | see below |
| With opening, cut 4-4 (grid 8, 22 ft from A) | 11.1 C (p. 215) | 23.4 C | ≈ | see below |
| Signs of the four chords (T at 1 and 5, C at 3 and 8) | Figure 6-23 | same | ✓ | asserted |
| Chord at 1/C (6 ft strip) | 14.0 kips (p. 216, probably after Υ) | 17.7 kips (22.5 with Υ) | ≈ | not tested: the book does not say whether 14.0 includes Υ |

**Why the chord forces beside the opening differ.** The program's numbers are
those of the slab alone, supported on rigid wall lines, under a load whose
resultant is the book's (256 / 158 kips). In that model the slab still works
mainly as one deep beam spanning A to D: the chords at grid lines 1 and 8 carry
the same ~24 kips and the strips beside the opening bend less (23 and 10 kips
at 3 and 5). The manual's numbers come from the whole ETABS building, where the
third-floor slab also exchanges forces with walls that are continuous over the
storeys (the wall on A runs from 1 to 4, under the opening, and the walls on
grid lines 1 and 8 hold the chords at B-D), and its accidental torsion is the
building's. None of those walls are given with enough detail to model them. The
model is mesh-converged, so the difference is the boundary conditions, not the
discretisation. As a bound: holding grid lines 1 and 8 between B and D in Y
(rigid N-S walls) halves the chord forces at 1 and 8 (11-13 kips) and moves
about 37 kips from wall A to wall D, which shows how strongly these cut forces
depend on the walls the slab is attached to. The book's own conclusion (p. 216)
is the same: the hand calculation is conservative and the semi-rigid results
depend on the model; the program reproduces the hand calculation (beam model)
exactly.

Edition notes: the book uses ASCE 7-10 and ACI 318-08. The ELF formulas used
here (Eq. 12.8-2 to 12.8-6, k) are unchanged in ASCE 7-16. The diaphragm force
Fpx of §12.10.1.1 (and the alternative §12.10.3 of ASCE 7-16/22) is not
computed by the program.
