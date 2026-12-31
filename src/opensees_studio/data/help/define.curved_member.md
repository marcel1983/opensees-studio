---
title: Define → Create Curved Member
group: Define
summary: An arch, or a beam curved in plan, from a few numbers.
see_also: tools.draw_arc, design.steel_check, design.member_classification, define.truss
order: 925
---

Builds a curved member into the open project as straight frame elements whose
joints lie on the curve, as one undoable step, and leaves it selected. The solver
has straight elements only; with enough of them the result is that of the curve.

# Values
- **Position** — an arch in elevation, along X or along Y, or a beam **curved in
  plan** (its crown towards +Y). A 2D project builds it in its own XZ plane.
- **Form** — a circular arc or a parabola. A parabola carries a load that is uniform
  along the span almost without bending.
- **Given by** — the **span and rise**, or for a circular arc the **radius and
  angle** (90° is a quarter circle). A rise over half the span makes more than a
  semicircle.
- **Straight pieces** — 10 to 20 are enough for a semicircle (AISC Design Guide 33,
  Section 6.6); a shallow arch with a nonlinear analysis deserves a try with
  more. Two pieces may turn by more than 1 and at most 30 degrees, so that the
  steel check takes them all as one member.
- **Section**, one for the whole member. With no elastic section in the project,
  a default one is created with it.
- **Both ends** — **pinned** leaves free only the rotation in the plane of the
  curve, **fixed** none, and **None** adds no support (to join it to a model).
- **X₀, Y₀, Z₀** — the first end.

# Mechanics
An arch works in compression and pushes its supports outwards: with supports that
give way it bends as a beam. A beam curved in plan twists under its own weight,
so its ends must be held against torsion; the steel check then adds that torsion and its
warping for an I-shape.

The steel frame check measures the buckling lengths along the curve. Its page says
what it leaves out for curved members.
