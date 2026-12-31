---
title: Tools → Draw Arc
group: Edit and tools
summary: Draw a curved member with three clicks.
see_also: define.curved_member, tools.draw_frame, design.steel_check
order: 792
---

Click the **two ends** of the member, then **any point the arc passes through**.
The ends may be existing nodes or grid intersections (a node is created if there is
none there); the third point only shapes the arc and gets no node of its own. A
dashed preview shows the arc under the pointer. **Esc** starts over.

The arc becomes straight frame elements whose joints lie on the circle: 16 for a
semicircle and never fewer than 8. They are one undo step, and the steel
check takes them as one member. For another number of pieces, a parabola or exact
numbers, use Define → Create Curved Member.

- The plane of the arc is the plane of the three points. In a 2D model it is the
  model's own.
- **Section** — the Section box of the Tools toolbar, as in Draw Frame. A
  nonprismatic section is refused: its taper would repeat in every piece.
- Three points in line make no arc: the status bar says so, and the tool waits for
  another third point.
