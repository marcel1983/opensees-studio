"""The ACI 350.3-20 earthquake of a planned rectangular concrete tank (phase T4).

:func:`plan_tank_seismic` adds to what :func:`~opensees_studio.core.tanks.concrete.plan_concrete_tank`
plans, for an earthquake along X and one along Y (each cell its own body of
liquid, ``L`` and ``B`` its inside length and width, every cell full):

* ``EQ X IMPULSIVE``: the walls' own inertia ``Ci I ε / Ri`` times their weight
  per area, as a load along X on every wall (across and along the earthquake),
  the roof's ``Ci I / Ri`` times its weight per area, and on the walls across
  the earthquake of each cell half the impulsive force ``Pi`` with the linear
  distribution of R5.3.1, spread over the cell's wall between centre lines (joint pattern
  ``EQ X impulsive pressure``), all pushing along +X;
* ``EQ X CONVECTIVE``: half ``Pc`` on the same walls the same way;
* ``EQ V`` (a combination): the vertical acceleration of 4.1.4.2, ``üv`` times
  the liquid of every cell;
* ``EQ X`` (a combination): the square root of the sum of the squares of the
  three (5.3.2), a ± peak;
* the strength combinations of ACI 350-20 9.2.1 with E: ``1.2(D + F) + 1.0EX``
  (Eq. 9-5, no L, no S) and ``0.9D + 1.2F + 1.0EX`` (Eq. 9-7), with ``+ 1.6H``
  (and ``0.6H`` where it reduces) when there is soil. 9.2.7 takes ``Sd = 1``
  for them, so they have no service combination.

The tank then rests on horizontal springs too (``horizontal_subgrade_modulus``
per area of the bottom slab, X and Y) instead of two held joints, so the base
shear spreads under the slab. Not included: the dynamic earth pressure of
Chapter 8, the empty tank's own inertia, the sloshing wave height (Chapter 7)
and the flexibility of the walls (``Ci = SDS``, the rigid-wall choice of
R9.2.4).

No Qt, no OpenSees.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from opensees_studio.core.tanks.aci350_3 import (
    MIN_VERTICAL_RATIO,
    RESPONSE_MODIFICATION,
    RectangularTankForces,
    RectangularTankSeismic,
    convective_per_height,
    impulsive_per_height,
    rectangular_tank_forces,
)
from opensees_studio.core.units import UnitSystem, length_scale
from opensees_studio.core.warehouse import portable, pressure_from_kpa

if TYPE_CHECKING:
    from opensees_studio.core.generated import GeneratedModel
    from opensees_studio.core.project import Project
    from opensees_studio.core.tanks.circular import CircularTankSpec
    from opensees_studio.core.tanks.concrete import (
        ConcreteTank,
        ConcreteTankLoads,
        ConcreteTankSpec,
    )

#: The cases the earthquake adds, per direction.
SEISMIC_CASES = ("EQ X IMPULSIVE", "EQ X CONVECTIVE", "EQ Y IMPULSIVE", "EQ Y CONVECTIVE")


@dataclass(frozen=True)
class ConcreteTankSeismic:
    """The site and the tank's type for ACI 350.3-20 (SI)."""

    sds: float = 1.0
    sd1: float = 0.6
    tl: float = 8.0
    """Long-period transition period TL, s."""
    importance: float = 1.25
    """Table 4.1.1a: 1.0 (risk category I, II), 1.25 (III), 1.5 (IV)."""
    structure: str = "fixed or hinged base"
    """A key of :data:`~opensees_studio.core.tanks.aci350_3.RESPONSE_MODIFICATION`."""
    vertical_ratio: float = MIN_VERTICAL_RATIO
    horizontal_subgrade_modulus: float | None = None
    """kN/m³ along X and Y under the bottom slab; ``None`` takes the vertical one."""

    def factors(self, buried: bool) -> tuple[float, float]:
        """``(Ri, Rc)`` of Table 4.1.1b. Buried: the liquid's surface at rest at or below
        the ground; a partly buried tank takes the on-grade Ri (the smaller one)."""
        on_grade, under, rc = RESPONSE_MODIFICATION[self.structure]
        return (under if buried else on_grade), rc


@dataclass
class TankSeismicSummary:
    """The forces of each direction, for the wizard and the notes."""

    forces: dict[str, RectangularTankForces]
    ri: float
    rc: float


