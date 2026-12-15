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

## Vol. 1 in short

Thirteen code-application examples of Volume 1 (ASCE 7-10 chapter 12) are rebuilt as
models whose analysis produces the manual's quantities: where the manual only
gives displacements or rigidities, the storey or wall stiffnesses are solved so
that the program's own ELF and ±e cases reproduce them, and the program's
storey checks then run on the result. Forces and displacements agree with the
manual in every example. What the program computes differently:

- ✗ **Algebraic average for Ax and the 1a/1b ratio** (Example 12, p. 35):
  `core.storey_checks._torsion` averages the absolute values of the two ends;
  when they move in opposite directions the manual (and ASCE 7) take the
  algebraic average. For δL = −0.40 in, δR = 1.80 in the program gives
  Ax = 1.86 instead of 3.0 (unconservative).
- ✗ **Code spectrum beyond TL** (Example 2): `target_to_case_spectrum`
  tabulates an ASCE 7 target only up to TL and the case holds the last value
  beyond it, so a mode with T = 10 s gets Sa = 0.0425 g instead of
  SD1 TL / T² = 0.0272 g (conservative).
- ✗ **Spectrum scale check and R/Ie in the scale factor** (Example 37): the
  check assumes the case's scale factor holds only the code scaling; with the
  elastic spectrum and Ie/R typed as the scale factor it asks for 1.0, and
  Apply would drop the R/Ie reduction.
- — Not computed: the drift limit divided by ρ (Example 44, typed by hand),
  the removal analysis of 12.3.4.2 a for ρ (Example 26), Ax applied to the
  eccentricity (Example 33, typed by hand), a base level above the lowest node
  for hn (Example 31), drift scaling of 12.9.4 (Example 37).
- ≈ Edition: ASCE 7-16 scales a response spectrum to 100 % of V, ASCE 7-10 to
  85 % (Example 37: 1.215 / 1.362 = 1.03 / 1.16 ÷ 0.85).
- Manual: the Example 34 table (p. 97) is not consistent with the centres of
  mass of p. 96; the model moves the centres of mass to reproduce the table.

## Vol. 1, Design Example 2: design response spectrum

ASCE 7 design spectrum with SDS = 0.55 g, SD1 = 0.34 g, TL = 8 s (pp. 3-5).
Model `seaoc_v1_e2_spectrum`: the spectrum as an ASCE 7-16 target spectrum, the
case spectrum the program makes from it, and ten independent one-degree-of-freedom
oscillators (100 kips each, stiffness chosen for T = 0.05, 0.12, 0.62, 0.75, 1,
1.5, 2, 4, 8 and 10 s) under a modal response spectrum case, so each
oscillator's peak displacement must be Sa g / ω² and its base shear W Sa. The
manual gives no structure; the oscillators are the model's assumption (a ground beam between their
fixed bases makes it one structure for Check Model and carries nothing).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| T0 = 0.2 SD1 / SDS | 0.12 s (p. 3) | 0.1236 s | ✓ | |
| Ts = SD1 / SDS | 0.62 s (p. 3) | 0.618 s | ✓ | |
| Sa at T = 0, 0.62, 0.75, 1, 1.5, 2, 4, 8 s | 0.22, 0.55, 0.45, 0.34, 0.23, 0.17, 0.09, 0.04 g (p. 4) | 0.220, 0.548, 0.453, 0.340, 0.227, 0.170, 0.085, 0.0425 g | ✓ | target spectrum, Eqs. 11.4-5 to 11.4-7 |
| Sa at T = 0.12 s | 0.55 g (p. 4) | 0.540 g | ≈ | 0.12 s is just below the exact T0 = 0.1236 s, on the rising branch; the manual rounds T0 |
| Sa at T = 10 s (target spectrum) | 0.03 g (p. 4) | 0.0272 g | ✓ | Eq. 11.4-7 |
| Oscillators up to TL: peak displacement, base shear | — | Sa g / ω² and W Sa within 0.1 % | ✓ | e.g. T = 1 s: 3.325 in, 34.0 kips |
| Response spectrum case at T = 10 s (beyond TL) | 0.03 g (p. 4) | 0.0425 g (base shear 4.25 kips instead of 2.72) | ✗ | see below |

