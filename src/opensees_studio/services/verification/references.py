"""Solutions computed without OpenSees, for the cases that have no closed form.

They share nothing with the application's solver: other algorithms, written here
in plain numpy, so an error in ours cannot hide in the reference.
"""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Any

import numpy as np


def navier_plate_coefficient(terms: int = 199) -> float:
    """Centre deflection of a simply supported square plate under q, over q a⁴ / D.

    Navier's double sine series, odd terms up to ``terms``.
    """
    odd = np.arange(1, terms + 1, 2, dtype=float)
    sign = np.where(odd % 4 == 1, 1.0, -1.0)
    m, n = np.meshgrid(odd, odd)
    series = np.outer(sign, sign) / (m * n * (m**2 + n**2) ** 2)
    return float(16 / math.pi**6 * series.sum())


def ground_acceleration() -> tuple[float, Any]:
    """A synthetic record, ``(dt, m/s²)``: five sines under an envelope, 12 s, about 0.3 g."""
    dt = 0.01
    t = np.arange(0.0, 12.0 + dt / 2, dt)
    waves = ((0.9, 0.6), (1.7, 1.0), (2.3, 0.9), (3.1, 0.7), (5.3, 0.4))
    signal = sum(a * np.sin(2 * math.pi * f * t + 1.3 * k) for k, (f, a) in enumerate(waves))
    envelope = np.minimum(t / 2.0, 1.0) * np.minimum((12.0 - t) / 4.0, 1.0)
    return dt, np.round(signal * envelope, 6)


def piecewise_exact(record: Any, dt: float, omega: float, zeta: float) -> tuple[Any, Any]:
    """Relative displacement and velocity of an elastic oscillator at every record point.

    The exact solution between two points of a linearly interpolated ground
    acceleration, through the exponential of the state matrix augmented with the
    load and its slope (Nigam and Jennings 1969 give the same in closed form).
    """
    a = np.zeros((4, 4))
    a[0, 1] = 1.0
    a[1] = (-(omega**2), -2 * zeta * omega, -1.0, 0.0)
    a[2, 3] = 1.0
    step = np.eye(4)
    term = np.eye(4)
    for k in range(1, 30):
        term = term @ (a * dt) / k
        step = step + term
    state = np.zeros(4)
    disp, velocity = [0.0], [0.0]
    for now, after in pairwise(record):
        state[2:] = (now, (after - now) / dt)
        state = step @ state
        disp.append(float(state[0]))
        velocity.append(float(state[1]))
    return np.array(disp), np.array(velocity)


def elastoplastic_history(
    record: Any, dt: float, *, omega: float, zeta: float, yield_accel: float, substeps: int = 200
) -> tuple[Any, Any, float]:
    """An elastic-perfectly plastic oscillator by central differences, per unit mass.

    Returns the relative displacement and the restoring force at every record
    point, and the energy dissipated by yielding. Explicit integration with a
    very small step: no iteration and no tangent, unlike the application's
    Newmark and Newton.
    """
    h = dt / substeps
    k = omega**2
    c = 2 * zeta * omega
    u, before, plastic, dissipated = 0.0, 0.0, 0.0, 0.0
    disp, force = [0.0], [0.0]
    for now, after in pairwise(record):
        f = 0.0
        for j in range(substeps):
            f = k * (u - plastic)
            if abs(f) > yield_accel:
                slip = (abs(f) - yield_accel) / k * math.copysign(1.0, f)
                plastic += slip
                dissipated += yield_accel * abs(slip)
                f = math.copysign(yield_accel, f)
            ground = now + (after - now) * j / substeps
            ahead = (-ground - f + 2 * u / h**2 - before / h**2 + c * before / (2 * h)) / (
                1 / h**2 + c / (2 * h)
            )
            before, u = u, ahead
        disp.append(u)
        trial = k * (u - plastic)
        force.append(math.copysign(min(abs(trial), yield_accel), trial))
    return np.array(disp), np.array(force), dissipated


