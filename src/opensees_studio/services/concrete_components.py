"""Joints, walls, coupling beams and slab-column connections at the target displacement.

What ACI 369.1-22 has for a concrete building besides its beams and columns
(:mod:`services.concrete_hinges`), in one table: :mod:`services.nsp_joints`,
:mod:`services.nsp_walls` and :mod:`services.nsp_slab_columns`. No Qt.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from opensees_studio.core.design.nsp_model import NspSettings
from opensees_studio.core.design.settings import DesignSettings
from opensees_studio.core.i18n import resource
from opensees_studio.core.number_format import format_number
from opensees_studio.services.nsp_component import (
    FORCE_CONTROLLED,
    JOINT_YIELDS,
    ComponentState,
    TargetState,
)
from opensees_studio.services.nsp_joints import joint_states
from opensees_studio.services.nsp_slab_columns import slab_column_states
from opensees_studio.services.nsp_walls import coupling_states, wall_states
from opensees_studio.services.results import PushoverResults
from opensees_studio.services.steel_hinges import target_step

_TEXTS = resource("es_concrete_components")

COMPONENT_TITLE = "Concrete joints, walls and slab-column connections at δt — ACI 369.1-22"

COMPONENT_HEADERS = [
    "Component",
    "Where",
    "Type",
    "N/(Ag f'cE)",
    "V/Vo",
    "Measure",
    "Demand",
    "IO limit",
    "LS limit",
    "CP limit",
    "ACI 369.1-22",
    "Level met",
]


def component_states(state: TargetState) -> list[ComponentState]:
    """Every component, the notes of what could not be read on ``state.notes``."""
    return [
        *wall_states(state),
        *coupling_states(state),
        *joint_states(state),
        *slab_column_states(state),
    ]


def component_rows(states: list[ComponentState]) -> list[list[str]]:
    """One table row per component, the one nearest to (or furthest past) CP first."""

    def limit(s: ComponentState, value: float) -> str:
        return "—" if s.limits.elastic else format_number(value)

    return [
        [
            s.label,
            s.where,
            s.kind,
            "—" if s.axial_ratio is None else format_number(s.axial_ratio),
            format_number(s.shear_ratio),
            s.measure,
            "—" if s.value is None else format_number(s.value),
            limit(s, s.limits.io),
            limit(s, s.limits.ls),
            limit(s, s.limits.cp),
            s.limits.table,
            s.state,
        ]
        for s in sorted(states, key=lambda s: -s.demand)
    ]


def summary(states: list[ComponentState]) -> dict[str, int]:
    """How many meet each level, and how many joints yield (:data:`JOINT_YIELDS`)."""
    counts = Counter(s.state for s in states)
    return {level: counts[level] for level in ("IO", "LS", "CP", ">CP", JOINT_YIELDS)}


def at_target(
    project: Any, results: Mapping[int, Any], nsp: NspSettings, delta_t: float
) -> tuple[list[ComponentState], list[str]]:
    """The components of the pushover of ``nsp`` at the step that reaches ``δt``, and notes."""
    curve = results.get(nsp.pushover_case_id or -1)
    if not isinstance(curve, PushoverResults) or not len(curve.control_disp):
        return [], []
    settings = project.design if project.design is not None else DesignSettings()
    state = TargetState(project, curve, settings, nsp.concrete_hinges, target_step(curve, delta_t))
    return component_states(state), state.notes


#: The report's Spanish (``report_i18n`` reads this table too).
SPANISH_COMPONENTS: dict[str, str] = {
    **_TEXTS["SPANISH_COMPONENTS"],
    COMPONENT_TITLE: _TEXTS["SPANISH_COMPONENTS_by_constant"]["COMPONENT_TITLE"],
    FORCE_CONTROLLED: _TEXTS["SPANISH_COMPONENTS_by_constant"]["FORCE_CONTROLLED"],
    JOINT_YIELDS: _TEXTS["SPANISH_COMPONENTS_by_constant"]["JOINT_YIELDS"],
}
_ENDS = {"bottom": "abajo", "top": "arriba"}


def component_phrase(text: str) -> str | None:
    """``text`` in Spanish when it is the end of a storey of a wall, else None."""
    storey, comma, end = text.rpartition(", ")
    return f"{storey}, {_ENDS[end]}" if comma and end in _ENDS else None


__all__ = [
    "COMPONENT_HEADERS",
    "COMPONENT_TITLE",
    "SPANISH_COMPONENTS",
    "ComponentState",
    "at_target",
    "component_phrase",
    "component_rows",
    "component_states",
    "summary",
]