### Why the spectrum case is wrong beyond TL

`target_to_case_spectrum` (`core/target_spectrum.py`) tabulates an ASCE 7 or
TBDY target only from 0.001 s to TL, and a response spectrum case clamps Sa
beyond the last period of its table. A mode with T > TL therefore gets
Sa(TL) instead of SD1 TL / T²: 56 % too much at 10 s here. The target spectrum
itself (`sa_at`, the plot) is right; only the case table stops at TL. It is
conservative, and it matters only for periods above TL (8 s here; tall or
isolated structures). Pinned as an `xfail` in
`tests/integration/test_seaoc_v1_e2_spectrum.py`.

## Vol. 1, Design Example 12: torsional irregularity 1a / 1b

The example gives only the elastic displacements of the two ends of a
three-storey SMF building under the design forces with accidental torsion
(p. 32). Model `seaoc_v1_e12_torsional_irregularity`: rigid floors on two
moment-frame lines L and R 100 ft apart, each a storey spring (a column held
against rotation at the floors, `k = 12 E I / h³`); the program generates the
ASCE 7 forces (`EQ X`, `EQ X ±e`, ±5 ft) and the stiffness of each line is set
so that `EQ X +e` drifts 1.00 / 1.20 in (L / R) in storey 1 and 0.20 / 0.70 in
in storey 2. Weights, storey heights, the spectrum and the third storey are
assumed (script docstring). SDC D, Cd = 5.5.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| δL,1, δR,1, δL,2, δR,2 (`EQ X +e`) | 1.00, 1.20, 1.20, 1.90 in (p. 32) | 1.00, 1.20, 1.20, 1.90 in | ✓ | by construction of the model |
| Δmax / Δavg, second storey | 0.70 / 0.45 = 1.55 (p. 33) | 1.556 | ✓ | |
| Irregularity, second storey | Types 1a and 1b (p. 34) | H1b | ✓ | |
| A2 = (δmax / 1.2 δavg)² | 1.04 (p. 34) | 1.043 | ✓ | |
| A1 | — (not computed) | 1.0 | | (1.20 / 1.32)² < 1, not less than 1.0 |
| δavg with ends moving opposite ways | algebraic, 0.70 in for δL = -0.40, δR = 1.80 in (commentary, p. 35) | 1.10 in (mean of the absolute values) | ✗ | see below |
| ρ | — | 1.3 | ✓ | 12.3.4.2: extreme torsional irregularity |

The storey checks also flag storey 1 as an extreme soft storey (V1b): that
follows from the example's displacements (storey 1 drifts more than twice
storey 2) and is not discussed by the example.

### Why δavg differs when the ends move opposite ways

The program takes δavg (Eq. 12.8-14) and Δavg (Table 12.3-1) as the mean of
the absolute values of the two ends. The manual's commentary says that when
one end moves backwards the average must be algebraic: for δL = -0.40 and
δR = 1.80 in, δavg = 0.70 in, so A = (1.80 / 0.84)² = 4.6, capped at 3.0;
the program gives δavg = 1.10 in and A = 1.86. For ends that move the same
way both readings agree. The test feeds the commentary's displacements to the
program's check and pins the difference as an `xfail`. Since the program's
value is lower (unconservative) in that case, this looks worth changing in
the program.

## Vol. 1, Design Example 18: soft storey, vertical irregularity types 1a and 1b

