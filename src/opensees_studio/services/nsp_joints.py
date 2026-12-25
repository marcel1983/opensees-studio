"""Beam-column joints on a pushover: ACI 369.1-22 4.2.2.2.8 and 4.2.3.2.

At the target step the shear of a joint is ``|Σ M / jd| - Vcol``: the moments of the
beams at the column's faces, summed with their sign (a beam that hogs on one side and
sags on the other pull the joint the same way), over ``jd = 0.9 d``, less the mean shear
of the columns above and below. It is compared with ``VJ`` of Eq. (4.2.3.2.2a).

A model of bars with rigid joints has no shear strain in the joint. So one under its
strength is elastic; one past it is reported as yielding, with the deformations of
Table 4.2.2.2.2d that a model of the joint has to be compared with. No Qt.
"""

from __future__ import annotations

import numpy as np

from opensees_studio.core.design import aci369
from opensees_studio.core.design import aci369_components as tables
from opensees_studio.core.design.aci318 import section_depths
from opensees_studio.core.labels import node_label
from opensees_studio.services.nsp_component import ComponentState, TargetState
from opensees_studio.services.rc_frame_geometry import (
    DIRECTIONS,
    Joint,
    RcFrame,
    RcMember,
    rc_frame,
)

_KINDS: dict[tables.JointKind, str] = {
    "interior": "Interior joint",
    "exterior": "Exterior joint",
    "knee": "Knee joint",
}
_UP = np.array([0.0, 0.0, 1.0])


def _end_force(
    state: TargetState, member: RcMember, node: int
) -> tuple[np.ndarray, np.ndarray] | None:
    """Global force and moment the joint applies to the end of ``member`` at ``node``."""
    forces = state.curve.element_forces.get(member.element.id)
    if forces is None or state.step >= len(forces):
        return None
    row = np.asarray(forces[state.step], dtype=float)
    first = member.element.nodes[0] == node
    x, y, z = member.axis, member.local_y, member.local_z
    if row.size == 6:
        n, v, m = row[:3] if first else row[3:]
        return n * x + v * y, m * z
    if row.size != 12:
        return None
    f = row[:6] if first else row[6:]
    return f[0] * x + f[1] * y + f[2] * z, f[3] * x + f[4] * y + f[5] * z


def _shear(
    state: TargetState, frame: RcFrame, joint: Joint, beams: list[int], along: np.ndarray, hc: float
) -> float | None:
    """The horizontal shear of ``joint`` along the unit vector ``along``."""
    about = np.cross(along, _UP)
    couple = 0.0
    for eid in beams:
        beam = frame.members[eid]
        end = _end_force(state, beam, joint.node_id)
        if end is None:
            return None
        into = beam.axis if beam.element.nodes[0] == joint.node_id else -beam.axis
        moment = float((end[1] - hc / 2.0 * np.cross(into, end[0])) @ about)
        axis = "y" if abs(float(beam.local_y @ _UP)) >= abs(float(beam.local_z @ _UP)) else "z"
        # Between the centres of the outer fibres: half a fibre is missing at each face.
        depths = [section_depths(beam.rc, axis, s) for s in (1.0, -1.0)]  # type: ignore[arg-type]
        depth = min(d + (beam.depth_along(_UP) - h) / 2.0 for h, d in depths)
        couple += moment / (0.9 * depth)
    shears = []
    for eid in (*joint.below, *joint.above):
        end = _end_force(state, frame.members[eid], joint.node_id)
        if end is None:
            return None
        shears.append(abs(float(end[0] @ along)))
    return max(abs(couple) - sum(shears) / len(shears), 0.0)


def _joint_state(
    state: TargetState, frame: RcFrame, joint: Joint, name: str
) -> ComponentState | None:
    along = DIRECTIONS[name]
    beams = joint.beams[name]
    column = frame.members[joint.below[0]]
    hc = column.depth_along(along)
    across = DIRECTIONS["Y" if name == "X" else "X"]
    bc = column.depth_along(across)
    shear = _shear(state, frame, joint, beams, along, hc)
    if shear is None:
        return None
    kind: tables.JointKind
    if not joint.above:
        kind = "knee" if len(beams) == 1 else "exterior"
    else:
        kind = "interior" if len(beams) >= 2 else "exterior"
    axial = 0.0
    if joint.above:
        end = _end_force(state, frame.members[joint.above[0]], joint.node_id)
        axial = max(float(end[0] @ _UP), 0.0) if end is not None else 0.0
    fc = column.rc.fc * (aci369.EXPECTED_CONCRETE if state.choices.nominal_strengths else 1.0)
    ratio = axial / (column.geometry.gross_area * fc)
    sections = [frame.members[b].geometry for b in beams]
    hooped = state.choices.joints_hooped
    gamma = tables.joint_gamma(
        kind,
        transverse_beams=len(joint.beams["Y" if name == "X" else "X"]) >= 2,
        hooped=hooped,
        hc_hb=hc / max(g.h for g in sections),
        axial_ratio=ratio,
    )
    width = tables.joint_width(sum(g.b for g in sections) / len(sections), bc, hc)
    strength = tables.joint_strength(gamma, hc * width, fc, state.concrete.lam, state.mpa)
    demand = shear / strength
    limits = tables.joint_limits(
        interior=kind == "interior", axial_ratio=ratio, hooped=hooped, shear_ratio=demand
    )
    return ComponentState(
        label=node_label(state.project.node(joint.node_id)),
        where=name,
        kind=_KINDS[kind],
        axial_ratio=ratio,
        shear_ratio=demand,
        measure="Joint shear strain",
        value=0.0 if demand <= 1.0 else None,
        limits=limits,
    )


def joint_states(state: TargetState) -> list[ComponentState]:
    """Every joint of concrete beams on a concrete column, in each direction with beams."""
    frame = rc_frame(state.project, state.concrete)
    out = []
    for joint in frame.joints.values():
        if not joint.below:
            continue
        for name, beams in joint.beams.items():
            if beams and (found := _joint_state(state, frame, joint, name)) is not None:
                out.append(found)
    return out


__all__ = ["joint_states"]
