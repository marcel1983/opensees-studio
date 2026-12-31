"""One member of the steel frame check at its stations: the scalar check and the screen.

:func:`services.steel_design.steel_frame_check` reads, for every member, the
demands of every load set at :data:`~services.steel_design.STATIONS` points.
:func:`station_demand` and :func:`station_check` turn one of those points into
the member check; the frame check uses them for every station when it has to.

:func:`screen` finds the same answer for a whole member at once: the ratios of
every station from :mod:`core.design.station_ratios` (numpy, the same
arithmetic as the scalar check), checked against the scalar check at the
stations that decide the result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from typing import Any

import numpy as np

from opensees_studio.core.design import aisc360_torsion, aisi_s100, ec3
from opensees_studio.core.design.aisc360 import (
    Demand,
    MemberCheck,
    Method,
    Steel,
    StrengthMemo,
    TorsionalBracing,
    check_member,
)
from opensees_studio.core.design.calc import LimitStateCheck
from opensees_studio.core.design.station_ratios import aisc_ratios, aisi_ratios
from opensees_studio.services.arch_design import ArchCheck
from opensees_studio.services.plan_curves import PlanCurveCheck

#: One ksi in MPa (the frame check carries one ksi in the project's stresses).
KSI_IN_MPA = 6.894757293168361


@dataclass
class MemberSetup:
    """Everything of one member's check but the demand."""

    shape: Any
    cold: bool
    """True for a cold-formed member (AISI S100), False for AISC 360."""
    steel: Steel
    method: Method
    length_x: float
    length_y: float
    length_ltb: float
    k_x: float
    k_y: float
    net_area: float | None
    shear_lag: float
    p_delta: bool
    memo: StrengthMemo
    ksi: float
    inch: float
    sheeted_side: float
    m_major: str
    m_minor: str
    v_major: str
    v_minor: str
    about_major: bool
    edition: str = "AISC 360-22"
    """The code of the design settings: an AISC 360 edition (360-22 adds H3 torsion of
    HSS) or :data:`core.design.ec3.EDITION`."""
    gamma_m: tuple[float, float, float] = (1.0, 1.0, 1.25)
    """The EN 1993-1-1 partial factors, read only under that code."""
    torsion: TorsionalBracing | None = None
    """How an I-shape is held against twist (AISC 360 E4), read only by that code."""
    arch: ArchCheck | None = None
    """The arch of Design Guide 33 the member is; its demands carry two axial forces."""
    plan_curve: PlanCurveCheck | None = None
    """The beam curved in plan the member is; its demands carry its torsion."""
    memo_out: StrengthMemo = field(default_factory=dict)
    """The strengths of an arch out of its plane (``memo`` keeps those in it)."""

    def planes(self) -> tuple[MemberSetup, MemberSetup]:
        """The check of an arch in its plane and out of it (Design Guide 33, Section 6.5).

        Each takes only its own buckling: the length about the other axis is next to nothing.
        """
        assert self.arch is not None
        short = 1e-3
        along_x = self.arch.in_plane_major
        about_x = replace(self, arch=None, length_y=short * self.length_y, k_y=1.0)
        about_y = replace(self, arch=None, length_x=short * self.length_x, k_x=1.0)
        inside, outside = (about_x, about_y) if along_x else (about_y, about_x)
        return inside, replace(outside, memo=self.memo_out)


@dataclass(frozen=True)
class ArchDemand(Demand):
    """A demand on an arch: the axial forces of the checks in its plane and out of it."""

    axial_in: float = 0.0
    axial_out: float = 0.0


@dataclass(frozen=True)
class PlanCurveDemand(Demand):
    """A demand on a beam curved in plan, with the stresses of its torsion."""

    warping: float = 0.0
    twist: float = 0.0
    warping_shear: float = 0.0