Five-storey concrete SMF in SDC D, first storey 12 ft, the others 10 ft, with
the elastic floor displacements under the ELF forces 0.71, 1.08, 1.45, 1.75 and
2.02 in (Figure 18-1, p. 44). Model `seaoc_v1_e18_soft_storey`: a shear stick
whose ELF case gives those displacements exactly. The manual gives neither the
weights nor the forces, only a triangular pattern, so the model assumes 1000
kips per floor and the program's ELF with T = 0.5 s (k = 1, forces proportional
to height); each storey's stiffness is the ELF storey shear over the manual's
storey drift. Design → Storey Seismic Checks then runs on it (Cd = 5.5).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Floor displacements δxe | 0.71, 1.08, 1.45, 1.75, 2.02 in (Fig. 18-1) | 0.71, 1.08, 1.45, 1.75, 2.02 in | ✓ | by construction of the model |
| Storey drift ratios, 1st to 5th | 0.00493, 0.00308, 0.00308, 0.00250, 0.00225 (Table 18-1) | the same | ✓ | |
| Exception 1 (drift ratio > 130 % of the storey above) | 1.60, does not apply (p. 46) | 1.60, does not apply | ✓ | |
| First storey against the storey above | drift ratios: 0.625 (1a yes, 1b no) | stiffness: K1/K2 = 0.563 (1a and 1b) | ≈ | see below |
| First storey against the three above | drift ratios: 0.586 (1a and 1b) | stiffness: 0.642 (1a and 1b) | ≈ | |
| Verdict, first storey | extreme soft storey, 1b (pp. 46-47) | V1b | ✓ | |
| Storeys 2 to 5 | regular (Tables 18-1, 18-2) | regular | ✓ | |
| Redundancy ρ | — | 1.3 | — | not part of the example; a 2D stick has no perimeter bays |

### Why the ratios differ but the verdict does not

Table 12.3-2 defines the soft storey by storey **stiffness**. The manual uses
the drift-ratio comparison it describes as equivalent (pp. 44-45); the program
computes the stiffness V/Δe of every storey from the ELF case. The two are the
same only when adjacent storeys carry the same shear. Here the first storey
carries 625 kips against 578 in the second, so its stiffness ratio (0.563) is
lower than its drift ratio (0.625) and it fails the 60 % test as well. Both
methods find an extreme soft first storey (1b), permitted in SDC D and
requiring a modal analysis by Table 12.6-1.

## Vol. 1, Design Example 26: redundancy factor ρ

One-storey concrete shear wall building, eight equal walls, two on each side
of a square plan (pp. 67-71). Models `seaoc_v1_e26_redundancy` and
`seaoc_v1_e26_redundancy_wall_c_removed` (the removal of 12.3.4.2 a): each wall
a storey spring of the same stiffness, in its own plane only, under the
program's ELF along Y with ±5 % eccentricity. Plan size (60 ft), stiffness
and weight are assumed; the percentages do not depend on them. SDC D.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Wall shares, all walls | 26.25 % / 23.75 % per wall, 1.25 % across (Fig. 26-2 a) | 26.25 / 23.75 / 1.25 % | ✓ | `EQ Y +e` |
| Line share, all walls | 52.5 % (p. 69) | 52.5 % | ✓ | |
| Wall shares, wall C removed | 42 % on D, 29 % on A and B, 6.5 % across (Fig. 26-2 b) | 42.0 / 29.0 / 6.5 % | ✓ | `EQ Y +e` |
| Stronger line, wall C removed | 62 % (p. 69) | 62.0 % | ✓ | the `-e` case |
| Increase on the worst wall, loss of strength (elastic method) | 1.6, 37.5 % (p. 69) | 1.600, 37.5 % | ✓ | from the two models' wall shears |
| Extreme torsional irregularity with C removed | none, 0.325 Rn / Ka extra at the edge (plastic mechanism, p. 71) | none, Δmax / Δavg = 1.18 | ✓ | different measures (plastic vs elastic with ±e), same verdict |
| Perimeter bays, 12.3.4.2 b | fewer than two (wall length 15 ft < height 18 ft) | 0 per side | ✓ | both fail condition b; the program does not count wall length / height |
| ρ | 1.0 by 12.3.4.2 a (p. 71) | 1.3 | ≈ | the program does not run the removal analysis of 12.3.4.2 a; its note asks the engineer to show Table 12.3-3 holds and set ρ = 1.0 in the settings, which the second model allows |

## Vol. 1, Design Example 30: seismic base shear

