"""Slab-column connections on a pushover: ACI 369.1-22 4.4.2.2.

The columns are those of Design → Slabs. ``Vg`` is what the slab hands to the column at
the first step of the push (gravity) and ``Vo`` the punching strength of ACI 318 22.6
without φ. The plastic rotation is the rotation of the joint in each plan direction at
the target step less the yield rotation of R4.4.2.2, 0.01: the chord of the slab is
taken as level, as it is between columns that shorten alike. Where a zero-length element
joins the slab to the column, the end that turns more counts. A force-controlled
connection has instead the shear stress of the target step, with its moments, over the
lower-bound strength. No Qt.
"""

from __future__ import annotations

from opensees_studio.core.design import aci369
from opensees_studio.core.design import aci369_components as tables
from opensees_studio.core.labels import node_label
from opensees_studio.services.nsp_component import (
    FORCE_CONTROLLED,
    GRAVITY,
    TARGET,
    ComponentState,
    TargetState,
)
from opensees_studio.services.slab_design import (
    column_transfer,
    two_way_ratio,
    two_way_strength,
)


def slab_column_states(state: TargetState) -> list[ComponentState]:
    """Every column of every slab of the design settings, the direction that turns more."""
    out = []
    factor = aci369.EXPECTED_CONCRETE if state.choices.nominal_strengths else 1.0
    for design in state.settings.slabs:
        for column in design.columns:
            node = column.node_id
            if node not in state.curve.node_disp:
                continue
            beyond = state.beyond_hinge(node)
            transfer = column_transfer(state.project, state.slices[GRAVITY], node)
            if not transfer.any():
                transfer = column_transfer(state.project, state.slices[GRAVITY], beyond)
            strength = two_way_strength(state.project, design, column, factor)
            ratio = abs(float(transfer[2])) / strength
            limits = tables.slab_column_limits(ratio, state.choices.slab_continuity_bars)
            turns = [
                (abs(float(state.motion(n)[1][axis])), name)
                for n in {node, beyond}
                for axis, name in ((1, "X"), (0, "Y"))
            ]
            rotation, name = max(turns)
            value = max(rotation - tables.SLAB_YIELD_ROTATION, 0.0)
            if limits.elastic:
                lower = factor / aci369.EXPECTED_CONCRETE
                value = two_way_ratio(state.project, state.slices[TARGET], design, column, lower)
            out.append(
                ComponentState(
                    label=node_label(state.project.node(node)),
                    where=f"{design.name}, {name}",
                    kind="Slab-column connection",
                    axial_ratio=None,
                    shear_ratio=ratio,
                    measure=FORCE_CONTROLLED if limits.elastic else "Plastic rotation [rad]",
                    value=value,
                    limits=limits,
                )
            )
    return out


__all__ = ["slab_column_states"]