def _cell_size(spec: ConcreteTankSpec, direction: str) -> tuple[float, float]:
    """Inside ``(L, B)`` of a cell for an earthquake along ``direction`` (project units)."""
    along = spec.length / spec.cells_x if direction == "X" else spec.width / spec.cells_y
    across = spec.width / spec.cells_y if direction == "X" else spec.length / spec.cells_x

    # Each cell is bounded by walls or partitions: take off half of each.
    def inside(span: float, cells: int) -> float:
        walls = (
            spec.wall_thickness
            if cells == 1
            else (spec.wall_thickness + spec.partition_thickness) / 2.0
        )
        return span - walls

    cells_along = spec.cells_x if direction == "X" else spec.cells_y
    cells_across = spec.cells_y if direction == "X" else spec.cells_x
    return inside(along, cells_along), inside(across, cells_across)


def plan_tank_seismic(
    spec: ConcreteTankSpec,
    loads: ConcreteTankLoads,
    seismic: ConcreteTankSeismic,
    units: UnitSystem,
    tank: ConcreteTank,
    scratch: Project,
    model: GeneratedModel,
    patterns: dict[str, int],
    thickness: dict[int, float],
) -> TankSeismicSummary:
    """Loads of the earthquake cases (pattern ids by case name in ``patterns``).

    ``thickness`` is the plate thickness of each shell (project units).
    """
    from opensees_studio.core.joint_patterns import JointPattern
    from opensees_studio.core.loads import SurfaceLoad
    from opensees_studio.core.tanks.concrete import ConcreteTankError, _unique_pattern_name

    metres = length_scale(units, UnitSystem.SI_M_N)
    buried = spec.backfill_height >= spec.water_depth > 0.0
    ri, rc = seismic.factors(buried)
    roof_weight_per_area = loads.roof_dead
    coords = {n.id: n.coords for n in tank.nodes}
    elements = {e.id: e for e in tank.elements}
    walls = set(tank.members["walls"]) | set(tank.members["partitions"])
    roof = list(tank.members["roof"])
    forces: dict[str, RectangularTankForces] = {}
    directions: tuple[tuple[Literal["X", "Y"], int], ...] = (("X", 0), ("Y", 1))
    for direction, axis in directions:
        length, width = _cell_size(spec, direction)
        if length <= 0.0 or width <= 0.0:
            raise ConcreteTankError("The walls leave no room inside the cells.")
        f = rectangular_tank_forces(
            RectangularTankSeismic(
                length=length * metres,
                width=width * metres,
                liquid_depth=spec.water_depth * metres,
                wall_height=spec.wall_height * metres,
                wall_thickness=spec.wall_thickness * metres,
                sds=seismic.sds,
                sd1=seismic.sd1,
                tl=seismic.tl,
                importance=seismic.importance,
                ri=ri,
                rc=rc,
                vertical_ratio=seismic.vertical_ratio,
                concrete_unit_weight=loads.concrete_unit_weight,
                liquid_unit_weight=loads.water_unit_weight,
                roof_weight=0.0,
            )
        )
        forces[direction] = f
        depth = spec.water_depth * metres
        # Spread over the modelled wall (between centre lines), so the walls get
        # the whole force: the inside width B only enters Wi and Wc.
        across_cells = spec.cells_y if direction == "X" else spec.cells_x
        b = (spec.width if direction == "X" else spec.length) / across_cells * metres
        z0 = spec.origin[2]
        for kind, force, height, per in (
            ("IMPULSIVE", f.pi, f.hi, impulsive_per_height),
            ("CONVECTIVE", f.pc, f.hc, convective_per_height),
        ):
            values = {}
            for nid, c in coords.items():
                y = (c[2] - z0) * metres
                p = per(force, depth, height, y) / b
                if p != 0.0:
                    values[nid] = portable(pressure_from_kpa(p, units))
            pattern = JointPattern(
                id=scratch.next_joint_pattern_id() + len(model.joint_patterns),
                name=_unique_pattern_name(scratch, f"EQ {direction} {kind.lower()} pressure"),
                values=values,
            )
            model.joint_patterns.append(pattern)
            # The walls across the earthquake: every node at the same X (or Y).
            # (Only below the liquid's surface: the pressure stops there, and a joint
            # on the surface would carry it into the shell above.)
            top = z0 + spec.water_depth + 1e-9
            across = [
                e
                for e in sorted(walls)
                if len({round(coords[n][axis], 9) for n in elements[e].nodes}) == 1
                and max(coords[n][2] for n in elements[e].nodes) <= top
            ]
            items = []
            for e in across:
                # Each cell on either side of a partition pushes it the same way.
                sides = sum(1 for cell in tank.cell_walls.values() for s, _ in cell if s == e)
                items.append(
                    SurfaceLoad(
                        element_id=e,
                        value=float(sides),
                        direction=direction,
                        joint_pattern_id=pattern.id,
                    )
                )
            if kind == "IMPULSIVE":
                k = f.ci * seismic.importance / ri
                for e in sorted(walls):
                    w = loads.concrete_unit_weight * thickness[e] * metres * f.epsilon * k
                    items.append(
                        SurfaceLoad(
                            element_id=e,
                            value=portable(pressure_from_kpa(w, units)),
                            direction=direction,
                        )
                    )
                for e in roof:
                    w = (
                        loads.concrete_unit_weight * thickness[e] * metres + roof_weight_per_area
                    ) * k
                    items.append(
                        SurfaceLoad(
                            element_id=e,
                            value=portable(pressure_from_kpa(w, units)),
                            direction=direction,
                        )
                    )
            model.pattern_loads.append((patterns[f"EQ {direction} {kind}"], "surface_loads", items))
    return TankSeismicSummary(forces=forces, ri=ri, rc=rc)