Five-storey steel SMF, SDC D, SDS = 0.45 g, SD1 = 0.28 g, Ie = 1, R = 8,
W = 1626 kips, hn = 60 ft, TL = 8 s, S1 = 0.21 g (pp. 80-82). Model
`seaoc_v1_e30_base_shear`: a cantilever storey stick (five storeys of 12 ft,
the weight shared equally between the floors, both assumptions) with the ELF
case the program computes, T being the program's approximate period for the
model's height. The stick is statically determinate, so the base shear it
carries does not depend on its notional section.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Ta = Ct hn^x | 0.74 s (p. 81) | 0.7404 s | ✓ | Ct = 0.0724 for metres |
| Cs, Eq. 12.8-2 | 0.0562 (p. 81) | 0.05625 | ✓ | |
| Cs, Eq. 12.8-5 minimum | 0.0198 (p. 81) | 0.0198 | ✓ | |
| Cs (Eq. 12.8-3 governs) | 0.047 (p. 81) | 0.0473 | ✓ | |
| V = Cs W | 76.4 kips (p. 82) | 76.9 kips (ELF) and as base reaction of the analysis | ✓ | the manual rounds Cs to 0.047 |
| k, storey forces | — | k = 1.12; 4.4, 9.6, 15.1, 20.9, 26.8 kips | — | not in the example |

## Vol. 1, Design Example 31: approximate fundamental period

Ta = Ct hn^x for five structures (pp. 83-86). The program's Ct are ASCE 7-16's
for hn in metres (0.0724, 0.0466, 0.0731, 0.0488), the manual's are for feet
(0.028, 0.016, 0.030, 0.020): the program converts the height, not Ct. Model
`seaoc_v1_e31_approximate_period`: structure 1 (steel SMF, 96 ft above grade,
22 ft basement) as a storey stick with its basement, eight storeys of 12 ft
assumed; the other four need only a height and a system.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| 1. Steel SMF, hn = 96 ft | 1.08 s (p. 83) | 1.078 s | ✓ | with hn typed in |
| 2. Concrete SMF, hn = 33 ft | 0.37 s (p. 84) | 0.372 s | ✓ | |
| 3. Steel EBF, hn = 44 ft | 0.51 s (p. 85) | 0.512 s | ✓ | |
| 4. Masonry shear walls, hn = 29 ft ("all other") | 0.25 s (p. 85) | 0.250 s | ✓ | |
| 5. Tilt-up, hn = 20 ft ("all other") | 0.19 s (p. 86) | 0.189 s | ✓ | |
| hn read off the model with its basement | 96 ft, base at grade (p. 84) | 118 ft, Ta = 1.27 s | ≈ | see below |

### Why the model's own height differs

The *Approximate* button of Define → Seismic Loads takes hn as the highest node
minus the lowest (`building_height`), and the ELF heights hx are also measured
from the lowest node (`base_elevation`). A model that includes a basement whose
walls the engineer takes as rigid therefore gets hn = 118 ft and Ta = 1.27 s
instead of 1.08 s; there is no setting for a base level above the lowest node.
The workaround is to type T (and so Ta) in the dialog, or model the
superstructure from grade. The same applies to a penthouse, which the manual
leaves out of hn (p. 84) but the program would count. Pinned as an `xfail`.

## Vol. 1, Design Example 32: vertical distribution of seismic forces

