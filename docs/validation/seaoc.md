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

## Vol. 4, Design Example 1: steel special moment frame (RBS)

Six-storey San Francisco office of Vol. 4 Appendix 1 (W = 7231 kips, SDS = 1.0,
SD1 = 0.6, SDC D). Models: `seaoc_v4_e1_smf` (the 3D building: four moment
frames, leaning gravity columns, rigid diaphragms) and `seaoc_v4_e1_smf_line1`
(the frame on line 1 in 2D, because the AISC 341 joint checks run on 2D
frames). Inputs the manual does not give and the models assume are listed in
the scripts' docstrings.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Ta = 0.028 hn^0.8 | 0.86 s (p. 4) | 0.86 s | ✓ | |
| Cs | 0.087 (p. 8) | 0.0872 | ✓ | Eq. 12.8-3 governs in both |
| V | 631 kips (p. 8) | 630.6 kips | ✓ | |
| k | 1.18 (p. 10) | 1.18 | ✓ | |
| Fx, 2nd floor to roof | 27, 62, 101, 142, 185, 114 kips (Table 1-4) | 27.6, 62.5, 100.8, 141.6, 184.2, 114.0 | ✓ | the manual rounds |
| Tx, Ty of the model | 1.35 s, 1.64 s (p. 13) | 0.889 s, 1.073 s | ≈ | see *Why the periods and drifts differ* below |
| Drift ratio Cd Δe / h, largest | 0.016 X, 0.018 Y (Table 1-9) | 0.0099 X, 0.0122 Y | ≈ | the same reason; both < 0.020 |
| Seismic forces, 4th-storey column at C, line 1 | V = 66 kips, M = 5559 kip-in (p. 21) | V = 65.7 kips, M = 5180 kip-in (top) | ✓ | case `EQ X +e` (V = 631 kips); M differs 7 % (the manual's section is not stated exactly) |
| Seismic forces, 5th-floor beam C-D, line 1 | M = 3208 kip-in at the face, V = 17.8 kips (p. 17) | M = 3452 kip-in at the face (3812 at the centre line), V = 21.2 kips | ≈ | +8 % on M, +19 % on V |
| Stability coefficient θ, largest | 0.03 X, 0.04 Y (Table 1-9) | 0.025 X, 0.037 Y | ≈ | P = DEAD + LIVE of Appendix 1 (the manual does not say which load) |
| θmax = 0.5 / (β Cd) | 0.091 | 0.091 | ✓ | |
| Torsional irregularity 1a/1b | none, δmax/δavg ≤ 1.18 (Table 1-2) | none, 1.05 | ✓ | |
| Reentrant corner irregularity (type 2) | exists, 20 % and 25 % (p. 6) | — | — | plan types 2 to 5 are not evaluated |
| Redundancy ρ | 1.0 both ways (p. 9) | 1.0 | ✓ | 12.3.4.2 b |
| W30x132 φMp, φVn | 19,680 kip-in, 559 kips (pp. 19-20) | 559 kips (φVn) | ✓ | |
| b/2tf limit (highly ductile) | 5.27 ≤ 7.22 (AISC 341-10, p. 17) | ratio 0.76 | ≈ | the program's limit is 6.9 (it takes Ry Fy, a later edition) |
| RBS Sh = a + b/2 | 19 in (p. 22) | 19 in | ✓ | a = 7, b = 24, c = 2.38 in |
| Z_RBS | 298 in³ | 297.5 in³ | ✓ | |
| Mpr = Cpr Ry Fy Z_RBS | 18,849 kip-in | 18,819 kip-in | ✓ | the manual rounds Z_RBS |
| Mpe = Ry Fy Zx | 24,035 kip-in | 24,035 kip-in | ✓ | |
| Shear at the hinge V_RBS | 140 kips (p. 23) | 116.9 kips | ✗ | the program divides 2 Mpr by L − 2 Sh (centre line, 322 in); AISC 358 uses the distance between hinges L − dc − 2 Sh (288 in) and adds the gravity shear |
| Mf = Mpr + V_RBS Sh | 21,509 kip-in | 21,040 kip-in | ✗ | from the shear above |
| Continuity plates at C, 5th floor | required, tcf = 1.28 < 1.74 in (p. 25) | required | ✓ | the program's limit is 1.94 in (0.6 √bbf) and its plate 0.75 tbf two-sided (341-10: tbf); its limit formula is to be checked against the text |
| Strong column - weak beam ΣM*pc / ΣM*pb | 2.03 (p. 30) | 1.80 | ≈ | the manual projects the column moments to the beam centre line; both > 1 |
| Panel zone strength φRv | 870 kips (p. 28) | 778.6 kips | ✗ | the program uses φ = 0.90 (AISC 360 J10.6); AISC 341 E3.6e takes φv = 1.0 (778.6 / 0.9 = 865) |
| Panel zone demand Ru | 1034 kips (p. 28) | 180 kips | ✗ | the program takes the analysis moments at the faces; AISC 341 E3.6e takes ΣMf projected from Mpr. The manual needs doubler plates; the program says OK |
| AISC 341 E3.4a / E3.6e in a 3D model | — | — | — | the joint checks run on 2D frames only |

### Why the periods and drifts differ

The forces agree and the displacements do not, by the same factor in both
directions. With the sizes of Figure 1-2, fixed bases and centre-line members
the model is about 2.3 times as stiff as the manual's:

- the manual's own drift table is consistent with its periods (a Rayleigh
  quotient of Table 1-9 with the storey weights gives Tx = 1.347 s), so its
  periods and drifts come from one model;
