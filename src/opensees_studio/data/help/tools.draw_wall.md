---
title: Tools → Draw Wall
group: Edit and tools
summary: Click the corners of masonry walls in plan, one wall after the other.
see_also: define.masonry_walls, define.storeys, tools.draw_frame
order: 825
---

Draws **masonry walls**: confined (or reinforced) masonry walls that the masonry
code then confines with columns (castillos) and bond beams (dalas). A wall is a
design object, not an element: drawing one creates no joint.

- The **first click**, on a joint or a grid intersection as with Draw Frame,
  starts the wall. Its elevation is the wall's **base**: draw in plan on the
  storey's level (the Level box of the toolbar sets the working plane).
- The **next click** ends the wall there and starts the next one from the same
  point, so a room is drawn as one chain of clicks. A dashed line previews the
  wall. **Esc** ends the chain; the tool stays armed. Each wall is one undo step.
- **Height** — up to the next storey above the base (Define → Storeys), or
  2.70 m when there is none. **Thickness** — the last wall's, or 15 cm for the
  first one. Change them, and add the doors and windows, in
  Define → Masonry Walls.
- The walls show on the canvas as translucent panels, with the columns in red
  and the beams in blue where the masonry code puts them (MP-001 of Nicaragua so
  far). They hide with the shells (View → Visibility).

Walls are drawn in plan, so the tool needs a 3D model.
