---
title: Design → Tower Members (TIA-222-H)
group: Design
summary: Axial check of a lattice tower's legs, diagonals and horizontals to TIA-222-H chapter 4.
see_also: define.tower, design.steel_check, define.load_combinations
order: 512
---

Checks the members of a lattice tower built with **Define → Create Telecom
Tower**: the elements of the groups whose name starts with **Legs**,
**Diagonals** or **Horizontals**. Run the analysis cases first: the check reads
the results in memory and runs nothing.

**Demands.** For every member, the largest compression and the largest tension
over every load combination the results can evaluate (both bounds of an
envelope), at either end. A project without combinations takes each static
case on its own. The table names the combination that governs.

**Strengths (TIA-222-H chapter 4).**

- **KL/r.** A leg takes `K = 1`, so `KL/r = L/r`. A diagonal or a horizontal
  takes the effective slenderness of table 4-4 (angles) or 4-5 (pipes and solid
  bars): below `L/r = 120`, `60 + 0.5 L/r`, or `30 + 0.75 L/r` for the half of an
  X (a diagonal that ends at a joint where four diagonals cross); from 120,
  `L/r` with one bolt, or `46.2 + 0.615 L/r` (`28.6 + 0.762 L/r` in an X) when
  **Brace ends with two or more bolts** is ticked. `L` is the member's own length,
  joint to joint, and `r` the least radius of gyration (`rz` of a single angle,
  computed with sharp corners: about 1.5 % above the tabulated one, which counts
  the fillet).
- **Compression** `φPn`: `F'y` of 4.5.4.1 from `w/t` of an angle or `D/t` of a
  pipe; an angle takes `Fcr = (1 - 0.25 F'y/Fe) F'y` up to `KL/r = 4.44 √(E/F'y)`
  and `Fe` beyond, with `φ = 1.0`; pipes and bars the AISC curve with `φ = 0.9`.
- **Tension** `φTn = 0.9 Fy Ag` (gross section).
- **Slenderness limit** of 4.4.2: legs 150, other members 200 in compression,
  300 in tension only.

`Fy` is the section's material's, or the project's (Design Basis) when the
material has none. A member is red when its ratio passes 1 or its `KL/r` passes
the limit. **Select Failing Members** closes the window and selects them.

**Not checked here:** the net section and bolts of the end connections (4.6,
4.9), bending of the legs (4.8), the out-of-plane length of an X whose crossing
does not brace it (table 4-6), the bracing strength a panel point must give the
leg (4.4.1), and unequal-leg angles. The strengths are ported from openXtorre;
check them against your copy of TIA-222-H for a design that matters.
