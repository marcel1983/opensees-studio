---
title: Masonry → Simplified Check
group: Design
summary: Quick check of the masonry walls against the shear of each storey, with the simplified method of the NTC-Mampostería 2023.
see_also: define.masonry_walls, tools.draw_wall, define.seismic_loads
order: 827
---

The simplified method of the NTC-Mampostería 2023 (Mexico City), clause
12.3.2.4, checks a small masonry building without a model: the shear of each
storey is shared among its walls in proportion to their **effective area**, and
each wall must resist its share. It is the method of the code for Type II
structures (clause 1.6.1: at most 250 m² and two storeys). The check uses this
method even when the project's masonry code is another one (MP-001, for
example), which still decides the confining columns and bond beams.

## What it computes

- **Storeys.** The walls are grouped by their base level. The weight of each
  floor is its slab (dead plus instantaneous live load, times the floor area)
  plus half the walls under it and half the walls over it.
- **Earthquake.** By default the coefficient is the **reduced coefficient of
  the RNC-07 simplified method** (Art. 31, Tabla 3): c_R by zone (from a0),
  soil, height of the building and kind of piece (solid or hollow), times 1.5
  for Group A. It already holds the reductions for ductility and overstrength,
  so Q does not act on it. A building of exactly 4 m or 7 m takes the higher
  band, and the method stops at 12 m (Art. 30 a). Without rigid floors it is
  the last column of the table up to 3 m and a0 S above (Ec. 8). The forces
  follow Fi = c Wi hi ΣW / ΣWi hi (Ec. 11). Untick **Reduced coefficient** to
  use the static method of the seismic code you pick instead (the same as
  Define → Seismic Loads), or type c directly. The shear of a storey Vu is the
  load factor times the forces above it.
- **Walls.** A wall counts in X or Y by its direction (a skewed wall counts in
  both, by cos² and sin² of its angle). Its effective area is
  AE = FAE · AT with FAE = (1.33 L/H)² ≤ 1 (clause 12.3.2.4.2 a), so short
  walls take little shear. Its share is Vu · AE / ΣAE.
- **Strength.** VmR = FR (0.5 v'm AT + 0.3 P) ≤ 1.5 FR v'm AT (clause
  12.4.3.2.1), with P the unfactored vertical load at mid-height, shared by
  length among the walls of the storey. The horizontal reinforcement (VsR) is
  not counted.

The ratio of each wall is its share over its strength; the ratio of a storey
and direction is the storey shear over the sum of the strengths.

## The data

- **v'm** (0.2 MPa for the usual pieces, NTC-M table 12.2.3.2.2) and **FR**
  (0.7).
- **Masonry unit weight**, **floor dead load** and the **live loads with
  earthquake** of the floors and of the roof (the reduced live loads of RNC-07
  Tabla 1: 80 and 40 kg/m²) give the weights.
- **Floor areas**: one number per storey in m², lowest first, separated by
  `;`. Empty takes the plan rectangle of the walls.
- **Seismic load factor**: 1.0, as RNC-07 takes the earthquake (Art. 15, C4u);
  the NTC Criterios ask 1.1 for Type II structures.
- **Floors and roof are rigid slabs**: the method needs them (condition b);
  a light roof turns the method off.
- **Earthquake**: the code and its parameters, or a coefficient c of your own.

## The conditions

The table at the bottom lists the conditions of clause 12.3.2.4.2 and of the
Type II structure: area, number of storeys, height, plan ratio, height over
the smaller side, walls in each direction, perimeter walls on both sides, and
the eccentricity of the effective areas. Those it can measure are **Met** or
**Not met**; the rest (continuous walls, room sizes, stair or roof
appendices) say **Confirm**: check them on the drawings. When a condition is
not met, the method does not apply and the structure needs the general method
(clause 12.3.2.4.1).

**Save Report…** writes the calculation memory as Markdown, in the language
of the interface. **OK** keeps the data in the project; no result depends on
them, so saving them never unlocks the model.
