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
