---
title: Design → Damped Structure (ASCE 7-16 Chapter 18)
group: Design
summary: Equivalent lateral force procedure of a structure with a damping system (ASCE 7-16 §18.7.2) for one direction - fundamental and residual modes, effective damping, base shear with Vmin, deflections, drifts and velocities at the design earthquake and the MCER.
see_also: design.isolation_system, design.storey_checks, design.drift_check
order: 525
---

Works the equivalent lateral force procedure of ASCE 7-16 Section 18.7.2 for
one direction of a structure whose seismic force-resisting system has added
dampers. Forces and lengths are in the project's units. The structure is
saved with the project's design settings; run the dialog once per direction.

## System tab

**Levels above the base**, bottom up: the seismic weight wi, the height above
the base and, optionally, φ1 of the fundamental mode normalised to 1 at the
roof. Leave φ1 blank for the shape hi/hn of Eq. 18.7-20 (linear).

**Ground motion.** SDS, SD1 (design earthquake), SMS, SM1 (MCER), S1 and TL.

**Seismic force-resisting system.** R, Cd, Ω0 and Ie of Table 12.2-1, and the
fundamental period T1 of the structure without dampers (from Check Model or a
modal case).

**Damping.** βI is the inherent damping (3 % unless analysis supports more),
βV1 the viscous damping of the fundamental mode and βVR that of the residual
mode (0 takes βV1). μD is the effective ductility demand the design accepts
(1.0 for an elastic system); it is checked against μmax of §18.7.3.4 and
against Eq. 18.7-52, D1D/DY. μM at the MCER is found from Eq. 18.7-53 unless
given.

**Minimum base shear.** Vmin of §18.2.1.1 is the larger of V/BV+I and 0.75 V,
where V is the base shear of Section 12.8. Give V directly, or the period it
uses (at most Cu Ta, §12.8.2); with neither the dialog takes Cs W at T1 and
says so, which is lower than §12.8 allows for a flexible structure.

## Results tab

W1 and Γ1 of the fundamental mode (Eqs. 18.7-2b, 18.7-3), WR, ΓR and
TR = 0.4 T1 of the residual mode; the hysteretic damping βHD with
qH = 0.67 TS/T1 between 0.5 and 1.0, the effective damping β1D, βR (μ = 1, no
hysteretic term) and B1E (βI + βV1), and their coefficients B of Table 18.7-1
(linear below T0 = 0.2 TS from 1.0 at T = 0). Then Cs1 and CSR, V1 = Cs1 W1,
VR = CSR WR, V = √(V1² + VR²) and the design base shear, at least Vmin; the
roof displacements D1D (at least the elastic value with B1E), DRD (the lesser
form of Eq. 18.7-38), the yield displacement DY and the same at the MCER.

The table of levels gives the lateral forces of each mode (scaled up when
Vmin governs), the storey shear, and per level the deflection, storey drift,
drift ratio and velocity (Eqs. 18.7-39 to 18.7-42) at the design earthquake
and at the MCER. A note flags a drift over (R/Cd) times the allowable drift
ratio (§18.7.4.1).

The response spectrum procedure of §18.7.1 and the design forces of the
dampers (§18.7.4.5) are not covered here.
