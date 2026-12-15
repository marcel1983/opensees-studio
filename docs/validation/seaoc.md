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

## Vol. 4, Design Example 5: eccentrically braced frames (EBF)

The Appendix 1 building with two EBF elevations, analysed as the manual does
(p. 168): each elevation alone as a 2D frame with the preliminary sizes of
Figure 5-8, loaded with 0.52 Fi (Table 5-3). Model `seaoc_v4_e5_ebf`: the
inverted V of grid A (a link at every floor) and the two-storey X of grid 1
(links at the 2nd, 4th and 6th floors) side by side, unconnected; built-up
links of Table 5-8 as I sections; link lengths e of Table 5-20; joints fixed,
braces pinned at the columns, bases pinned; every member deforms in shear;
half of each floor's weight on each frame. No gravity: the comparison is of
QE.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| Cs, V, k with T = Tmax = 1.04 s | 0.072, 521 kips, 1.27 (pp. 154-155) | 0.0721, 521.5 kips, 1.27 | ✓ | Eq. 12.8-3 |
| Fx, 2nd floor to roof | 20, 49, 81, 117, 156, 98 kips (Table 5-1) | 20.2, 48.7, 81.4, 117.4, 155.8, 98.0 | ✓ | |
| Frame share 0.52 Fi | Tables 5-2, 5-3 | — | — | the manual's hand distribution on a rigid diaphragm; the model applies it as given |
| Periods, inverted V / two-storey X | 1.16 s / 1.25 s (p. 168) | 1.224 s / 1.157 s | ≈ | the same pair, swapped: see below |
| Design storey drift Cd δxe, inverted V, storeys 1-6 | 1.39, 1.60, 1.66, 1.88, 1.66, 1.04 in (Table 5-13) | 1.19, 1.34, 1.39, 1.80, 1.47, 0.87 | ≈ | the manual's are 4 to 20 % larger: see below |
| The same, two-storey X | 1.09, 1.61, 1.44, 1.66, 1.85, 1.57 in | 0.95, 1.36, 1.22, 1.38, 1.39, 1.12 | ≈ | 14 to 40 % larger in the manual |
| δxe, inverted V, 1st storey | 0.348 in (p. 168) | 0.296 in | ≈ | |
| Drift limit 0.020 hsx = 2.88 in | met (Table 5-13) | met, 1.80 in largest | ✓ | |
| Link rotation γp, 2nd floor | 0.05 rad (p. 171) | 0.046 rad | ✓ | (L/e)(δx − δxe)/h from the program's drift |
| Link, 2nd floor, QE: V, M | 102 kips, 216 kip-ft (Table 5-15) | 107.2 kips, 214.4 kip-ft | ✓ | V 5 % higher |
| Beam outside the link, QE: P, V, M | 138 kips, 11.6 kips, 115 kip-ft (Table 5-16) | 137.4 kips, 12.7 kips, 125 kip-ft | ≈ | V and M 9 % higher |
| Brace BR-1, QE: P, V, M | 182 kips, 5.0 kips, 101 kip-ft (Table 5-17) | 182.3 kips, 5.0 kips, 89.3 kip-ft | ≈ | the link end moment (214 kip-ft) splits 42 % / 58 % between brace and beam, the manual's 47 % / 53 % |
| Column C-1, QE: P, V, M | 339 kips, 3.0 kips, 38 kip-ft (Table 5-18) | 337.3 kips, 1.8 kips, 21.5 kip-ft | ≈ | P agrees; the moment depends on how the joints are modelled, which the manual does not say (its own p. 177 says 15 % of the link moment, 50.4 kip-ft) |
| W10x77 brace, Lb = 17 ft: φPn, φMnx | 649 kips, 335 kip-ft (p = 1.54e-3, bx = 2.65e-3, p. 176) | 651.3 kips, 335.6 kip-ft | ✓ | AISC 360 E3, F2 |
| W12x96 column, Lb = 11 ft: φPn, φMnx | 1110 kips, 552 kip-ft (p = 0.901e-3, bx = 1.61e-3, p. 178) | 1110.5 kips, 550.8 kip-ft | ✓ | |
| Link Vp, Mp, e / (Mp/Vp), Vmh = 1.25 Ry Vp, amplification α, link stiffeners | Tables 5-6 to 5-10, 5-20; pp. 172-186 | — | — | the program has no EBF design (only R = 8, Ω0 = 2, Cd = 4) |
| Stability coefficient θ | 0.05 to 0.07 (Table 5-14) | — | — | the model carries no gravity |

