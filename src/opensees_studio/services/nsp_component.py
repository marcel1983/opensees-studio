"""What the ACI 369.1-22 checks of joints, walls and slabs on a pushover share.

A :class:`ComponentState` is one row of their table, and :class:`TargetState` the
pushover read at its first step (gravity) and at the target displacement. No Qt.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

import numpy as np

from opensees_studio.core.design.aisc342 import HingeLimits
from opensees_studio.core.design.nsp_model import ConcreteHingeSettings
from opensees_studio.core.design.settings import ConcreteDesign, DesignSettings
from opensees_studio.core.units import UnitSystem, length_scale, stress_scale
from opensees_studio.services.concrete_design import LoadSetDemands
from opensees_studio.services.results import PushoverResults, StaticResults
from opensees_studio.services.steel_design import static_field
from opensees_studio.services.steel_hinges import global_motion
from opensees_studio.services.wall_members import ShellForces

GRAVITY, TARGET = 0, 1
FORCE_CONTROLLED = "Force-controlled, demand / strength"
JOINT_YIELDS = "Yields: model it"
"""A joint past its strength: its deformation is not in a model with rigid joints."""


@dataclass(frozen=True)
class ComponentState:
    """One joint, wall, coupling beam or slab-column connection at the target displacement."""

    label: str
    where: str
    kind: str
    axial_ratio: float | None
    shear_ratio: float
    """Of the shear to the shear strength that sorts the component in its table."""
    measure: str
    """What ``value`` and the limits are: a rotation, a drift ratio, a strength ratio."""
    value: float | None
    """None where the model does not give it (a joint past its strength)."""
    limits: HingeLimits

    @property
    def state(self) -> str:
        if self.value is None:
            return JOINT_YIELDS
        if self.limits.elastic:
            return "IO" if self.value <= 1.0 else ">CP"
        return self.limits.state(self.value)

    @property
    def demand(self) -> float:
        """The value over its CP limit, to sort the rows."""
        if self.value is None:
            return math.inf
        if self.limits.elastic or self.value <= 0.0:
            return self.value
        return self.value / self.limits.cp if self.limits.cp > 0.0 else math.inf


def force_controlled(table: str) -> HingeLimits:
    """No deformation is permitted: the strength ratio decides."""
    return HingeLimits(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, table, elastic=True)


@dataclass
class TargetState:
    """The pushover of a project at gravity (step 0) and at the target step."""

    project: Any
    curve: PushoverResults
    settings: DesignSettings
    choices: ConcreteHingeSettings
    step: int
    notes: list[str] = field(default_factory=list)

    @property
    def concrete(self) -> ConcreteDesign:
        return self.settings.concrete or ConcreteDesign()

    @cached_property
    def mpa(self) -> float:
        return stress_scale(UnitSystem.SI_MM_N, self.project.meta.units)

    @cached_property
    def mm(self) -> float:
        return length_scale(UnitSystem.SI_MM_N, self.project.meta.units)

    @cached_property
    def slices(self) -> dict[int, StaticResults]:
        """The two steps as the results of static cases, for the services that read those."""
        return {k: self._slice(step) for k, step in ((GRAVITY, 0), (TARGET, self.step))}

    def _slice(self, step: int) -> StaticResults:
        def row(values: dict[int, np.ndarray]) -> dict[int, np.ndarray]:
            return {k: v[step : step + 1] for k, v in values.items() if step < len(v)}

        # No analysis case has this id: a diagram takes no loads along the members, whose
        # ends are all that is read here.
        return StaticResults(
            case_id=-1,
            case_name=self.curve.case_name,
            n_steps=1,
            node_disp=row(self.curve.node_disp),
            element_forces=row(self.curve.element_forces),
        )

    @cached_property
    def demands(self) -> LoadSetDemands:
        fields = {k: static_field(self.project, found) for k, found in self.slices.items()}
        alternatives = [("Gravity", {GRAVITY: 1.0}), ("δt", {TARGET: 1.0})]
        return LoadSetDemands(fields=fields, alternatives=alternatives)

    @cached_property
    def shells(self) -> ShellForces:
        return ShellForces(self.project, self.slices)

    @cached_property
    def coords(self) -> dict[int, np.ndarray]:
        return {n.id: np.asarray(n.coords, dtype=float) for n in self.project.nodes}

    @cached_property
    def _twins(self) -> dict[int, list[int]]:
        """Node → the nodes a zero-length element (a lumped hinge) ties it to."""
        out: dict[int, list[int]] = {}
        for element in self.project.elements:
            nodes = element.nodes
            if len(nodes) != 2 or np.linalg.norm(self.coords[nodes[1]] - self.coords[nodes[0]]):
                continue
            for a, b in (nodes, nodes[::-1]):
                out.setdefault(a, []).append(b)
        return out

    def beyond_hinge(self, node: int, inside: Sequence[int] = ()) -> int:
        """The node across a zero-length element at ``node``, itself without one."""
        others = [n for n in self._twins.get(node, []) if n not in inside]
        return others[0] if len(others) == 1 else node

    def motion(self, node: int) -> tuple[np.ndarray, np.ndarray]:
        """Global translation and rotation of a node at the target step (zero if not kept)."""
        values = self.curve.node_disp.get(node)
        if values is None or self.step >= len(values):
            return np.zeros(3), np.zeros(3)
        return global_motion(self.project.ndm, values[self.step])