Nine-storey steel moment frame, W = 3762 kips, Cs = 0.062, R = 8, Ie = 1,
T = 1.06 s, level 1 at 20 ft and 12 ft storeys above, storey weights of
Figure 32-1 (pp. 87-90). Model `seaoc_v1_e32_vertical_distribution`: a
cantilever storey stick with those weights and the program's ELF case. The
program computes Cs from SDS and SD1, so SD1 = Cs T R / Ie = 0.52576 g (with
SDS = 1.0 g) reproduces the given Cs. The storey shears are the program's storey
cuts and the overturning moments the stick's bending moment at each level; the
manual prints neither, so they are compared with the sums of its Fx.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| V = Cs W | 233.2 kips (p. 88) | 233.2 kips | ✓ | |
| k | 1.28 (p. 89) | 1.28 | ✓ | |
| hx^k, Cvx | table p. 89 | within 0.5 ft and 0.0006 | ✓ | the manual rounds hx^k to integers and Cvx to 3 decimals (its Cvx add up to 1.002) |
| Fx, level 1 to 9 | 6.3, 10.7, 15.6, 21.2, 37.6, 32.0, 38.3, 44.8, 27.3 kips (p. 89) | 6.23, 10.75, 15.51, 21.11, 37.46, 31.99, 38.25, 44.75, 27.19 kips | ✓ | within 0.15 kips |
| Storey shear, storey 1 to 9 (Σ Fx above) | 233.8, 227.5, 216.8, 201.2, 180.0, 142.4, 110.4, 72.1, 27.3 kips | 233.2, 227.0, 216.3, 200.8, 179.6, 142.2, 110.2, 71.9, 27.2 kips | ✓ | the manual's rounded Fx add up to 233.8, not 233.2 |
| Overturning moment at the base and at levels 1 to 8 (Σ Fx (hi − hx)) | 18,808, 14,132, 11,402, 8,801, 6,386, 4,226, 2,518, 1,193, 328 kip-ft | 18,767, 14,102, 11,378, 8,783, 6,374, 4,218, 2,512, 1,190, 326 kip-ft | ✓ | within 0.5 %; the base one is also the analysis's base reaction |

## Vol. 1, Design Example 33: horizontal distribution of forces

One-storey building, rigid roof, walls RA = 300, RB = 100, RC = RD = 200
kip/in, centre of mass (40, 20) ft, V = 100 kips north-south (pp. 91-95).
Model `seaoc_v1_e33_horizontal_distribution`: each wall a storey spring of its
rigidity; the program's ELF with Cs = 0.10 on an assumed 1000 kips gives the
100 kips, its eccentricity ±0.05 x 80 ft = ±4 ft (`EQ Y ±e`), and `EQ Y ±e Ax`
the eccentricity amplified by the example's Ax = 1.47 (ratio 0.0735, as the
Seismic Loads dialog takes it).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| xR, e = xm - xR | 20 ft, 20 ft (p. 92) | es = 20.0 ft | ✓ | the storey checks' static eccentricity from the rotations of the ±e cases (listed only in the RNC-07 table) |
| J about the CR | 64 x 10⁴ kip-ft²/in (p. 92) | — | — | not reported; the analysis uses it implicitly |
| Direct shear VD,A, VD,B | 75.0, 25.0 kips (p. 93) | 75.0, 25.0 kips | ✓ | wall shears of the ±e cases interpolated to the force at the CR |
| V'A, V'B (e + eacc) | 52.5, 47.5 kips (p. 94) | 52.5, 47.5 kips | ✓ | `EQ Y +e` |
| δA, δB, δavg | 0.18, 0.48, 0.33 in (p. 94) | 0.175, 0.475, 0.325 in | ✓ | the manual rounds |
| δmax / δavg | 1.46 > 1.4, Type 1b (p. 94) | 1.462, H1b | ✓ | |
| Ax | 1.47 (p. 94) | 1.483 | ✓ | the manual's 1.47 comes from the rounded δ |
| VT,A, VT,B with Ax eacc | 13.24, 24.3 kips (p. 95) | 13.24, 24.26 kips | ✓ | |
| Design shears VA, VB | 61.8, 49.3 kips (p. 95) | 61.76, 49.26 kips | ✓ | `EQ Y -e Ax`, `EQ Y +e Ax` |

The program does not apply Ax by itself: it reports Ax per storey and the
engineer enters the amplified eccentricity (one ratio for all floors) in
Define → Seismic Loads. In VT,B the manual prints 20 - 1.47 x 4 in the
formula but computes with 20 + 1.47 x 4, as it says in the text above it.

## Vol. 1, Design Example 34: amplification of accidental torsion

