---
title: Define → Create Telecom Tower
group: Define
summary: A self-supporting lattice telecom tower: legs, bracing, antennas, TIA-222-H wind and combinations.
see_also: define.monopole, define.guyed, design.tower_check, define.section_library, define.sign, define.load_combinations, design.steel_check
order: 944
---

Builds a self-supporting lattice tower (torre autosoportada) into the open 3D
frame model as one undoable step: the legs, the bracing of every face, the
horizontals, a group per kind of member and section, the weight of the
antennas and feed lines, one TIA-222-H wind case per direction and the
combinations. The tower stands on the origin with Z up; face 1 is the face on
the -Y side. The project switches to the **Tower** workspace, whose tab
gathers the wizard, the cases, Run, the steel check and the report.

The wizard needs a 3D frame model (ndm = 3, ndf = 6).

# Tower geometry
- **Legs** — 3 (a triangle in plan) or 4 (a square).
- **Tower height**, **base width** and **top width** — widths of a face
  between leg centres. The tower narrows linearly from the base up to **Taper
  ends at**, and is straight above; zero there makes it straight from the
  base (then both widths are equal).
- **Panels** — panels of equal height from the base to the top.
- **Bracing** — X (the diagonals are joined where they cross), a single
  diagonal alternating from panel to panel, K down, K up or diamond.
- **Horizontals at every level** — otherwise there is a horizontal only
  where the bracing needs one and at the top.
- **Fixed base** — the legs are pinned at their base otherwise (anchor bolts).

Legs are continuous; diagonals and horizontals are pinned to the legs.

# Sections
One section for the legs, one for the diagonals and one for the horizontals.
The first entry of each list creates a default AISC angle with the tower
(L4×4×3/8 legs, L2×2×3/16 diagonals and horizontals). The wind takes the
width of each member facing it from its shape, so choose angles, pipes or
tubes from the library: a pipe is a round member (its Rr applies), the others
are flat.

# Appurtenances
One row per kind of appurtenance at one elevation: its **elevation** above
the base, how many (**count**), the **EPA** of one facing the wind (front) and
edgewise (side), in m², its **weight** in kN, the **azimuth** it faces (degrees
from the normal to face 1 towards +X) and **Ka** (1.0 exposed; 0.8 for three
or more mounts at one level that do not stand out of the top). For a wind at
angle θ to its front its EPA is `Ka (EPA_N cos²θ + EPA_T sin²θ)`. Its weight
and its wind go to the legs of the nearest level.

**Feed lines** — the coax, waveguides and ladder from the base to the highest
appurtenance: their EPA and their weight per metre of tower. Zero for none.

# Wind (TIA-222-H)
- **Basic wind speed** — V of TIA-222-H, the 3-second gust at 10 m for the
  risk category of the structure.
- **Exposure** B, C or D, **topographic category** 1 to 4 and, for 2 to 4,
  the **crest height**; the **site elevation** above sea level gives Ke.
- **Service wind cases** — the same wind with the service speed (60 mph,
  26.8 m/s, unless the owner gives another), for the deflections and the
  twist of the antennas.

Every panel is a section of TIA-222-H 2.6.11: its solidity ε is the projected
area of the members of one face (both legs, its diagonals and the horizontal
above it) over its gross area; `qz = 0.00256 Kz Kzt Ke Kd V²` (psf, V in mph)
with Kd = 0.85 at its mid-height; `CF = 4ε² − 5.9ε + 4` (square) or
`3.4ε² − 4.7ε + 3.4` (triangular); `(EPA)S = CF (Df ΣAf + Dr ΣAr Rr)` with the
direction factors of table 2-7 and Rr of the round members; and the force
`qz Gh (EPA)S` with the gust factor Gh (0.85 to 1.0 by the height). Half of it
goes to the legs at each end of the panel. The feed lines add their EPA to the
panels they run along. The directions are 0° and 45° for a square tower, 0°,
60° and 90° for a triangular one.

The combinations are TIA-222-H 2.3.2: `1.2 D + 1.0 W` and `0.9 D + 1.0 W` for
every direction, `1.0 D + 1.0 Ws` with the service wind, and an envelope of
each group.

Not generated yet: ice, the earthquake of TIA-222-H 2.7, the pattern loads of
3.7 and guyed masts; a monopole is Define → Create Monopole. The steel check is AISC 360; the TIA-222-H
member strengths are in `core.design.tia222` for scripts. The wind functions
are a port of openXtorre and are pinned against its own results.
