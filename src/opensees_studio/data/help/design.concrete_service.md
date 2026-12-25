---
title: Design → Concrete Deflection and Cracking (ACI 318)
group: Design
summary: Immediate and long-term deflection of the concrete beams with their cracked stiffness, and the bar spacing that controls the cracks.
see_also: design.concrete_design, design.concrete_check, design.drift_check
order: 487
---

Checks the concrete beams under the service loads: how much they deflect
(ACI 318 24.2) and whether their bars are close enough to keep the cracks
narrow (24.3). ACI 318-25 has the same values. Run the cases first, and
design the bars (Design → Concrete Reinforcement Design): without designed bars
the check reads those of the section.

Press **Check** to fill the table, then **OK** to keep the settings. Once they
are kept, the calculation memory has the deflection and cracking tables.

# The loads
The table of cases says which ones are **Dead** and which are **Live**. They are
proposed by their names (DEAD, CM, SW; LIVE, CV, ROOF LIVE). Leave wind,
earthquake and factored cases with a dash. All the live cases act together.

- **Sustained share of the live load** — the part that stays and makes the
  beam creep. ACI 318 leaves it to the engineer: 0.5 by default, 1 in storage.
- **Months under load** — for ξ of 24.2.4.1.3: 1.0 at 3 months, 1.2 at 6, 1.4 at
  12 and 2.0 from 60 on.

# Deflection
- A **span** goes between the joints that hold the beam: a support, a column, a
  wall, or a deeper beam that crosses it. A beam meshed into several elements
  is one span. Two crossing beams of the same depth do not hold each other.
- The deflection integrates the moments of the analysis over Ec Ie, from the
  chord between the ends. The stiffness factors of the model do not enter; they
  only shared the moments. In a **cantilever** it is measured from the tangent at its
  support, without the rotation of the support, and l is twice the projection.
- Ie is that of Table 24.2.3.5: Ig up to 2/3 Mcr, and
  Icr / (1 − (2/3 Mcr/Ma)² (1 − Icr/Ig)) above. The middle's value is averaged with
  the ends that crack (24.2.3.6). Ig leaves the bars out; Icr has the bars of both
  faces and the flange of a T where it is compressed.
- **Δ L** = Δ(D + L) − Δ(D), each with its own Ie, against l/360 (l/180 in a flat
  roof).
- **Long-term** = λΔ Δ(D + ψL) + Δ L, with λΔ = ξ/(1 + 50ρ′) and ρ′ of the middle of the
  span, or of the support in a cantilever. The limit is l/480 when it may damage partitions
  or finishes, l/240 otherwise. The deflection before the partitions are built may
  be subtracted (Table 24.2.2, note 3); this check does not.

# Cracking
The bars closest to the tension face, in the middle and over the supports, may
be no farther apart than 380 (280/fs) − 2.5 cc and 300 (280/fs) in mm and MPa
(Table 24.3.2). fs is that of the cracked section under D + L, or (2/3) fy when
the box is ticked. A single bar counts the whole width of the face. In a beam deeper than
900 mm a note asks for skin reinforcement where the side faces have none (9.7.2.3).

# When a beam fails
Deflection falls with the depth of the beam much more than with its bars. More
bars in the compression face lower the long-term part. For cracking, use more bars of
a smaller size.

A circular beam takes Ig, Icr and the stress of its bars from the circle and its ring, and
the spacing for cracking is the one between bars around the ring.

Not checked: columns, beams whose depth is not vertical, the
ponding of flat roofs, and the part of the top bars of a T that 24.3.4 spreads
over its flange. Two-way slabs have their own window (Design → Slabs).

Verified with the deflection examples of the ACI Reinforced Concrete Design
Handbook (Verification Manual D-56).