Five-storey shear wall building, storey forces Fx = 23.0 to 110.0 kips,
Lx = 80 ft, eacc = ±4 ft, and a table of the second storey's wall shears,
drifts and displacements from the example's computer analysis (pp. 96-99).
Model `seaoc_v1_e34_accidental_torsion`: rigid floors; walls A and B (lines 1
and 5) and two east-west walls as storey springs; `EQ Y`, `EQ Y ±e`: the
example's forces through the program's eccentricity. The stiffness of the
first two storeys is solved from the table (kA = 185 / 0.35, kB = 115 / 0.62
kip/in, the east-west walls from the change of rotation between the centred
and eccentric cases, storey 1 from δ - Δ); storeys 3 to 5 and the storey
heights are assumed.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| VA, VB (CM / -eacc / +eacc) | 185 / 196 / 174, 115 / 104 / 126 kips (p. 97) | 185.0 / 196.0 / 174.0, 115.0 / 104.0 / 126.0 | ✓ | |
| ΔA, ΔB | 0.35 / 0.37 / 0.33, 0.62 / 0.56 / 0.68 in | 0.350 / 0.371 / 0.329, 0.620 / 0.561 / 0.679 | ✓ | |
| δA, δB (Level 2) | 0.80 / 0.85 / 0.75, 1.31 / 1.18 / 1.44 in | 0.800 / 0.850 / 0.750, 1.310 / 1.180 / 1.440 | ✓ | |
| Maximum VA, VB | 196, 126 kips (p. 97) | 196.0, 126.0 kips | ✓ | |
| Δmax / Δavg, second storey | 1.33, Type 1a (p. 98) | 1.347, H1a | ✓ | the manual rounds Δavg to 0.51 in |
| A2 | 1.19 (p. 98) | 1.201 | ✓ | the manual rounds δavg to 1.10 in |
| New eacc = A2 x 4 ft | 4.76 ft (p. 98) | 4.80 ft | ✓ | the same rounding |
| Centres of mass x̄ | 31.5, 30.3, 27.8, 25.1, 24.2 ft (p. 96) | 16.40, 38.48, 35.98, 33.28, 32.38 ft | ≈ | see below |

### Why the centres of mass are moved

The example states that the centre of mass of the second level is at the
centre of rigidity (no inherent torsion), but its table is not consistent
with that: the centred drifts at A and B are 0.35 and 0.62 in, and with
these walls the resultant of the forces above the second storey must act
34.3 ft from line 1 to produce them, not at the 26.1 ft the x̄ column gives.
With the forces at the published x̄, the walls that reproduce the table take
VA = 196.5 and VB = 103.5 kips with +eacc instead of 174 and 126 (pinned as an
`xfail`). The model keeps the forces and the ±4 ft and moves the centres of
mass so that the table, which is what the example's checks use, is
reproduced exactly. Everything the example derives (irregularity, A2, eacc)
depends only on the table.

## Vol. 1, Design Example 35: storey drift

Four-storey SMF, h = 12 ft, Cd = 5.5, Ie = 1.0, T = 0.60 s, elastic
displacements δxe = 0.30, 0.63, 1.03, 1.51 in (pp. 100-102). Model
`seaoc_v1_e35_storey_drift`: a 2D shear-type stick whose storey stiffness is
the program's ELF storey shear over the example's elastic drift, so `EQ X`
returns δxe; weights and SDS / SD1 are assumed (they change the stiffness, not
δxe). Design settings: drift amplification 5.5, allowable ratio 0.025.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| δxe, Levels 1 to 4 | 0.30, 0.63, 1.03, 1.51 in (p. 101) | 0.30, 0.63, 1.03, 1.51 in | ✓ | by construction |
| δx = Cd δxe / Ie | 1.65, 3.47, 5.67, 8.31 in (p. 102) | 1.65, 3.465, 5.665, 8.305 in | ✓ | sum of the drift check's amplified drifts; the manual rounds |
| Δ3 | 2.20 in (p. 102) | 2.20 in | ✓ | |
| Limit 0.025 h3 | 3.60 in | 3.60 in, ratio 0.611 | ✓ | the 0.025 h of Table 12.12-1 (four storeys or fewer) is typed in the settings; the presets list only 0.020 |