def scalar_only(code: str, shape: Any) -> bool:
    """True when the arrays of :func:`screen` cannot stand for the scalar check: the
    torsion of an HSS under AISC 360-22 (H3), and every member under EN 1993-1-1."""
    return code == ec3.EDITION or (code == "AISC 360-22" and aisc360_torsion.is_hss(shape))


def _curved_demand(
    setup: MemberSetup, demand: Demand, values: Mapping[str, Sequence[float]], k: int
) -> Demand:
    """``demand`` with what the check of a curved member reads besides; itself for others."""
    if setup.arch is None and setup.plan_curve is None:
        return demand
    common = {f.name: getattr(demand, f.name) for f in fields(Demand)}
    if setup.plan_curve is not None:
        return PlanCurveDemand(
            **common,
            warping=values["warping"][k],
            twist=values["twist"][k],
            warping_shear=values["warping_shear"][k],
        )
    return ArchDemand(
        **common,
        axial_in=values["N_in"][k],
        axial_out=values["N_out"][k],
    )


def _larger(a: MemberCheck, b: MemberCheck) -> MemberCheck:
    """Both checks as one: each ratio, with its equation and record, from where it is larger."""
    out = MemberCheck(dict(a.ratios), dict(a.equations), list(dict.fromkeys(a.notes + b.notes)))
    records = {check.name: check for check in a.checks}
    for name, value in b.ratios.items():
        if name not in a.ratios or value > a.ratios[name]:
            out.ratios[name] = value
            out.equations[name] = b.equations.get(name, "")
            records.update((check.name, check) for check in b.checks if check.name == name)
    for check in b.checks:
        records.setdefault(check.name, check)
    out.checks = list(records.values())
    return out


def station_demand(
    setup: MemberSetup, values: Mapping[str, Sequence[float]], k: int, cb: float
) -> Demand:
    """The demand at station ``k`` (``values``: component name to Python floats per station).

    The diagrams and the check both take the axial force tension positive
    (``element_forces.AXIAL_SIGN``).
    """
    if not setup.about_major:
        demand = Demand(
            axial=values["N"][k],
            moment_major=0.0,
            moment_minor=values["M3"][k],
            shear_major=0.0,
            shear_minor=values["V2"][k],
        )
        return _curved_demand(setup, demand, values, k)
    moment = values[setup.m_major][k] if setup.m_major else 0.0
    if setup.arch is not None:
        cb = setup.arch.cb(moment, cb)
    if setup.plan_curve is not None:
        cb = setup.plan_curve.cb(moment, cb)
    demand = Demand(
        axial=values["N"][k],
        moment_major=moment,
        moment_minor=values[setup.m_minor][k] if setup.m_minor else 0.0,
        shear_major=values[setup.v_major][k] if setup.v_major else 0.0,
        shear_minor=values[setup.v_minor][k] if setup.v_minor else 0.0,
        cb=cb,
        torsion=values["T"][k] if setup.edition == "AISC 360-22" and "T" in values else 0.0,
    )
    return _curved_demand(setup, demand, values, k)


def _sheeted(setup: MemberSetup) -> bool:
    return bool(setup.cold and setup.sheeted_side and setup.m_major and setup.about_major)