def plan_circular_seismic(
    spec: CircularTankSpec,
    loads: ConcreteTankLoads,
    seismic: ConcreteTankSeismic,
    units: UnitSystem,
    tank: ConcreteTank,
    scratch: Project,
    model: GeneratedModel,
    patterns: dict[str, int],
    thickness: dict[int, float],
) -> TankSeismicSummary:
    """The earthquake of a circular tank (ACI 350.3-20 9.3 and 5.3.3).

    On the wall below the liquid's surface, the impulsive and the convective
    pressure normal to it, ``(2 Piy / π r) cos θ`` (R5.3.3, ``Piy`` the R5.3.1
    linear distribution of half the force; ``θ`` from the earthquake's
    direction), outwards on the leading half and inwards on the trailing one,
    so the wall takes ``Pi`` (and ``Pc``) in all, as 5.3.3 asks. The
    convective pressure takes the same ``cos θ`` shape and total.
    The walls' and the roof's own inertia as for a rectangular tank.
    """
    from opensees_studio.core.joint_patterns import JointPattern
    from opensees_studio.core.loads import SurfaceLoad
    from opensees_studio.core.tanks.aci350_3_circular import (
        CircularTankSeismic,
        circular_tank_forces,
    )
    from opensees_studio.core.tanks.concrete import (
        ConcreteTankError,
        _unique_pattern_name,
        concrete_modulus_mpa,
    )

    metres = length_scale(units, UnitSystem.SI_M_N)
    buried = spec.backfill_height >= spec.water_depth > 0.0
    ri, rc = seismic.factors(buried)
    rigid = seismic.structure != "fixed or hinged base"
    inside = (spec.diameter - spec.wall_thickness) * metres
    if inside <= 0.0:
        raise ConcreteTankError("The wall leaves no room inside the tank.")
    f = circular_tank_forces(
        CircularTankSeismic(
            diameter=inside,
            liquid_depth=spec.water_depth * metres,
            wall_height=spec.wall_height * metres,
            wall_thickness=spec.wall_thickness * metres,
            sds=seismic.sds,
            sd1=seismic.sd1,
            tl=seismic.tl,
            importance=seismic.importance,
            ri=ri,
            rc=rc,
            vertical_ratio=seismic.vertical_ratio,
            concrete_unit_weight=loads.concrete_unit_weight,
            liquid_unit_weight=loads.water_unit_weight,
            ec=None if rigid else concrete_modulus_mpa(loads.fc),
        )
    )
    coords = {n.id: n.coords for n in tank.nodes}
    elements = {e.id: e for e in tank.elements}
    walls = sorted(tank.members["walls"])
    roof = list(tank.members["roof"])
    depth = spec.water_depth * metres
    r_model = spec.radius * metres
    ox, oy, z0 = spec.origin
    top = z0 + spec.water_depth + 1e-9
    wet = [e for e in walls if max(coords[n][2] for n in elements[e].nodes) <= top]
    k = f.ci * seismic.importance / ri
    directions: tuple[tuple[Literal["X", "Y"], int], ...] = (("X", 0), ("Y", 1))
    for direction, axis in directions:
        centre = (ox, oy)[axis]
        for kind, force, height, per in (
            ("IMPULSIVE", f.pi, f.hi, impulsive_per_height),
            ("CONVECTIVE", f.pc, f.hc, convective_per_height),
        ):
            values = {}
            for nid, c in coords.items():
                cos = (c[axis] - centre) / spec.radius
                y = (c[2] - z0) * metres
                p = 2.0 * per(force, depth, height, y) / (math.pi * r_model) * cos
                if abs(p) > 0.0:
                    values[nid] = portable(pressure_from_kpa(p, units))
            pattern = JointPattern(
                id=scratch.next_joint_pattern_id() + len(model.joint_patterns),
                name=_unique_pattern_name(scratch, f"EQ {direction} {kind.lower()} pressure"),
                values=values,
            )
            model.joint_patterns.append(pattern)
            items = [
                SurfaceLoad(
                    element_id=e, value=1.0, direction="normal", joint_pattern_id=pattern.id
                )
                for e in wet
            ]
            if kind == "IMPULSIVE":
                for e in walls:
                    w = loads.concrete_unit_weight * thickness[e] * metres * f.epsilon * k
                    items.append(
                        SurfaceLoad(
                            element_id=e,
                            value=portable(pressure_from_kpa(w, units)),
                            direction=direction,
                        )
                    )
                for e in roof:
                    w = (loads.concrete_unit_weight * thickness[e] * metres + loads.roof_dead) * k
                    items.append(
                        SurfaceLoad(
                            element_id=e,
                            value=portable(pressure_from_kpa(w, units)),
                            direction=direction,
                        )
                    )
            model.pattern_loads.append((patterns[f"EQ {direction} {kind}"], "surface_loads", items))
    return TankSeismicSummary(forces={"X": f, "Y": f}, ri=ri, rc=rc)


