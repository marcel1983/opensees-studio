---
title: Assign → Frame → Concrete Hinges (ACI 369.1)
group: Assign — frame
summary: Hinges of ACI 369.1-22 for the concrete beams and columns, generated from their bars.
see_also: assign.hinge, design.target_displacement, analyze.cases, mechanics.pushover, design.concrete_check
order: 1481
---

Puts a hinge at both ends of the concrete beams and columns, so that a pushover shows
where the frame yields and how it loses strength. The members, their bars and their stirrups
are those of Design → Concrete Frame Check: a fibre section of concrete and bars, or the
elastic section made next to it, with the designed bars when there are any.

# Steps
1. Run the **gravity case**. The axial force of the columns and the shear of the beams come
   from it: the last step of a static case, or the first of a pushover.
2. Open the command. With elements selected it works on those; without, on all.
3. Say what controls the ends of the members (below) and look at the table with **Preview**.
4. **OK** puts the hinges in one undo step. Then run the pushover, and assess it with
   Design → Target Displacement.

Do it again after a change of sections, bars or loads: the hinges do not follow them.
**Remove Hinges** takes them out. A member with an elastic section goes back to an elastic
frame and keeps the effective stiffness in its property modifiers.

# The curve of a hinge
It is that of Fig. 3.1.2.2.3(a) of ACI 369.1-22:

- **Up to My** the member is elastic with the stiffness of Table 3.1.2.2.4: 0.2 EcIg for a
  beam, and 0.2 to 0.7 EcIg for a column by its gravity load. It takes the place of the
  property modifiers I22 and I33 of the member. My is the strength without φ, at the
  gravity axial force, for each sense of bending.
- **To Mc** at a plastic rotation **a**. The code asks for the strain hardening and gives no
  value: **Mc / My** is 1.10 unless you change it.
- **Down to c My** at a plastic rotation **b**, in a straight line, which 3.1.2.2.6 permits
  where point D is not known. After b the residual stays: past CP, Target Displacement says so.

a, b and c are those of Tables 4.2.2.2.2a to c, the same that Target Displacement uses.

# The table
- **NUG** — the gravity axial force, compression positive. **EI/EIg** — the stiffness factor.
- **+** and **−** — compression on the positive and on the negative side of the section.
- **Limited by shear** — the member would fail in shear before it yields, so My is lowered to
  the moments that bring out its shear strength.
- **Elastic: ρt under 0.0005** — the tables do not apply. The end stays elastic: check that
  its moment is under My.
- **Elastic: the member goes on** — the member is one piece of a longer one and nothing
  supports it at that joint, so there is no hinge there.

A member with joints of the model along it is skipped: cut it first with Edit → Divide Frames
at Joints. A member that ran with Run's auto-mesh no longer does, or each piece would have
its hinges.

# Splices and anchorage
The project's answers are those of Design → Target Displacement, and both dialogs share
them. **Splices and Anchorage by Member** changes them for some members, each end apart:

- **Short splice or development**, **Short embedment** (beams) or **Developed**.
- **Length provided** — with it the program computes ld of ACI 318 for the largest bar, and
  the stress the bars reach, `fs = 1.25 (lb / ld)^(2/3) fyL` (Eq. 3.5.2). My takes that stress.
  If the length is enough the end counts as developed. In a column the length is checked
  again without 2/3 of d (3.5.3). Without a length, the bars yield and the end takes the
  rotations of a short splice.
- **Hooks** — for an embedment, the length needed is that of a standard hook, not of a straight bar.
- **Ties** — anchored in the core or not.

ld takes the simplified expressions of Table 25.4.2.3, and counts every bar of a beam deeper
than 300 mm as a top bar.

# Limits
- The axial force does not change the strength during the push, and the two axes of a
  column do not interact. Target Displacement does use the largest axial force up to δt.
- Unloading follows the initial stiffness, without pinching: for cyclic or time history
  analysis, edit the Hysteretic materials (named *ACI 369.1 hinge*).
- A beam yields about its horizontal axis only. Joints, walls and slabs get no hinges.