def station_check(setup: MemberSetup, demand: Demand, *, records: bool) -> MemberCheck:
    """The member check of one demand: AISI S100 for a cold-formed member, else AISC 360
    or EN 1993-1-1 by the settings' code. An arch is checked in its plane and out of it."""
    if setup.arch is not None and isinstance(demand, ArchDemand):
        inside, outside = setup.planes()
        return _larger(
            station_check(inside, replace(demand, axial=demand.axial_in), records=records),
            station_check(outside, replace(demand, axial=demand.axial_out), records=records),
        )
    if setup.plan_curve is not None and isinstance(demand, PlanCurveDemand):
        check = station_check(replace(setup, plan_curve=None), demand, records=records)
        stresses = (demand.shear_major, demand.warping, demand.twist, demand.warping_shear)
        setup.plan_curve.add_to(check, stresses, records=records)
        return check
    if not setup.cold and setup.edition == ec3.EDITION:
        return ec3.check_member(
            setup.shape,
            setup.steel,
            demand,
            length_x=setup.length_x,
            length_y=setup.length_y,
            length_ltb=setup.length_ltb,
            k_x=setup.k_x,
            k_y=setup.k_y,
            net_area=setup.net_area,
            mpa=setup.ksi / KSI_IN_MPA,
            mm=setup.inch / 25.4,
            factors=ec3.PartialFactors(*setup.gamma_m),
            records=records,
        )
    extra: dict[str, Any] = {}
    if setup.cold:
        # One ksi in the project's stresses, for the Fy limit of B4.1.
        extra["ksi"] = setup.ksi
    else:
        extra["torsion"] = setup.torsion
    if _sheeted(setup):
        # True when this station's moment compresses the sheeted flange.
        extra["sheeted"] = setup.sheeted_side * demand.moment_major >= 0.0
        extra["inch"] = setup.inch
    return (aisi_s100.check_member if setup.cold else check_member)(
        setup.shape,
        setup.steel,
        setup.method,
        demand,
        length_x=setup.length_x,
        length_y=setup.length_y,
        length_ltb=setup.length_ltb,
        k_x=setup.k_x,
        k_y=setup.k_y,
        net_area=setup.net_area,
        shear_lag=setup.shear_lag,
        p_delta=setup.p_delta,
        memo=setup.memo,
        records=records,
        **extra,
    )


def _arrays(
    setup: MemberSetup,
    plan: Sequence[tuple[Mapping[str, np.ndarray], float]],
    axial_name: str = "N",
) -> tuple[np.ndarray, ...]:
    """Axial force, moments, shears and Cb of every station of ``plan``, flattened."""

    def stacked(name: str) -> np.ndarray:
        return np.concatenate([values[name] for values, _ in plan]) if name else zeros

    stations = len(plan[0][0]["N"])
    zeros = np.zeros(stations * len(plan))
    axial = np.concatenate([values[axial_name] for values, _ in plan])
    if not setup.about_major:
        return axial, zeros, stacked("M3"), zeros, stacked("V2"), np.ones_like(zeros)
    cb = np.repeat([float(value) for _, value in plan], stations)
    major = stacked(setup.m_major)
    if setup.arch is not None:
        cb = setup.arch.cb(major, cb)
    if setup.plan_curve is not None:
        cb = setup.plan_curve.cb(major, cb)
    return (
        axial,
        major,
        stacked(setup.m_minor),
        stacked(setup.v_major),
        stacked(setup.v_minor),
        cb,
    )


def _ratios(setup: MemberSetup, arrays: tuple[np.ndarray, ...]) -> dict[str, np.ndarray] | None:
    common: dict[str, Any] = {
        "length_x": setup.length_x,
        "length_y": setup.length_y,
        "length_ltb": setup.length_ltb,
        "k_x": setup.k_x,
        "k_y": setup.k_y,
        "net_area": setup.net_area,
        "shear_lag": setup.shear_lag,
        "p_delta": setup.p_delta,
        "memo": setup.memo,
    }
    if not setup.cold:
        return aisc_ratios(
            setup.shape, setup.steel, setup.method, *arrays, torsion=setup.torsion, **common
        )
    sheeted = setup.sheeted_side * arrays[1] >= 0.0 if _sheeted(setup) else None
    return aisi_ratios(
        setup.shape,
        setup.steel,
        setup.method,
        *arrays,
        sheeted=sheeted,
        inch=setup.inch,
        ksi=setup.ksi,
        **common,
    )


