---
title: Define → Create Transmission Tower
group: Define
summary: A square lattice transmission tower with cross-arms, the factored wire loads of each load hypothesis and the wind on the steel.
see_also: define.tower, design.tower_check, define.load_combinations
order: 952
---

Builds a self-supporting lattice transmission tower: a square body, its
cross-arms, the wire loads of each load hypothesis at the tips of the arms and
the wind on the steel. The line runs along **X**; the arms reach out along
**±Y**. Everything is one undo step.

**Tower body.** Height, base and top width (between leg centres), where the
taper ends, panels of equal height and their bracing, as in **Define → Create
Telecom Tower** but always on four legs. The levels are listed below the
fields: a cross-arm is placed by level.

**Cross-arms.** One row per arm: its name, the body **Level** of its bottom
chords (0 at the base; the top chords start one level up), its **Length**
from the face of the body to the tip, its **Panels** and its **Sides** (both,
+y or -y). Two bottom chords run from the legs of that face to the tip, two top
chords from the legs one level up to the same tip. Each inner station has a
strut across the bottom and the top and a vertical in each side face; each
panel but the one at the tip has a diagonal in each side face and in the
bottom. Chords are continuous and pinned at the body; the other arm members
are pinned at both ends. The tip of arm **C1** on the +Y side is the
attachment **C1 +Y**. The insulators are not modelled.

**Sections.** Legs, diagonals, horizontals, cross-arm chords and cross-arm
braces; the sections that do not exist yet are created with the tower.

**Load hypotheses.** ASCE 10-15 designs with the design-factored loads of the
job (the load trees) and gives no loads itself, so you enter them:

- one row per hypothesis: its name, the **Wind azimuth** on the steel (0 blows
  toward +Y, across the line; 90 toward +X, along it; a multiple of 45; empty
  for none), and the factors of that wind and of the self weight;
- one row per hypothesis and attachment with the wire's factored **Vertical**
  (down), **Transverse** (+Y) and **Longitudinal** (+X) force in kN, wind on the
  wire included. **Fill Wire Rows** adds a zero row for every attachment that
  has none.

The tower gets a `DEAD` case (self weight), one `WIND <azimuth>°` case per
direction used, one `WIRES <hypothesis>` case per hypothesis, one combination
per hypothesis (`dead factor × DEAD + wind factor × WIND + WIRES`) and their
`ASCE 10 envelope`.

**Wind on the steel.** Per panel of the body, with the solidity `ε` of one
face, at the panel's mid-height, half to the legs of each of its levels:

- **ASCE 7-22** 29.4 (trussed towers): `F = qz Kd G Cf Af`,
  `qz = 0.613 Kz Kzt Ke V²`, `Kd = 0.85`, `G = 0.85`,
  `Cf = 4.0ε² - 5.9ε + 4.0`, times `1 + 0.75ε ≤ 1.2` along a diagonal.
- **RNC-07** Art. 54 Caso III (lattices): `pz` of Ec. 30 with the design speed
  of Ec. 28 at that height, `Cp = 2.0` on the windward face plus the leeward
  face with the shielding factor `1 - 1.7 (Φ - 0.01 x)`, `x = 1`. The
  regulation has no rule for a diagonal wind: it takes the force normal to a
  face.

Each arm takes the same pressure at its height on half the projected area of
its members, with the coefficient of its side face's solidity.

After **Run**, **Design → Tower Members** with **ASCE 10-15** checks the legs,
the bracing and the cross-arm members (the arm members as braces, with
eccentric ends).