def clipped_strength(
    outline: Any, bars: Any, towards: float, depth: float, *, fc: float, fy: float, beta1: float
) -> tuple[float, float, float]:
    """``(Pn, My, Mz)`` of a concrete polygon with its neutral axis at ``depth`` from the most
    compressed corner, looking along the angle ``towards`` (N and mm).

    The stress block is the polygon itself, cut by the line of the block and integrated
    along its sides: no fibres. ``outline`` is ``(y, z)`` and ``bars`` are ``(y, z, area)``.
    """
    points = [(float(y), float(z)) for y, z in outline]
    _area, y0, z0 = _polygon(points)
    uy, uz = math.cos(towards), math.sin(towards)
    top = max(y * uy + z * uz for y, z in points)
    level = top - beta1 * depth
    block = []
    for (y1, z1), (y2, z2) in pairwise([*points, points[0]]):
        t1, t2 = y1 * uy + z1 * uz - level, y2 * uy + z2 * uz - level
        if t1 >= 0.0:
            block.append((y1, z1))
        if (t1 >= 0.0) != (t2 >= 0.0):
            s = t1 / (t1 - t2)
            block.append((y1 + s * (y2 - y1), z1 + s * (z2 - z1)))
    area, yc, zc = _polygon(block)
    axial = 0.85 * fc * area
    along, across = axial * (yc - y0), axial * (zc - z0)
    for y, z, steel in bars:
        below = top - (y * uy + z * uz)
        stress = max(-fy, min(fy, 200_000.0 * 0.003 * (depth - below) / depth))
        force = steel * (stress - (0.85 * fc if below <= beta1 * depth else 0.0))
        axial, along, across = axial + force, along + force * (y - y0), across + force * (z - z0)
    return axial, along, across


def _polygon(points: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Area and centroid by the shoelace formula."""
    area = first = second = 0.0
    for (y1, z1), (y2, z2) in pairwise([*points, points[0]]):
        turn = y1 * z2 - y2 * z1
        area += turn / 2.0
        first += (y1 + y2) * turn / 6.0
        second += (z1 + z2) * turn / 6.0
    return abs(area), first / area, second / area


def moment_about_one_axis(strength: Any, axial: float, start: tuple[float, float]) -> float:
    """The My of ``strength(angle, depth) -> (P, My, Mz)`` at ``axial`` with ``Mz = 0``: the
    neutral axis turned and moved by Newton's method from ``start``."""
    at = np.array(start, dtype=float)
    size = abs(strength(*at)[1])
    for _ in range(60):
        p, _my, mz = strength(*at)
        miss = np.array([(p - axial) / abs(axial), mz / size])
        if float(np.abs(miss).max()) < 1e-10:
            break
        slope = np.empty((2, 2))
        for k, step in enumerate((1e-6, 1e-4)):
            moved = at.copy()
            moved[k] += step
            p2, _my2, mz2 = strength(*moved)
            slope[:, k] = ((p2 - p) / abs(axial) / step, (mz2 - mz) / size / step)
        at -= 0.7 * np.linalg.solve(slope, miss)
    return float(strength(*at)[1])


def cracked_circle(diameter: float, bars: Any, ratio: float) -> tuple[float, float]:
    """``(c, Icr)`` of a cracked circle, summed in strips; ``bars`` are ``(depth, area)`` and
    ``ratio`` is ``Es / Ec`` (a bar in compression counts one less)."""
    step = diameter / 20_000
    at = (np.arange(20_000) + 0.5) * step
    wide = 2.0 * np.sqrt(at * (diameter - at)) * step

    def about(c: float, power: int) -> float:
        above = at < c
        total = float((wide[above] * (c - at[above]) ** power).sum())
        for depth, area in bars:
            total += (ratio - 1.0 if depth < c else ratio) * area * (c - depth) ** power
        return total

    low, high = 0.0, diameter
    for _ in range(60):
        c = (low + high) / 2.0
        low, high = (c, high) if about(c, 1) < 0.0 else (low, c)
    return c, about(c, 2)