def limit_states(
    governing: MemberCheck, at_maximum: Mapping[str, MemberCheck]
) -> list[LimitStateCheck]:
    """Every limit state of a member, each where its own ratio is largest.

    ``governing`` is the check of the governing station with its records and
    ``at_maximum`` the check, with records, of the station where each named
    ratio is largest. The limit states of the governing station keep their
    order; the ones that do not act there (tension in a member that governs in
    compression) follow. One without a ratio of its own stays as it was at the
    governing station.
    """
    found = {check.name: check for check in governing.checks}
    for name, at in at_maximum.items():
        for check in at.checks:
            if check.name == name:
                found[name] = check
    return list(found.values())


def screen(
    setup: MemberSetup, plan: Sequence[tuple[Mapping[str, np.ndarray], float]]
) -> tuple[dict[str, tuple[float, int, int]], tuple[float, int, int]] | None:
    """The largest of each ratio and the governing station over ``plan``, or None.

    ``plan`` holds, per load alternative, its demands at the stations
    (component name to array) and its ``Cb``. The answer is what checking
    every station in order with :func:`station_check` gives: ``{ratio name:
    (largest value, alternative index, station index)}`` in the order the names
    first appear, and the same three of the governing ratio; the station is the
    first that reaches the value.

    The array ratios are the scalar ones bit for bit; as a guard, the station
    of each largest ratio and the governing station are checked again with the
    scalar check, and any difference gives None. None also when the arrays
    cannot stand in for the scalar check (a NaN, a zero strength): the caller
    then checks every station.
    """
    if not plan:
        return None
    # An arch is screened twice, in its plane and out of it, and keeps the larger ratios.
    checks = [(setup, _arrays(setup, plan))]
    if setup.arch is not None:
        inside, outside = setup.planes()
        checks = [
            (inside, _arrays(setup, plan, "N_in")),
            (outside, _arrays(setup, plan, "N_out")),
        ]
    stations = len(plan[0][0]["N"])
    exact: dict[int, MemberCheck] = {}

    def checked(index: int) -> MemberCheck:
        one = exact.get(index)
        if one is None:
            alternative, k = divmod(index, stations)
            values, cb = plan[alternative]
            rows = {name: array.tolist() for name, array in values.items()}
            one = exact[index] = station_check(
                setup, station_demand(setup, rows, k, cb), records=False
            )
        return one

    largest: dict[str, tuple[float, int, int]] = {}
    found: dict[str, np.ndarray] = {}  # -inf where a ratio does not apply
    for one, arrays in checks:
        ratios = _ratios(one, arrays)
        if ratios is None:
            return None
        if setup.plan_curve is not None:
            torsion = (
                np.concatenate([values[name] for values, _ in plan])
                for name in ("warping", "twist", "warping_shear")
            )
            ratios |= setup.plan_curve.ratios(ratios["P-M interaction"], arrays[3], *torsion)
        tension = arrays[0] >= 0.0
        everywhere = np.ones_like(tension)
        for name, values in ratios.items():
            applies = {"Tension": tension, "Compression": ~tension}.get(name, everywhere)
            if np.isnan(values[applies]).any() or (values[applies] < 0.0).any():
                # 0 times an infinite amplifier: leave such a member to the scalar loop.
                return None
            kept = np.where(applies, values, -np.inf)
            found[name] = np.maximum(found[name], kept) if name in found else kept
    governing = np.full(stations * len(plan), -np.inf)
    for name, values in found.items():
        where = int(np.argmax(values))
        top = float(values[where])
        if top == -np.inf:
            continue
        if checked(where).ratios.get(name) != top:
            return None
        largest[name] = (top, *divmod(where, stations))
        governing = np.maximum(governing, values)
    # The first station that reaches the largest governing ratio, as the scalar
    # loop keeps it (a later station replaces it only with a larger ratio).
    index = int(np.argmax(governing))
    check = checked(index)
    ratio = max(check.ratios.values()) if check.ratios else 0.0
    if ratio != float(governing[index]):
        return None
    return largest, (ratio, *divmod(index, stations))
