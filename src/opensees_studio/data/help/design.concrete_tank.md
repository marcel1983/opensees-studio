---
title: Design → Concrete Tank Reinforcement (ACI 350-20)
group: Design
summary: Steel of each face of the walls and slabs of a liquid-containing concrete tank, per direction, by strength, durability and the shrinkage minimum of ACI 350-20.
see_also: define.concrete_tank, display.shell_contours, define.load_combinations, design.concrete_check
order: 485
---

Designs the reinforcement of every shell with an elastic plate section: the
walls, partitions and slabs of a tank built with **Define → Create Concrete
Tank**, or any other. Run the cases first; the design reads every load
combination whose cases have results (each case on its own, as a service load,
when there are no combinations).

# What each face needs
For every shell, each face and each bar direction (the element's local 1 and
2), the required steel is the largest of:

- **Strength** — every *factored* combination: `φ Mn ≥ Mu` with `φ = 0.90`
  (9.3.2.1), plus `φ As fy` for the membrane tension that face carries.
- **Durability** — every *service* combination (all its factors are 1):
  `Mn ≥ (fy / fs,max) Ms`, with `fs,max` of 10.6.4 for the bars and spacing
  you give, and `As fs,max ≥ Ns` with 20 ksi (17 ksi severe) of 9.2.6.2. This is
  the equivalent procedure of R9.2.6: it gives the same steel as the factored
  loads times the durability factor `Sd = φ fy / (γ fs,max)` of Eq. (9-8a).
- **Minimum** — shrinkage and temperature steel of Table 12.13.2.1, half on
  each face (12.13.2.6 asks at least one third): wall vertical bars with
  reduced restraint (12.13.2.2(a)), wall horizontal bars with maximum restraint
  in the first 6 ft above the base when the movement joints are more than 20
  ft apart (12.13.2.4(a)), everything else normal restraint. The ratios are
  those of Grade 60 steel.

The moments of a face are the **Wood-Armer** design moments (the same as
**Display → Show Shell Contours → Design**), and its membrane tension is half
of what the Nielsen rule gives for the in-plane forces.

The combinations Define → Create Concrete Tank writes are those of 9.2.1
(Eq. 9-1, and 9-3 with no L and no W) with the tank full and empty, each with
its service combination. Those with the earthquake (`1.2(D + F) + 1.0EX`…) are
strength only: 9.2.7 takes `Sd = 1` with E, and a square-root-of-the-sum-of-
the-squares combination (`EQ X`) is never a service one; its ± bound is added
to the other terms as the largest and the smallest of each shell resultant, and each bound is
designed on its own (Wood-Armer included).

# The fields
- **f'c** (taken from the plate section's `E = 4700 √f'c` when it can),
  **fy**, **cover** (2 in. for faces in contact with liquid, earth or weather,
  12.7.1), **bar diameter** and **spacing**: the bars provided, the same on
  both faces and in both directions.
- **Exposure**: normal (pH above 5 and sulfates up to 1000 ppm, 10.6.4.5) or
  severe.
- **Two-way action**: tick it when the panels' aspect ratio is 2 or less
  (10.6.2); it raises the lowest `fs,max` from 20 to 24 ksi (17 to 20 severe).
- **Distance between movement joints**: the section length of Table
  12.13.2.1; it starts as the tank's longest side.
- **Allowable bearing qa**: compared with the pressure of the service
  combinations on the **Soil under the slab** tab (0 does not compare).

# The table
One row per section, face and direction, with the shell that needs the most
steel against what is provided. Faces are **outer** and **inner** on the
perimeter walls (straight or circular: on a circular wall the horizontal bars
carry the ring tension), **top** and **bottom** on slabs, and by the global axis
(**+X face** …) on partitions. Rows in red need more steel than provided;
**Select Failing Shells** selects every shell with a face that does.

The notes also flag walls in contact with liquid at least 10 ft high that are
thinner than 12 in (15.7.2), and bars farther apart than 12 in (12.13.2.5).

# Soil under the slab
For every combination, over the shells on vertical area springs (the bottom
slab of the tank): the largest pressure on the soil, `ks` times the
settlement at a joint (for a ± combination, of its downward bound), and the
area of the shells whose joints move up on average (of its upward bound). On
linear springs that area is held down by the soil in tension, which it
cannot do: the results there are not real; make the tank heavier, give the
slab a projection, or use compression-only springs. Rows in red lift off or
exceed `qa`.

# Not checked
Shear (`Vu − φVc` and the stresses of 9.2.6.4), the maximum restraint of
suspended slabs next to the walls (12.13.2.4(b)), development and splices,
the earthquake's own checks of ACI 350.3 beyond its loads (Chapter 7 freeboard).