- dividing E by 2.3 in every member gives Tx = 1.348 s and Ty = 1.628 s, the
  manual's 1.35 s and 1.64 s; a uniform factor leaves the distribution of the
  forces unchanged, which is why the member forces above agree;
- pinned bases alone give 1.13 s and 1.37 s, and change the column moments.

So the manual's analysis model had some uniformly softer property that it
does not publish (member sizes on lines A and F "vary", p. 2; the model is
described only as "linear elastic"). The program's analysis is not what
differs: the same frame gives the manual's numbers once its stiffness is.

Not compared: member forces of the manual's computer model (pp. 17 and 21),
which depend on its unpublished gravity framing; the continuity-plate welds;
the lateral bracing of the beams.

## Vol. 4, Design Example 2: special concentrically braced frame (SCBF)

The braced frame on line 1 of the same building (three bays B-E, two-storey X
braces, round HSS braces, W18x50 beams, W12 columns), model
`seaoc_v4_e2_scbf` in 2D, loaded with the frame forces of Table 2-2. The
library has no HSS7.625x0.375, so storeys 1, 2 and 5 use HSS7.500x0.375 (1.5 %
less area). The braces' design length is the kL of Table 2-6 (about 16 ft of
the 19.2 ft work-point length).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Brace force by storey, 1st to 6th | 208, 198, 176, 142, 191, 72 kips (Table 2-4) | 209, 198, 176, 144, 187, 76 (mean of the storey's braces) | ✓ | |
| Split between the two braces of an X | equal | e.g. 126 / 162 kips in storey 4 | ≈ | the continuous beam at the intersection takes part of the unbalanced vertical force; the manual assumes equal braces |
| Column forces with Ω0, storeys 1-2 (B/E, C/D) | 646, 316 kips (Table 2-10) | 639, 325 | ✓ | 2 × the analysis |
| The same at the base | 906, 576 kips | 907, 579 | ✓ | |
| The same, storeys 3-4 | 178, 152 kips | 157, 126 | ≈ | the manual sums equal brace forces (Table 2-4); the model's braces split unequally (row above) |
| φPn of HSS7x0.375, kL/r = 82 | 183 kips (Table 2-6) | 182.3 kips | ✓ | |
| Expected strengths of HSS7x0.375: Ry Fy Ag, 1.14 Fcre Ag | 429, 275 kips (Table 2-7) | 428.7, 274.2 kips | ✓ | `expected_brace_strength` with Fy = 42 ksi, Ry = 1.4 |
| Post-buckling strength, HSS7x0.375 | 72 kips (Table 2-7) | 82.3 kips | ≈ | 0.3 × 275 = 82 as the manual's own text says; its table prints 0.3 Fcre Ag |
| Ry Fy Ag used by the capacity design | 429 kips | 401 kips | ✗ | the capacity design takes Fy and Ry of the global design settings (50 ksi, 1.1), not those of the brace's grade (A500 Gr. B: 42 ksi, 1.4). The member check itself does use Fy = 42 |
| Capacity-design forces of columns and beams | two mechanism conditions, Tables 2-8 to 2-11 (column B/1: 646 kips, design 903 with gravity) | every seismic force × 5.31 | ✗ | the program amplifies the whole seismic case by the largest Ry Fy Ag / analysis force of any brace (here the lightly loaded 6th-storey brace). It is conservative: exterior columns of storeys 1-2 and four beams come out NG (ratios up to 4.4) where the manual's sizes work |
| Round HSS wall, D/t | 21.8 ≤ 0.038 E/Fy = 26.2 (p. 53) | ratio 21-23, NG | ✗ | the limit of D1.1a case 3 is linear in E/(Ry Fy); the program applies 0.038 √(E/(Ry Fy)) = 0.95 |
| Column flanges b/2tf, W12x45 and W12x40 | not checked | 7.0 and 7.8 against 6.89, NG | ≈ | the program's limit takes Ry Fy (later edition); 341-10 gives 0.30 √(E/Fy) = 7.22, which W12x40 exceeds too |

Not compared: beam design under the unbalanced brace forces (pp. 55-58), the
brace-to-gusset connection (pp. 63-71); the program's gusset check needs the
gusset geometry, which the example takes from its own figures.

## Vol. 4, Design Example 3: buckling-restrained braced frames (BRBF)

The same building with seven one- and two-bay inverted-V BRB frames
(Figure 3-1), model `seaoc_v4_e3_brbf` in 3D: the braced frames only, on rigid
diaphragms, with the BRBs as trusses of area Keff Asc (Keff = 1.43, p. 91) and
the core areas of line 4 in every frame (Table 3-9). Beams W18x65 at every
level and the columns of Table 3-11; joints fixed, bases pinned (p. 91).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Cs, V, k | 0.101, 730 kips, 1.12 (pp. 78-80) | 0.1014, 732.9 kips, 1.12 | ✓ | Ta = 0.74 s |
| Fx, 2nd floor to roof | 35, 75, 118, 164, 210, 128 kips (Table 3-4) | 34.7, 75.5, 118.9, 164.1, 210.7, 128.9 | ✓ | |
| Displacement at line 1, EQ X +e, 2nd floor to roof | 0.18, 0.36, 0.55, 0.76, 0.97, 1.10 in (Table 3-2) | 0.20, 0.41, 0.62, 0.86, 1.08, 1.22 | ≈ | +8 to +13 % |
| Displacement at line 5, the same | 0.22, 0.44, 0.68, 0.94, 1.19, 1.35 in | 0.24, 0.49, 0.75, 1.03, 1.30, 1.46 | ≈ | +8 to +11 % |
| δmax / δavg at the roof | 1.10 | 1.09 | ✓ | no torsional irregularity |
| Elastic storey drift, line 4, 1st to 6th | 0.23, 0.26, 0.26, 0.28, 0.27, 0.17 in (Table 3-12) | 0.23, 0.24, 0.25, 0.27, 0.26, 0.15 | ✓ | |
| Brace force, line 4, 1st to 6th | 159, 151, 135, 109, 72, 30 kips (Table 3-13) | 165, 151, 136, 107, 71, 27 | ✓ | |
| Tx, Ty | 0.97 s, 0.87 s (p. 76) | 0.868 s, 0.725 s | ≈ | see below |
| Largest drift ratio Cd δ / h | 1.4 / 144 = 0.010 (p. 92) | 0.009 | ✓ | |
| Redundancy ρ | 1.0 both ways (12.3.4.2 a, Table 3-3) | 1.3 in X, 1.0 in Y | ≈ | the program checks only 12.3.4.2 b (two perimeter bays), and X has one braced bay per side; (a) needs the brace-removal analysis the manual made. The ρ override sets 1.0 |
| Reentrant corner irregularity | exists (p. 76) | — | — | plan types 2 to 5 are not evaluated |
| BRB core area, adjusted strengths ω, β, core strain | Tables 3-9, 3-10, 3-13 | — | — | the program has no BRB design (only R, Ω0, Cd) |

**Periods.** The displacements agree within about 10 % and the model is, if
anything, the more flexible of the two, yet its periods are shorter than the
manual's. The manual's periods do not follow from its own displacements: a
Rayleigh quotient of Table 3-2 (average of lines 1 and 5) with the floor
weights and the forces of Table 3-4 gives T = 0.83 s in X, not 0.97 s, and the
same quotient on the model's displacements gives its own 0.87 s. The manual
says its periods are those of the "final design"; they cannot be reproduced
from the data it gives.

Not compared: the beam and column checks (pp. 85-91), which use capacity forces
from the BRB adjusted strengths; the brace connections.

## Vol. 4, Design Example 4: special plate shear wall (SPSW)

Wall 5D (one bay of 15 ft, storeys of 12 ft 8 in) as the 2D tension-strip
model the manual uses for its deflections (p. 133), model `seaoc_v4_e4_spsw`:
ten 45° strips per panel of area 20.75 in × t_eff (perforated plates, Eq. F5-4),
the VBEs and HBEs of Figure 4-15, fixed joints and bases, loaded with the
wall's storey forces of Table 4-5. Only the strips in tension under the load
are modelled (the strip model gives compression strips no stiffness).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Base shear on wall 5D | 207 kips (Table 4-5) | 206 kips | ✓ | the table rounds the storey forces |
| Elastic deflection, 2nd floor to roof | 0.28, 0.64, 1.06, 1.49, 1.92, 2.26 in (Table 4-13) | 0.22, 0.54, 0.90, 1.28, 1.64, 1.92 | ≈ | the model is 15 to 22 % stiffer; see below |
| Largest drift Cd δxe | 2.58 in ≤ 3.04 (p. 134) | 2.22 in | ✓ | both within 0.020 hsx |
| T of the final design | 0.92 s (p. 105) | 0.909 s | ✓ | a quarter of the floor mass on the wall |
| Web plates, HBE and VBE capacity design (Tables 4-6 to 4-12) | | — | — | the program has no SPSW design |

**Deflections.** The manual does not publish its strip model beyond the strip
width, angle and effective thicknesses: the end conditions of the strips and of
the VBE bases, and whether it took clear or centre-line dimensions, are not
given. Its deflections are also not those of its period: a Rayleigh quotient
of Table 4-13 with a quarter of the floor weights gives 0.99 s, against the
0.92 s it reports (the program's model gives 0.91 s both ways). Pinned VBE
bases bring the 1st storey drift to 0.30 in (manual 0.28) and the roof to
2.01 in, with T = 0.94 s.

## Vol. 4, Design Examples 8 and 9: column base plates

Models `seaoc_v4_e8_smf_base` and `seaoc_v4_e9_brbf_base`: a W14x211 column
with the base plate of each example saved in Design → Base Plates, and static
cases whose base reactions are the manual's factored demands. The program's
check is AISC Design Guide 1 with ACI 318-19 Chapter 17 anchors.

**Example 8, SMF base** (Pu = 142 kips, Mu = 1155 kip-ft, Vu = 358 kips;
plate 32 × 32 × 2 3/4 in, eight 2 in F1554 Gr. 55 rods at f = 12 in).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| fp(max) with A2/A1 = 2.25 | 3.315 ksi (p. 259) | 3.315 ksi | ✓ | |
| e, Y, Tu (DG1 large moment) | 97.6 in, 5.85 in, 478.62 kips (pp. 259-260) | 97.6 in, 5.85 in, 478.7 kips | ✓ | |
| Rod tension / φRn | 120 / 133 kips (p. 261) | 0.903 | ✓ | |
| tp, compression side | 3.42 in (p. 262) | 3.416 in | ✓ | |
| tp, tension side | 2.56 in (p. 262) | 2.46 in | ≈ | DG1 3rd ed.: x = f − 0.95 d / 2 (program); the manual takes f − d/2 + tf/2 |
| Plate 2 3/4 in | adopted: tension side only, from tests (p. 262) | ratio 1.24 | ≈ | the program follows DG1, which takes the larger side |
| Shear 358 kips | friction (μ = 0.45) + rods, and a shear lug (pp. 264-269) | — | — | the program checks friction (μ = 0.55) or the rods; no shear lug |
| Anchorage | strut-and-tie with anchor plates (pp. 272-278) | ACI breakout NG | — | the program has only the ACI 318 Chapter 17 breakout of cast-in rods, without anchor reinforcement |

**Example 9, BRBF base** (pinned; compression 1656 kips, uplift 802 kips;
plate 28 × 22 × 2 1/2 in, six 1 1/2 in F1554 Gr. 105 rods at f = 10 in).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| tp under 1656 kips (concentric) | 2.26 in (p. 287) | 2.261 in | ✓ | |
| Rod tension | 802 / 6 = 133.6 kips (p. 292) | 401 kips per row of three | ✓ | |
| Plate bending over the rods | σ = 25 < 50 ksi (p. 292) | tp,req 2.03 in < 2.5 | ✓ | |
| Rod strength, 1 1/2 in Gr. 105 | 0.9 Fy As = 133 kips (p. 292) | φNsa = 124 kips, ratio 1.08 | ≈ | ACI 318 17.6.1 (0.75 × 0.75 Ab × futa); the manual's 0.9 Fy As is not the ACI rule |
| Breakout | not applicable: reinforcement engages the rods; punching 1245 > 802 kips (p. 294) | ratio 2.0 | — | anchor reinforcement is not modelled |
| Horizontal force 288 kips | HSS strut and slab dowels (p. 290) | — | — | not a base-plate check |

## Vol. 4, Design Example 7: steel deck diaphragms

Most of Example 7 is outside the program: the diaphragm forces Fpx of ASCE 7
12.10.1 (Tables 7A-2 and 7B-1), the diaphragm shears, chord and collector
forces worked by hand on the floor plan, and the deck and fastener capacities
of the SDI tables. What the program does compute is the strength of the
collector W18x46 on grid 4 at the 2nd floor of Example 7B (no example model;
`tests/unit/test_seaoc_v4_e7_collector.py`).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Composite φMn, b = 90 in, ΣQn = 264 kips | a = 1.15 in, 549.6 kip-ft (p. 253) | 1.15 in, 538.4 kip-ft | ✓ | the manual interpolates AISC Manual Table 3-19 |
| Axial φPn, braced at mid-span | 262 kips, constrained-axis torsional buckling (p. 252) | 157 kips, minor-axis buckling over 15 ft | ≈ | the program has no constrained-axis buckling (top flange held by the deck), so it is conservative |
| H1-1a with Pu = 82.5 kips, Mu = 141.6 kip-ft | 0.54 (p. 253) | 0.76 | ≈ | from φPn above |
| Fpx, diaphragm shear, chords, deck capacity | Tables 7A-2, 7B-1 and the SDI tables | — | — | not computed by the program |

## Vol. 5, Design Example 1: seismically isolated building (LR and FP)

Six-storey SCBF office on 32 isolators, W = 11,770 kips, SDS = 1.0, SD1 = 0.6,
SM1 = 0.9 (Appendix, pp. 139-143). The program has isolator elements
(`elastomericBearingPlasticity`, `singleFPBearing`) but not the ASCE 7 Chapter
17 procedure (the damping coefficients B, the iteration on DD and DM, the
minimum forces and their reductions), and the manual's response history
analyses use seven PEER records whose scaled files it does not publish. So
what is compared is what the program can compute from the data the example
gives: the bearings' hysteresis loops and the linear isolation system of the
code-minimum calculation. The superstructure's members are not published
either; the models are a rigid floor on the bearings (its fixed-base period,
0.53 s on p. 44, is a fifth of the isolated one). Models: `seaoc_v5_e1_lrb`
(lead-rubber), `seaoc_v5_e1_fp` (friction pendulum) and `seaoc_v5_e1_effective`
(the lead-rubber system with each bearing's effective stiffness).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| LR composite at Δ = 17 in: Keff, EDC | 160.0 k/in, 41,456 k-in (Table 1-1) | 159.8 k/in, 41,440 k-in | ✓ | cycle of the floor through ±17 in on 8 LRB + 24 NR |
| LR effective damping at 17 in | — | 14.3 % | | EDC / (2π Keff Δ²) of the composite; the manual's 15 % is the target |
| LR upper bound at 13.5 in: Keff, EDC | 213 k/in, 36,304 k-in (Table 1-9) | 213.4 k/in, 36,308 k-in | ✓ | |
| LR lower bound at 13.5 in: Keff, EDC | 145 k/in, 24,768 k-in (Table 1-10) | 145.1 k/in, 24,781 k-in | ✓ | |
| FP test loop, μ 0.084 at DD = 8 in: F/W, k, ED | 0.128, 0.0160 k/in, 2.40 k-in per kip (Fig. 1-12, p. 47) | 0.1285, 0.01606, 2.38 | ✓ | equal-area bilinear TFP of pp. 20-21, 37-38 |
| FP test loop, μ 0.076 at 8 in | 0.120, 0.0150, 2.20 | 0.1209, 0.01511, 2.18 | ✓ | |
| FP test loop, μ 0.084 at DM = 15 in | 0.170, 0.0113, 4.64 (Fig. 1-13) | 0.1722, 0.01148, 4.63 | ≈ | force +1.3 %: see below |
| FP test loop, μ 0.076 at 15 in | 0.162, 0.0108, 4.23 | 0.1645, 0.01097, 4.22 | ≈ | +1.5 % |
| FP kDmax of the system | 189 k/in (p. 47) | 190.1 k/in | ✓ | 0.0160 x 370 x 32 |
| Bispec sample bearing: μ, u*EQ | 0.0417, 0.718 in (p. 21) | 0.0417, 0.718 in | ✓ | the example script's formulas |
| Bispec sample: V at 21.1 in | 0.168 W (p. 22) | 0.172 W | ≈ | +2.2 %: see below |
| ETABS FP inputs (upper, lower): μ, initial stiffness | 0.097 / 0.069, 52 / 64 k/in (Table 1-18) | 0.097 / 0.069, 52 / 65 k/in | ✓ | the model's own elastic stiffness is μ W / u*EQ (OpenSees adds W / R in parallel) |
| TD with kDmin = 172.8 k/in | 2.60 s (p. 46) | 2.64 s | ✓ | Eq. 17.5-2 with these kDmin and W gives 2.64 s: the manual rounds |
| DD (spectrum / BD = 1.38) | 11.3 in (p. 46) | 11.22 in | ✓ | response spectrum along X |
| TM, DM (kMmin = 150.2, BM = 1.20, SM1 = 0.9) | 2.8 s, 20.8 in | 2.83 s, 20.77 in | ✓ | |
| Base shear at DD | Vb = kDmax DD x 0.9 = 1942 kips (p. 47) | 1940 kips | ≈ | the spectrum analysis gives kDmin DD; Eq. 17.5-7 takes kDmax DD (2158 kips) and §17.6.4.1 reduces it by 10 % |
| Torsion DTD / DD at a corner, e = 90 in | 1.15 (Eq. 17.5-5, 12.8 / 11.1, p. 47) | 1.10 | ≈ | the equation spreads the stiffness over a b x d rectangle; the model has 32 bearings in a cross, the lead-rubber ones at the perimeter |
| Response history results (Tables 1-19 to 1-27: isolator loads, displacements, base shears, uplift) | | | — | the scaled records are not published |
| Isolator gravity loads (1.4D: 634, 316 kips) | | | — | the superstructure's framing weight is not published |

### Why the friction pendulum forces are slightly higher

The manual's bilinear loop is a straight line after sliding, F = (μ + D / R) W.
OpenSees' `singleFPBearing` gives 0.6 % more at 8 in, 1.5 % more at 15 in and
2.2 % more at 21 in: the excess grows with the displacement. A bare openseespy
script with the same element gives the same force to the last digit, so it is
the element's formulation, not the program's model; the energy per cycle, which
the effective damping comes from, agrees within 1 %.

## Vol. 5, Design Example 2: SMF with viscous dampers

The six-storey 120 x 150 ft office of Vol. 4 with a strength-only steel SMF
(Tables 2-4 and 2-5) and four linear fluid viscous dampers per storey and
direction (Tables 2-8 and 2-9); seismic weights of Table 2-2 (6826 kips). Model
`seaoc_v5_e2_smf_dampers`: centre-line frames fixed at the base, rigid
diaphragms, dampers as trusses with a `Viscous` material (no stiffness). The
program does not implement ASCE 7 Chapter 18 (B factors, the first and residual
mode procedure); the comparison is of what its analyses give for the same
frame and dampers. The response history analyses of Section 7 are not
compared: the manual's three spectrum-matched record pairs are not published.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| ELF: T, k, V | 1.20 s, 1.35, 320 kips (pp. 64-66) | 1.20 s, 1.35, 320 kips | ✓ | V = 0.75 Cs W (Eq. 18.2-2) entered as R / 0.75 |
| Fx, 2nd floor to roof | 11, 29, 49, 72, 97, 62 kips (Table 2-2) | 11.4, 28.6, 49.0, 72.0, 96.9, 62.0 | ✓ | |
| Deflection under fi (1 kip at the roof), roof (X, Y) | 0.123, 0.054 in (Table 2-11) | 0.118, 0.053 in with P-Delta; 0.102, 0.050 in without | ✓ | with P-Delta every floor is within 4 % or the manual's last digit: the manual's model includes P-Delta under the seismic weight |
| T1 by Eq. 18.5-5 (X, Y) | 3.12 s, 2.05 s (Table 2-11) | 3.11 s, 2.05 s (with P-Delta); 2.88 s, 1.98 s (without) | ✓ | |
| Modal periods (X, Y) | 3.14 s, 2.07 s (p. 90) | 2.89 s, 1.99 s | ≈ | the program's modal analysis has no geometric stiffness |
| First mode shape, 2nd floor to roof | 0.09, 0.27, 0.49, 0.71, 0.88, 1.00 (Table 2-12) | 0.094, 0.281, 0.494, 0.709, 0.883, 1.000 | ✓ | |
| First-mode damping of the dampers (X, Y) | 25 %, 12 % (Table 2-14) | 24.9 %, 12.4 % | ✓ | free vibration from the fi shape, no inherent damping, logarithmic decrement over one period |
| Design roof displacement D1D (X, Y) | 15.0 in, 12.8 in (Table 2-19) | 12.9 in, 11.6 in | ≈ | design spectrum / B1E (1.81, 1.40); Eq. 18.4-12 takes the linear mode of Eq. 18.5-3 (Γ1 φroof = 1.48) and the P-Delta period; the computed modes give Γ1 φroof = 1.40 (X) and 1.39 (Y) and the first-order periods, which together are the 14 % and 9 % |
| Largest design drift ratio (X, Y) | 1.98 %, 1.68 % (Table 2-21) | 1.91 %, 1.73 % | ✓ | from the peak floor displacements; the manual's largest is at the 2nd storey (residual mode), the program's at the 3rd |
| Torsion δmax / δavg along Y | 1.06 (p. 64) | 1.10 | ≈ | the program's is static (the ELF with a 5 % torque); the manual's comes from its dynamic analysis with the mass shifted 5 %; both below 1.2 |
| W1, Γ1, ξ of the residual mode, B, Cs1, V1, Vr, damper forces (Section 6) | | | — | ASCE 7 Chapter 18 is not implemented; the hand calculation of the manual uses the inputs above |
| NLRHA drift ratios and member DCRs (Tables 2-35 to 2-39) | | | — | records not published |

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