def seismic_combinations(
    model: GeneratedModel,
    first_id: int,
    taken: set[str],
    *,
    dead: list[int],
    water: list[int],
    cases: dict[str, int],
    soil: list[int],
    vertical_acceleration: float,
) -> None:
    """``EQ V``, ``EQ X``, ``EQ Y`` and the strength combinations of 9.2.1 with E.

    Ids continue from ``first_id`` past the combinations ``model`` already has.
    """
    from opensees_studio.core.combinations import CombinationTerm, LoadCombination

    def add(name: str, terms: list[Any], kind: str = "LinearAdd") -> int | None:
        if name in taken:
            return None
        combo = LoadCombination(
            id=first_id + len(model.combinations),
            name=name,
            combination_type=kind,  # type: ignore[arg-type]
            terms=terms,
        )
        model.combinations.append(combo)
        return combo.id

    vertical = add(
        "EQ V",
        [CombinationTerm(ref_id=w, factor=portable(vertical_acceleration)) for w in water],
    )
    for direction in ("X", "Y"):
        terms = [
            CombinationTerm(ref_id=cases[f"EQ {direction} IMPULSIVE"]),
            CombinationTerm(ref_id=cases[f"EQ {direction} CONVECTIVE"]),
        ]
        if vertical is not None:
            terms.append(CombinationTerm(ref_id=vertical, source="combination"))
        eq = add(f"EQ {direction}", terms, "SRSS")
        if eq is None:
            continue

        def combo(name: str, d: float, f: float, h: float, eq: int = eq) -> None:
            t = [CombinationTerm(ref_id=i, factor=d) for i in dead]
            t += [CombinationTerm(ref_id=i, factor=f) for i in water]
            t += [CombinationTerm(ref_id=i, factor=h) for i in soil]
            t.append(CombinationTerm(ref_id=eq, source="combination"))
            add(name, t)

        e = f"1.0E{direction}"
        if soil:
            combo(f"1.2(D + F) + {e} + 1.6H", 1.2, 1.2, 1.6)
            combo(f"1.2(D + F) + {e} + 0.6H", 1.2, 1.2, 0.6)
            combo(f"0.9D + 1.2F + {e} + 1.6H", 0.9, 1.2, 1.6)
        else:
            combo(f"1.2(D + F) + {e}", 1.2, 1.2, 0.0)
            combo(f"0.9D + 1.2F + {e}", 0.9, 1.2, 0.0)


__all__ = [
    "SEISMIC_CASES",
    "ConcreteTankSeismic",
    "TankSeismicSummary",
    "plan_circular_seismic",
    "plan_tank_seismic",
    "seismic_combinations",
]