**Periods and drifts.** The member forces agree within a few percent and the
two periods are the manual's pair, but the manual gives 1.16 s to the inverted
V and 1.25 s to the X, and the program the opposite. A Rayleigh quotient of
the manual's own drifts (Table 5-13 divided by Cd, the loads 0.52 Fi of Table
5-1 and half of each floor's weight) gives 1.31 s for the inverted V and
1.26 s for the X: the inverted V is the more flexible in the manual too, so
the two periods of p. 168 look swapped. The same quotient also shows that the
manual's drifts do not follow from its periods (1.31 s against 1.16 s): they
are about 15 to 18 % larger than a model with those periods gives. The
program's drifts and periods agree with each other (Rayleigh 1.218 s and
1.146 s against eigenvalues 1.224 s and 1.157 s). Something in the manual's
drift analysis, which it does not describe, made it softer than its modal
analysis; the program's analysis of the published frames is consistent.

## Vol. 4, Design Example 6: multi-panel ordinary concentrically braced frame (OCBF)

A one-storey warehouse (not the Appendix 1 office): 200 × 300 ft, 60 ft high,
W = 1770 kips, R = 3.25, Ω0 = 2. Model `seaoc_v4_e6_ocbf` in 2D: braced frame
BF-1 with its final sizes (Figure 6-11: W30x211 columns, HSS6x6x3/8 beams, X
braces HSS4-1/2x4-1/2x1/2 in the two lower panels and x3/8 in the top one),
braces pinned at the ends and continuous at the crossing, beams pinned, bases
pinned; a second copy without the braces of the critical (top) panel for the
cantilever analysis of p. 205. The frame carries W/4 as mass, so the
program's ELF is the frame's force.

| Quantity | Manual | Program | | Note |
|---|---|---|---|---|
| V and the frame's share | 545 kips (Eq. 12.14-11), 136.2 kips per frame (p. 196) | Cs = 0.308, 136.15 kips | ✓ | the program has no Simplified procedure (12.14); on the plateau the ELF gives the same SDS / R |
| Period | Tmax = 0.60 s recommended, "verify later" (p. 195) | 0.595 s | ✓ | below Ts = 0.60 s: Sa = SDS holds |
| Brace force, QE | 68.1 √2 = 96.3 kips (p. 197) | 93.0 to 98.6 | ✓ | the continuous columns take a little shear |
| Column axial force, QE | 408.6 kips (p. 198) | 408.5 kips | ✓ | base reaction |
| 1.4D + 0.5L + Ω0 QE, 0.7D − Ω0 QE | 856.7, −798.4 kips (p. 198) | 856.4, −798.2 | ✓ | |
| Brace HSS4-1/2x4-1/2x3/8, KL = 14.1 ft: Pu / φcPn | 96.3 / 114.4 = 0.84 (p. 198) | 0.83 | ✓ | steel frame check, combinations with ρ = 1 |
| Beam HSS6x6x3/8: φMn | 54.6 kip-ft (p. 202) | 54.5 kip-ft | ✓ | |
| Beam axial force with the compression braces left out | 136.2 kips (p. 201) | 134.8 kips | ✓ | with both braces the beams carry nothing |
| Cantilever column (top-panel braces out), 1.4(D + SW) + 0.5L + Ω0 QE: M, P | 2750 kip-ft, 46 kips (p. 206) | 2724 kip-ft, 45.8 kips | ✓ | |
| The same, lower down | "only 200 k-ft" (p. 206) | 244 kip-ft at the first panel point | ≈ | |
| W30x211: φMn, H1-1b | 2820 kip-ft, 0.99 (p. 206) | 2816 kip-ft, 0.98 | ✓ | |
| W30x211: φPn | 2530 kips (strong axis, KL = 40 ft, p. 206) | 1984 kips | ≈ | the model braces the weak axis at the panel points (20 ft), which governs; braced at 10.8 ft or less the program gives 2534 kips. The manual says the column "will be braced out of plane" without the spacing |
| δxe at the panel points | 0.7, 1.5, 2.58 in (Table 6-3) | 0.28, 0.63, 1.06 | ≈ | see below |
| OCBF brace slenderness | KL/r = 101 < 200 (p. 198) | 4 √(E/Fy) = 100 applied: ratio 1.01 to 1.05, NG | ✗ | AISC 341 F1.5b limits braces in V or inverted-V frames; the program applies it to every OCBF brace (its note says so, as conservative), so X braces are flagged |
| Multi-tiered OCBF provisions | not in AISC 341-10 | noted, not checked | — | AISC 341-16 F1.4c; the program's report says it does not check them |
| Critical panel, column moments from brace yielding | pp. 202-206 | — | — | needs a nonlinear analysis |

**Drifts.** With both braces of every X the frame is 2.4 times as stiff as
Table 6-3. The manual's displacements are those of the frame without the
compression braces: leaving out the brace of each X that is in compression
gives 0.68, 1.41 and 2.20 in with the final W30x211 columns, and 0.71, 1.56
and 2.53 in with the preliminary W21x111 turned weak axis in the plane (p. 200)
— within 5 % of the manual's 0.7, 1.5 and 2.58 in. That is the assumption the
manual makes for the beams (p. 201), and its drift run seems to have kept it,
on the preliminary columns. The program's analysis of the frame as drawn is
not what differs.