## Vol. 1, Design Example 36: P-delta effects

Fifteen-storey SMF, first storey h1 = 20 ft, W = 8643 kips, live 3850 kips,
V = 0.042 W = 363.0 kips, δ1e = 0.72 in, Cd = 5.5, β = 0.80 (pp. 103-107).
Model `seaoc_v1_e36_p_delta`: a 2D shear-type stick with the example's first
storey; storeys above (13 ft, the same 0.003 h elastic drift), the equal share
of the loads per floor, and SDS = 0.9, SD1 = 0.672, T = 2.0 s (chosen so the
program's Eq. 12.8-3 gives Cs = 0.042) are assumed. `DEAD` and `LIVE` give P;
`EQ X P-Delta` is `EQ X` with the P-delta geometric stiffness of the gravity
load (preload case), the rational analysis that 12.8.7 allows.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| V | 363.0 kips (p. 104) | 363.0 kips | ✓ | ELF, Cs = 0.042 |
| δ1e, Δ = Cd δ1e / I | 0.72, 3.96 in (p. 104) | 0.72, 3.96 in | ✓ | |
| P1 = D + L | 12,493 kips (p. 105) | 12,493 kips | ✓ | vertical cut of `DEAD` + `LIVE` |
| θ1 | 0.103 > 0.10 (p. 105) | 0.1032 | ✓ | the program's verdict: amplify by 1/(1 - θ) |
| θmax = 0.5 / (β Cd) | 0.1136 (p. 105) | 0.1136 | ✓ | β = 0.80 in the settings |
| ad = 1 / (1 - θ) | 1.115 (p. 106) | — (1.115 from the P-delta analysis) | ≈ | the program does not print ad; the P-delta case gives 0.803 / 0.72 = 1.115 |
| Final drift ad Δ | 4.415 in (p. 106) | 4.416 in | ✓ | `EQ X P-Delta` x Cd |
| Final storey shear ad V1 | 404.7 kips (p. 106) | 404.8 kips | ✓ | shear in the first-storey spring of `EQ X P-Delta` |
| Limit 0.020 h1 | 4.80 in, OK (p. 106) | 4.80 in, ratio 0.92 | ✓ | |

## Vol. 1, Design Example 37: scaling of modal response spectrum results

R = 8, Cd = 5, Ie = 1.5, Tx = 0.95 s, Ty = 0.70 s, Ta = 0.61 s, Cu = 1.4,
W = 86,050 kips, the DBE spectrum of Table 37-1, SDS = 0.935 g, SD1 = 0.401 g,
S1 = 0.601 g, and the modal base shears of the manual's (unpublished) building,
32,867 and 36,049 kips with R = Ie = 1 (pp. 108-111). Model
`seaoc_v1_e37_rs_scaling`: one storey carrying all of W, with stiffnesses giving
exactly Tx and Ty, ELF cases with T = min(T, Cu Ta), and response spectrum cases
on Table 37-1 divided by R / Ie; Design → Storey Seismic Checks computes the
scale factors. All of the model's mass is in its two modes, so its Vt is
Sa(T) W Ie / R, more than the manual's building gives; the manual's own Vt is
also fed to the same check (`core.storey_checks.scale_check`).

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Vt = VMODAL / (R / Ie) | 6163 kips X, 6759 kips Y (p. 109) | 6163, 6759 | ✓ | |
| ELF period X = Cu Ta | 0.86 s (p. 110) | 0.854 s (typed: the program does not apply Cu for ASCE 7) | ≈ | the manual rounds 1.4 × 0.61 up |
| ELF V, X | 7486 kips (p. 110) | 7576 kips | ≈ | +1.2 %: T = 0.854 s and Cs not rounded to 0.087 |
| ELF V, Y | 9207 kips (p. 110) | 9243 kips | ✓ | the manual rounds Cs to 0.107 |
| Force scale factor with the manual's Vt, X | 1.03 (0.85 V / Vt, p. 110) | 1.215 (V / Vt) = 1.03 / 0.85 | ≈ | ASCE 7-16 §12.9.1.4.1 scales to 100 % of V, 7-10 §12.9.4.1 to 85 % |
| Force scale factor with the manual's Vt, Y | 1.16 (p. 110) | 1.362 = 1.16 / 0.85 | ≈ | the same |
| Model: Vt, factor X | — | 7125 kips, 1.063 (7-10 would need none: 0.85 V = 6440 < Vt) | — | the manual's building is not given |
| Model: Vt, factor Y | — | 10,400 kips, 1.0 | — | |
| Drift scaling Cd / Ie and the 0.85 Cs W floor (Eq. 12.8-6) | 3.33, no extra factor (pp. 110-111) | — | — | the program does not scale modal drifts; the manual prints 0.55 S1 (Cs = 0.0620) where Eq. 12.8-6 has 0.5 S1 (0.0563): no effect on the result |
| Scale factor check when the case's scale factor holds Ie / R | — | asks for 1.0 | ✗ | see below |

### Why the factors are the manual's over 0.85

ASCE 7-10 §12.9.4.1 raised the modal base shear to 85 % of the ELF one;
ASCE 7-16 §12.9.1.4.1, which the program follows, raises it to 100 %. With the
manual's V and Vt the program's factors are 1.215 and 1.362, and 0.85 times
them is 1.03 and 1.16, the manual's. Its slightly different V along X comes
from the period: the program takes T exactly as typed (Cu Ta = 0.854 s), the
manual rounds it to 0.86 s and Cs to 0.087.

### The scale factor convention

`scale_check` takes the response spectrum case's scale factor as the code
scaling only (*Needed* = max(1, V / Vt unscaled), Vt unscaled = Vt / scale
factor): the case's spectrum must already be the design spectrum, divided by
R / Ie, as in this model. If the engineer follows the note of p. 109 the other
way (elastic spectrum, R / Ie in the case's scale factor, Ie / R = 0.1875, the
usual practice in other programs), the check reports *Needed* = 1.0 and status
"Scale", and **Apply scale factors** would write 1.0 into the case, dropping
the R / Ie reduction (forces 5.3 times too large). The right factor there is
0.1875 × 1.063 = 0.199. The help page (`design.storey_checks`) does not say
which convention the check assumes. Pinned as an `xfail` in
`tests/integration/test_seaoc_v1_e37_rs_scaling.py`.

## Vol. 1, Design Example 44: storey drift limit with ρ

Four-storey SMF (16 ft, then 12 ft), Cd = 5.5, Ie = 1.0, ρ = 1.3, SDC D,
δxe = 0.65, 1.13, 1.62, 2.08 in (pp. 134-136). Model
`seaoc_v1_e44_drift_limit`: a 2D stick built like Example 35's. Design
settings: amplification 5.5 and allowable ratio 0.025 / 1.3 = 0.01923.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| δx = 5.5 δxe | 3.58, 6.22, 8.91, 11.44 in (Table 44-1) | 3.575, 6.215, 8.91, 11.44 in | ✓ | the manual rounds |
| Δ, storeys 1 to 4 | 3.58, 2.64, 2.69, 2.53 in | 3.575, 2.64, 2.695, 2.53 in | ✓ | |
| Limit Δa / ρ = 0.0192 h | 3.69 (Table: 3.68), 2.76 in | 3.692, 2.769 in | ✓ | with 0.025 / 1.3 typed in the settings |
| Status | all OK | ratios 0.97, 0.95, 0.97, 0.91 | ✓ | |
| Division of Δa by ρ (12.12.1.1) | applied for SMF in SDC D-F | not applied by the program | — | the drift check uses the allowable ratio as typed and does not read ρ, even though the storey checks compute it (1.3 here); left at 0.025 the check would compare with 3.60 / 4.80 in |

In 2D the storey checks' ρ is always 1.3 (no perimeter bays can be counted);
that agrees with the ρ the example gives, and ρ does not affect drift by
itself (12.3.4.1 item 2).
